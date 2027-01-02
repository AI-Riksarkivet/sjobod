package controller

import (
	"fmt"
	"slices"
	"strings"
	"time"
	"unicode"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
)

// The catalog's limits on what a lock names.
const (
	// longestUser is the longest OpenFGA user a principal may become, in bytes.
	longestUser = 512
	// longestClearance is how far off a clearance may end, in days.
	longestClearance = 270 * 365
)

// endingNow is how close to its end a clearance is no longer asked for: the catalog refuses an end that has gone by when
// the request reaches it.
const endingNow = time.Minute

// misdeclared says what is wrong with a lock's declaration, or is empty. It refuses what the resource's schema cannot and
// the catalog would only refuse once part of the lock was made.
func misdeclared(spec sjobodv1alpha1.LakehouseLockSpec, now time.Time) string {
	principals := slices.Concat(spec.Managers, spec.Upkeep)

	for _, clearance := range spec.Cleared {
		principals = append(principals, clearance.Principal)

		if clearance.Until != nil && clearance.Until.After(now.AddDate(0, 0, longestClearance)) {
			return fmt.Sprintf("cleared: %q is let in for more than 270 years; leave until out for a clearance with no end", clearance.Principal)
		}
	}

	for _, principal := range principals {
		_, subject, _ := strings.Cut(principal, "~")

		switch {
		case strings.TrimSpace(subject) == "" || strings.ContainsFunc(subject, unicode.IsControl):
			return fmt.Sprintf("%q names nobody: a principal is <idp id>~<subject>, without control characters", principal)
		case len(catalog.UserOf(principal)) > longestUser:
			return fmt.Sprintf("%q is longer than a principal may be", principal)
		}
	}

	places := map[string]bool{}

	for _, place := range spec.Places {
		named := placeOf(place)

		if places[named] {
			return fmt.Sprintf("places: %q is named twice", named)
		}

		places[named] = true

		for _, segment := range place.Path {
			if segment != strings.TrimSpace(segment) || strings.ContainsFunc(segment, unicode.IsControl) {
				return fmt.Sprintf("places: no namespace can be named %q: a name has no control character, and no whitespace at its ends", named)
			}
		}
	}

	return ""
}

// holding is somebody a lock names, and for what.
type holding struct {
	role      catalog.LockRole
	principal string
	until     *time.Time
}

func (h holding) String() string { return fmt.Sprintf("%s (%s)", h.principal, h.role) }

// lockDifference is what the catalog holds of a lock otherwise than the resource declares.
type lockDifference struct {
	// definition says that no lock stands, or one that git does not declare, or one with another description or other
	// places named in its definition.
	definition bool
	// appointed are the declared managers the catalog does not hold as git's, and dismissed those this resource appointed
	// that no resource of the project names any more.
	appointed, dismissed []string
	// missing are the declared clearances and upkeep accounts the catalog does not hold as git's, and undeclared those of
	// git's the resource does not declare.
	missing, undeclared []holding
	// unplaced are the declared places that are not locked as git's, and leftover those of git's the resource does not
	// declare.
	unplaced, leftover []string
}

// lockDifferences compares the lock the catalog holds, nil where none stands, and its project's managers with the
// declaration. namedElsewhere says whether another resource names a manager. What a door gave by hand is no difference.
func lockDifferences(
	lock *sjobodv1alpha1.LakehouseLock,
	held *catalog.Lock,
	managers []catalog.LockHolder,
	namedElsewhere func(principal string) bool,
	now time.Time,
) lockDifference {
	differs := lockDifference{}

	if held == nil {
		held = &catalog.Lock{}
	}

	differs.definition = !held.Git || !sameDefinition(held, lock.Spec)

	for _, principal := range lock.Spec.Managers {
		if !holds(managers, principal, nil) {
			differs.appointed = append(differs.appointed, principal)
		}
	}

	for _, manager := range managers {
		mine := manager.Git && slices.Contains(lock.Status.Managers, manager.Principal)
		if mine && !slices.Contains(lock.Spec.Managers, manager.Principal) && !namedElsewhere(manager.Principal) {
			differs.dismissed = append(differs.dismissed, manager.Principal)
		}
	}

	differs.compare(catalog.LockCleared, clearances(lock.Spec), held.Cleared, now)
	differs.compare(catalog.LockUpkeep, upkeep(lock.Spec), held.Upkeep, now)

	differs.unplaced = unplaced(lock.Spec, held)
	for _, place := range held.Places {
		if place.Git && !slices.ContainsFunc(lock.Spec.Places, func(declared sjobodv1alpha1.LockedPlace) bool { return placeOf(declared) == place.Namespace }) {
			differs.leftover = append(differs.leftover, place.Namespace)
		}
	}

	return differs
}

// compare adds what differs between those declared for role and those held. A declared clearance that has ended is never
// asked for again, and the one it replaces is taken back.
func (d *lockDifference) compare(role catalog.LockRole, declared []holding, held []catalog.LockHolder, now time.Time) {
	for _, one := range declared {
		ended := one.until != nil && !one.until.After(now.Add(endingNow))
		if !ended && !holds(held, one.principal, one.until) {
			d.missing = append(d.missing, one)
		}
	}

	for _, holder := range held {
		if !holder.Git {
			continue
		}

		stays := slices.ContainsFunc(declared, func(one holding) bool {
			return one.principal == holder.Principal && (one.until == nil || one.until.After(now.Add(endingNow)) || sameEnd(one.until, holder.Until))
		})
		if !stays {
			d.undeclared = append(d.undeclared, holding{role: role, principal: holder.Principal})
		}
	}
}

func clearances(spec sjobodv1alpha1.LakehouseLockSpec) []holding {
	declared := make([]holding, 0, len(spec.Cleared))

	for _, clearance := range spec.Cleared {
		one := holding{role: catalog.LockCleared, principal: clearance.Principal}
		if clearance.Until != nil {
			one.until = &clearance.Until.Time
		}

		declared = append(declared, one)
	}

	return declared
}

func upkeep(spec sjobodv1alpha1.LakehouseLockSpec) []holding {
	declared := make([]holding, 0, len(spec.Upkeep))
	for _, principal := range spec.Upkeep {
		declared = append(declared, holding{role: catalog.LockUpkeep, principal: principal})
	}

	return declared
}

// holds says whether principal is among held as git's, settled, with the end given.
func holds(held []catalog.LockHolder, principal string, until *time.Time) bool {
	return slices.ContainsFunc(held, func(holder catalog.LockHolder) bool {
		return holder.Principal == principal && holder.Git && holder.Settled && sameEnd(holder.Until, until)
	})
}

func sameEnd(a, b *time.Time) bool {
	if a == nil || b == nil {
		return a == b
	}

	return a.Equal(*b)
}

// unplaced are the declared places where held does not refuse as git's.
func unplaced(spec sjobodv1alpha1.LakehouseLockSpec, held *catalog.Lock) []string {
	var open []string

	for _, place := range spec.Places {
		if !slices.ContainsFunc(held.Places, func(lies catalog.LockPlace) bool {
			return lies.Namespace == placeOf(place) && lies.Git && lies.Locked()
		}) {
			open = append(open, placeOf(place))
		}
	}

	return open
}

func (d lockDifference) none() bool {
	return !d.definition && len(d.appointed)+len(d.dismissed)+len(d.missing)+len(d.undeclared)+len(d.unplaced)+len(d.leftover) == 0
}

func (d lockDifference) String() string {
	var parts []string
	if d.definition {
		parts = append(parts, "the lock was not defined as declared")
	}

	holders := func(listed []holding) []string {
		said := make([]string, 0, len(listed))
		for _, one := range listed {
			said = append(said, one.String())
		}

		return said
	}

	for _, part := range []struct {
		what  string
		names []string
	}{
		{"managers missing", d.appointed},
		{"managers git no longer declares", d.dismissed},
		{"holders missing", holders(d.missing)},
		{"holders git does not declare", holders(d.undeclared)},
		{"places not locked", d.unplaced},
		{"places git does not declare", d.leftover},
	} {
		if len(part.names) > 0 {
			parts = append(parts, part.what+": "+strings.Join(part.names, ", "))
		}
	}

	return strings.Join(parts, "; ")
}

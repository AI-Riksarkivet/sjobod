package controller

import (
	"strings"
	"testing"
	"time"

	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
	"sjobod.dev/operator/internal/catalog/doors"
)

var lockClock = time.Date(2027, 1, 2, 12, 0, 0, 0, time.UTC)

const (
	acme   = "acme"
	pii    = "pii"
	raw    = "raw"
	secret = "secret"
	sales  = "sales"

	salesRaw = "sales$raw"

	// listedForLocks is a namespace the tests list in lockNamespaces, and unlisted one they do not.
	listedForLocks = "locks"
	unlisted       = "others"
)

// declaredLock is a lock as its resource declares it; the cases change one thing each.
func declaredLock() *sjobodv1alpha1.LakehouseLock {
	return &sjobodv1alpha1.LakehouseLock{
		Spec: sjobodv1alpha1.LakehouseLockSpec{
			ProjectRef: sjobodv1alpha1.CatalogProjectReference{ID: acme},
			Name:       pii,
			Managers:   []string{"dex~mina"},
			Places:     []sjobodv1alpha1.LockedPlace{{Warehouse: "sales", Path: []string{raw}}},
			Cleared:    []sjobodv1alpha1.Clearance{{Principal: "dex~rita"}},
			Upkeep:     []string{"kubernetes~system:serviceaccount:jobs:tender"},
		},
		Status: sjobodv1alpha1.LakehouseLockStatus{Managers: []string{"dex~mina"}},
	}
}

func gitHolder(principal string) catalog.LockHolder {
	return catalog.LockHolder{Principal: principal, Git: true, Settled: true}
}

// heldLock is what the catalog holds of declaredLock once it is made.
func heldLock() *catalog.Lock {
	return &catalog.Lock{
		Git:      true,
		Declared: []string{salesRaw},
		Cleared:  []catalog.LockHolder{gitHolder("dex~rita")},
		Upkeep:   []catalog.LockHolder{gitHolder("kubernetes~system:serviceaccount:jobs:tender")},
		Places:   []catalog.LockPlace{{Namespace: salesRaw, Git: true, State: string(doors.Locked)}},
	}
}

func TestLockDifferences(t *testing.T) {
	t.Parallel()

	gone, later := lockClock.Add(-time.Hour), lockClock.Add(time.Hour)
	rita := func(until time.Time) []sjobodv1alpha1.Clearance {
		return []sjobodv1alpha1.Clearance{{Principal: "dex~rita", Until: &metav1.Time{Time: until}}}
	}

	tests := []struct {
		name      string
		change    func(lock *sjobodv1alpha1.LakehouseLock, held *catalog.Lock)
		managers  []catalog.LockHolder
		elsewhere string
		want      string
	}{
		{name: "as declared", change: func(*sjobodv1alpha1.LakehouseLock, *catalog.Lock) {}},
		{
			name: "what a lock manager gave by hand",
			change: func(_ *sjobodv1alpha1.LakehouseLock, held *catalog.Lock) {
				byHand := catalog.LockHolder{Principal: "dex~nora", Settled: true}
				held.Cleared, held.Upkeep = append(held.Cleared, byHand), append(held.Upkeep, byHand)
				held.Places = append(held.Places, catalog.LockPlace{Namespace: "sales$own", State: string(doors.Locked)})
			},
			managers: []catalog.LockHolder{{Principal: "dex~nora", Settled: true}},
		},
		{
			name: "what was taken off past the doors",
			change: func(_ *sjobodv1alpha1.LakehouseLock, held *catalog.Lock) {
				held.Cleared, held.Upkeep, held.Places = nil, nil, nil
			},
			want: "holders missing: dex~rita (cleared), kubernetes~system:serviceaccount:jobs:tender (upkeep); places not locked: sales$raw",
		},
		{
			name: "a clearance that ended, which the catalog took back",
			change: func(lock *sjobodv1alpha1.LakehouseLock, held *catalog.Lock) {
				lock.Spec.Cleared, held.Cleared = rita(gone), nil
			},
		},
		{
			name:   "an end moved into the past",
			change: func(lock *sjobodv1alpha1.LakehouseLock, _ *catalog.Lock) { lock.Spec.Cleared = rita(gone) },
			want:   "holders git does not declare: dex~rita (cleared)",
		},
		{
			name:   "an end added",
			change: func(lock *sjobodv1alpha1.LakehouseLock, _ *catalog.Lock) { lock.Spec.Cleared = rita(later) },
			want:   "holders missing: dex~rita (cleared)",
		},
		{
			name: "a place that does not refuse yet, and one git no longer names",
			change: func(_ *sjobodv1alpha1.LakehouseLock, held *catalog.Lock) {
				held.Places[0].State = string(doors.Locking)
				held.Places = append(held.Places, catalog.LockPlace{Namespace: "sales$old", Git: true, State: string(doors.Locked)})
			},
			want: "places not locked: sales$raw; places git does not declare: sales$old",
		},
		{
			name: "a definition that names other places",
			change: func(_ *sjobodv1alpha1.LakehouseLock, held *catalog.Lock) {
				held.Declared = []string{salesRaw, "sales$old"}
			},
			want: "the lock was not defined as declared",
		},
		{
			name: "a manager this resource appointed and no longer names",
			change: func(lock *sjobodv1alpha1.LakehouseLock, _ *catalog.Lock) {
				lock.Status.Managers = append(lock.Status.Managers, "dex~maud")
			},
			managers: []catalog.LockHolder{gitHolder("dex~maud")},
			want:     "managers git no longer declares: dex~maud",
		},
		{
			name: "a manager another resource names",
			change: func(lock *sjobodv1alpha1.LakehouseLock, _ *catalog.Lock) {
				lock.Status.Managers = append(lock.Status.Managers, "dex~maud")
			},
			managers:  []catalog.LockHolder{gitHolder("dex~maud")},
			elsewhere: "dex~maud",
		},
		{
			name:     "a manager of git's that this resource did not appoint, so a resource that is not read may name them",
			change:   func(*sjobodv1alpha1.LakehouseLock, *catalog.Lock) {},
			managers: []catalog.LockHolder{gitHolder("dex~maud")},
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()

			lock, held := declaredLock(), heldLock()
			tt.change(lock, held)

			managers := append([]catalog.LockHolder{gitHolder("dex~mina")}, tt.managers...)
			elsewhere := func(principal string) bool { return principal == tt.elsewhere }

			if got := lockDifferences(lock, held, managers, elsewhere, lockClock).String(); got != tt.want {
				t.Errorf("differs by %q, want %q", got, tt.want)
			}
		})
	}
}

func TestMisdeclared(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name   string
		change func(spec *sjobodv1alpha1.LakehouseLockSpec)
		want   string
	}{
		{name: "nothing wrong", change: func(*sjobodv1alpha1.LakehouseLockSpec) {}},
		{
			name:   "a manager with a control character",
			change: func(spec *sjobodv1alpha1.LakehouseLockSpec) { spec.Managers = []string{"dex~mi\nna"} },
			want:   "names nobody",
		},
		{
			name: "a principal the catalog would refuse for its length",
			change: func(spec *sjobodv1alpha1.LakehouseLockSpec) {
				spec.Managers = []string{"dex~" + strings.Repeat("m", 504)}
			},
			want: "longer than a principal may be",
		},
		{
			name: "a clearance past the longest",
			change: func(spec *sjobodv1alpha1.LakehouseLockSpec) {
				spec.Cleared[0].Until = &metav1.Time{Time: lockClock.AddDate(271, 0, 0)}
			},
			want: "more than 270 years",
		},
		{
			name: "a place named twice",
			change: func(spec *sjobodv1alpha1.LakehouseLockSpec) {
				spec.Places = append(spec.Places, spec.Places[0])
			},
			want: salesRaw + `" is named twice`,
		},
		{
			name:   "a name no namespace can have",
			change: func(spec *sjobodv1alpha1.LakehouseLockSpec) { spec.Places[0].Path = []string{"raw "} },
			want:   "no namespace can be named",
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()

			spec := declaredLock().Spec
			tt.change(&spec)

			if got := misdeclared(spec, lockClock); (got == "") != (tt.want == "") || !strings.Contains(got, tt.want) {
				t.Errorf("answered %q, want %q in it", got, tt.want)
			}
		})
	}
}

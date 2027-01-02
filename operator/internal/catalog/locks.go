package catalog

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"time"

	"k8s.io/utils/ptr"

	"sjobod.dev/operator/internal/catalog/doors"
)

// ErrMayNotDeclareLocks says the operator's account does not hold the estate role `lock_operator`. The doors of a lock
// answer the declaring identity 403 for no other reason.
var ErrMayNotDeclareLocks = errors.New("the catalog does not take the operator as the identity that declares locks")

// ErrConcurrentChange says that something else under way in the project, such as the end of a table, keeps a lock from being
// placed or expected now. The same request is sent again.
var ErrConcurrentChange = errors.New("something else in the project comes first")

// concurrentModification is the code such a refusal carries.
const concurrentModification = 14

// ErrForeignPlace is the catalog's refusal of a place that lies in the warehouse of another project.
var ErrForeignPlace = errors.New("a place lies in the warehouse of another project")

// namespaceNotFound ends the problem type of such a refusal. A project that is not there has a type of its own.
const namespaceNotFound = "/namespacenotfounderror"

// LockRef names a lock by its project's id and its own name.
type LockRef struct {
	Project, Name string
}

// Lock is a project's lock as the catalog holds it.
type Lock struct {
	Description *string
	// Git says that git declares the lock. Each holder and place says so for itself.
	Git             bool
	Cleared, Upkeep []LockHolder
	// Declared are the places git's definition names, whether the lock lies there yet or not.
	Declared []string
	// Places are the namespaces the lock lies on. The tables and files it also covers are left out, since git declares none.
	Places []LockPlace
}

// LockHolder is a lock manager, or somebody one lock names.
type LockHolder struct {
	Principal string
	Git       bool
	// Settled is false while the catalog is still adding or removing them.
	Settled bool
	// Until is when a clearance ends, or nil.
	Until *time.Time
}

// LockPlace is a namespace a lock lies on.
type LockPlace struct {
	// Namespace is its name in the catalog, its warehouse and path joined by $.
	Namespace string
	Git       bool
	State     string
	// Exists says whether the catalog holds a namespace of that name, or is nil where it could not tell.
	Exists *bool
}

// Locked says whether the lock refuses there.
func (p LockPlace) Locked() bool { return p.State == string(doors.Locked) }

// LockRole is what a lock names somebody for.
type LockRole string

// The roles of a lock's holders.
const (
	LockCleared LockRole = "cleared"
	LockUpkeep  LockRole = "upkeep"
)

// ReadLock is the lock, or ErrNotFound where the project has none of that name.
func (c *Client) ReadLock(ctx context.Context, ref LockRef) (*Lock, error) {
	read, err := c.api.DescribeLockWithResponse(ctx, ref.Project, ref.Name,
		&doors.DescribeLockParams{})
	if err != nil {
		return nil, fmt.Errorf("reading lock %q of project %q: %w", ref.Name, ref.Project, err)
	}

	return lockAnswered(read.JSON200, read.HTTPResponse, read.ApplicationproblemJSON400, read.ApplicationproblemJSON503,
		read.ApplicationproblemJSONDefault)
}

// DefineLock defines the lock as git's, or makes the one that stands git's, with description and every namespace it is to
// lie on. It lays none of them, and replaces those named before. It is ErrNotFound where there is no such project, and
// ErrForeignPlace where a place lies in the warehouse of another. The catalog refuses a name that an ordinary label has.
func (c *Client) DefineLock(ctx context.Context, ref LockRef, description *string, places []string) error {
	defined, err := c.api.DefineLabelWithResponse(ctx, ref.Project,
		&doors.DefineLabelParams{},
		doors.LabelDefinitionRequest{
			Name: ref.Name, Description: description, Locked: new(true), Kind: doors.Marker,
			Scope: []doors.LabelScope{doors.LabelScopeNamespace, doors.LabelScopeTable}, Places: &places,
		})
	if err != nil {
		return fmt.Errorf("defining lock %q of project %q: %w", ref.Name, ref.Project, err)
	}

	if problem := defined.ApplicationproblemJSONDefault; defined.StatusCode() == http.StatusNotFound && problem != nil &&
		strings.HasSuffix(problem.Type, namespaceNotFound) {
		return ErrForeignPlace
	}

	return lockOutcome(defined.JSON200 != nil, defined.HTTPResponse, defined.ApplicationproblemJSON400,
		defined.ApplicationproblemJSON503, defined.ApplicationproblemJSONDefault)
}

// LockManagers are the managers of every lock of project.
func (c *Client) LockManagers(ctx context.Context, project string) ([]LockHolder, error) {
	listed, err := c.api.ListLockManagersWithResponse(ctx, project,
		&doors.ListLockManagersParams{})
	if err != nil {
		return nil, fmt.Errorf("reading the lock managers of project %q: %w", project, err)
	}

	if listed.JSON200 == nil {
		return nil, lockRefusal(listed.HTTPResponse, listed.ApplicationproblemJSON400, listed.ApplicationproblemJSON503,
			listed.ApplicationproblemJSONDefault)
	}

	return holders(listed.JSON200.Managers), nil
}

// AppointLockManager makes principal a manager of every lock of project, as git's.
func (c *Client) AppointLockManager(ctx context.Context, project, principal string) error {
	appointed, err := c.api.AppointLockManagerWithResponse(ctx, project,
		&doors.AppointLockManagerParams{},
		doors.LockManager{Principal: principal})
	if err != nil {
		return fmt.Errorf("appointing %q a lock manager of project %q: %w", principal, project, err)
	}

	return lockOutcome(appointed.JSON200 != nil, appointed.HTTPResponse, appointed.ApplicationproblemJSON400,
		appointed.ApplicationproblemJSON503, appointed.ApplicationproblemJSONDefault)
}

// RemoveLockManager takes back an appointment git made. The catalog leaves one made at its door, and refuses the last
// manager of a project in which a lock lies.
func (c *Client) RemoveLockManager(ctx context.Context, project, principal string) error {
	removed, err := c.api.RemoveLockManagerWithResponse(ctx, project,
		&doors.RemoveLockManagerParams{},
		doors.LockManager{Principal: principal})
	if err != nil {
		return fmt.Errorf("removing %q as a lock manager of project %q: %w", principal, project, err)
	}

	return lockOutcome(removed.JSON200 != nil, removed.HTTPResponse, removed.ApplicationproblemJSON400,
		removed.ApplicationproblemJSON503, removed.ApplicationproblemJSONDefault)
}

// AddLockHolder names principal at the lock, as git's, until the time given where there is one. Only a clearance may end.
func (c *Client) AddLockHolder(ctx context.Context, ref LockRef, role LockRole, principal string, until *time.Time) error {
	added, err := c.api.AddLockHolderWithResponse(ctx, ref.Project, ref.Name,
		&doors.AddLockHolderParams{},
		doors.LockHolderRequest{Principal: principal, Role: doors.LockHolderRequestRole(role), EndsAt: until})
	if err != nil {
		return fmt.Errorf("naming %q as %s at lock %q of project %q: %w", principal, role, ref.Name, ref.Project, err)
	}

	return lockOutcome(added.JSON200 != nil, added.HTTPResponse, added.ApplicationproblemJSON400,
		added.ApplicationproblemJSON503, added.ApplicationproblemJSONDefault)
}

// RemoveLockHolder takes back what git named principal for at the lock. The catalog leaves what a lock manager named
// them for.
func (c *Client) RemoveLockHolder(ctx context.Context, ref LockRef, role LockRole, principal string) error {
	removed, err := c.api.RemoveLockHolderWithResponse(ctx, ref.Project, ref.Name,
		&doors.RemoveLockHolderParams{},
		doors.LockHolderName{Principal: principal, Role: doors.LockHolderNameRole(role)})
	if err != nil {
		return fmt.Errorf("removing %q as %s at lock %q of project %q: %w", principal, role, ref.Name, ref.Project, err)
	}

	return lockOutcome(removed.JSON200 != nil, removed.HTTPResponse, removed.ApplicationproblemJSON400,
		removed.ApplicationproblemJSON503, removed.ApplicationproblemJSONDefault)
}

// PlaceLock places the lock on namespace, as git's, and answers the lock. The namespace need not exist. It is ErrNotFound
// where the project has no such warehouse, and ErrConcurrentChange where it can be placed only later.
func (c *Client) PlaceLock(ctx context.Context, ref LockRef, namespace string) (*Lock, error) {
	placed, err := c.api.PlaceLockWithResponse(ctx, ref.Project, ref.Name,
		&doors.PlaceLockParams{},
		doors.LockPlaceRequest{Id: namespace, Kind: doors.LabelScopeNamespace})
	if err != nil {
		return nil, fmt.Errorf("placing lock %q of project %q on %q: %w", ref.Name, ref.Project, namespace, err)
	}

	lock, err := lockAnswered(placed.JSON200, placed.HTTPResponse, placed.ApplicationproblemJSON400, placed.ApplicationproblemJSON503,
		placed.ApplicationproblemJSONDefault)

	return lock, laterOr(err)
}

// LiftLock lifts the lock from a namespace git placed it on. The catalog leaves a place a lock manager chose.
func (c *Client) LiftLock(ctx context.Context, ref LockRef, namespace string) error {
	var kind doors.LockLiftRequest_Kind
	if err := kind.FromLabelScope(doors.LabelScopeNamespace); err != nil {
		return fmt.Errorf("naming a namespace to lift lock %q from: %w", ref.Name, err)
	}

	lifted, err := c.api.LiftLockWithResponse(ctx, ref.Project, ref.Name,
		&doors.LiftLockParams{},
		doors.LockLiftRequest{Id: namespace, Kind: kind})
	if err != nil {
		return fmt.Errorf("lifting lock %q of project %q from %q: %w", ref.Name, ref.Project, namespace, err)
	}

	return lockOutcome(lifted.JSON200 != nil, lifted.HTTPResponse, lifted.ApplicationproblemJSON400,
		lifted.ApplicationproblemJSON503, lifted.ApplicationproblemJSONDefault)
}

// ReleaseLock hands the lock back to its doors with its places and holders, and those of managers git appointed, clearing
// git's mark on each. It lifts nothing and removes nobody.
func (c *Client) ReleaseLock(ctx context.Context, ref LockRef, managers []string) error {
	released, err := c.api.ReleaseLockWithResponse(ctx, ref.Project, ref.Name,
		&doors.ReleaseLockParams{},
		doors.LockReleaseRequest{Managers: managers})
	if err != nil {
		return fmt.Errorf("releasing lock %q of project %q: %w", ref.Name, ref.Project, err)
	}

	return lockOutcome(released.JSON200 != nil, released.HTTPResponse, released.ApplicationproblemJSON400,
		released.ApplicationproblemJSON503, released.ApplicationproblemJSONDefault)
}

// ExpectLocks names the locks project waits for, in place of those it expected. A name added whose lock does not stand
// keeps everybody from the project's rows until it does. It is ErrConcurrentChange where they can be named only later.
func (c *Client) ExpectLocks(ctx context.Context, project string, names []string) error {
	expected, err := c.api.ExpectLocksWithResponse(ctx, project,
		&doors.ExpectLocksParams{},
		doors.ExpectedLocksRequest{Names: names})
	if err != nil {
		return fmt.Errorf("naming the locks project %q expects: %w", project, err)
	}

	return laterOr(lockOutcome(expected.JSON200 != nil, expected.HTTPResponse, expected.ApplicationproblemJSON400,
		expected.ApplicationproblemJSON503, expected.ApplicationproblemJSONDefault))
}

// laterOr is err, as ErrConcurrentChange too where the refusal carries its code. A lock's other doors answer that code for what
// does not pass by itself.
func laterOr(err error) error {
	if problem, ok := errors.AsType[*ProblemError](err); ok && problem.Code == concurrentModification {
		return fmt.Errorf("%w: %w", ErrConcurrentChange, err)
	}

	return err
}

// lockAnswered is the lock a door answered, or its refusal.
func lockAnswered(answered *doors.Lock, answer *http.Response, problems ...*doors.ProblemDetails) (*Lock, error) {
	if answered == nil {
		return nil, lockRefusal(answer, problems...)
	}

	lock := &Lock{
		Description: answered.Definition.Description,
		Git:         answered.Definition.ManagedBy != nil,
		Declared:    ptr.Deref(answered.Definition.Places, nil),
		Upkeep:      holders(answered.Upkeep),
		Cleared:     make([]LockHolder, 0, len(answered.Cleared)),
		Places:      make([]LockPlace, 0, len(answered.Places)),
	}

	for _, h := range answered.Cleared {
		lock.Cleared = append(lock.Cleared, LockHolder{
			Principal: h.Principal, Git: h.ManagedBy != nil, Settled: h.State == doors.ClearedHolderStateHeld, Until: h.EndsAt,
		})
	}

	for _, p := range answered.Places {
		kind, err := p.Kind.AsLabelScope()
		if err != nil {
			return nil, fmt.Errorf("%w: a place of lock %q: %w", ErrUnexpectedAnswer, answered.Definition.Name, err)
		}

		if kind == doors.LabelScopeNamespace {
			lock.Places = append(lock.Places, LockPlace{Namespace: p.Id, Git: p.ManagedBy != nil, State: string(p.State), Exists: p.Exists})
		}
	}

	return lock, nil
}

func holders(listed []doors.LockHolder) []LockHolder {
	held := make([]LockHolder, 0, len(listed))
	for _, h := range listed {
		held = append(held, LockHolder{Principal: h.Principal, Git: h.ManagedBy != nil, Settled: h.State == doors.LockHolderStateHeld})
	}

	return held
}

// lockOutcome is outcome, with the refusal as lockRefusal reads it.
func lockOutcome(succeeded bool, answer *http.Response, problems ...*doors.ProblemDetails) error {
	if succeeded {
		return nil
	}

	return lockRefusal(answer, problems...)
}

// lockRefusal is refusal, with a 403 as ErrMayNotDeclareLocks.
func lockRefusal(answer *http.Response, problems ...*doors.ProblemDetails) error {
	err := refusal(answer, problems...)
	if problem, ok := errors.AsType[*ProblemError](err); ok && problem.Status == http.StatusForbidden {
		return fmt.Errorf("%w: %w", ErrMayNotDeclareLocks, err)
	}

	return err
}

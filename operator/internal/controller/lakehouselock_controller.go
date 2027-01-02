package controller

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"

	"k8s.io/client-go/tools/events"
	"k8s.io/utils/ptr"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/builder"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/handler"
	logf "sigs.k8s.io/controller-runtime/pkg/log"
	"sigs.k8s.io/controller-runtime/pkg/predicate"
	"sigs.k8s.io/controller-runtime/pkg/reconcile"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
)

// LockFinalizer holds a resource until the operator has released the lock it declares.
const LockFinalizer = "sjobod.dev/lock"

// LockCatalog is the part of the catalog a lock's reconcile calls.
type LockCatalog interface {
	ReadLock(ctx context.Context, ref catalog.LockRef) (*catalog.Lock, error)
	DefineLock(ctx context.Context, ref catalog.LockRef, description *string, places []string) error
	LockManagers(ctx context.Context, project string) ([]catalog.LockHolder, error)
	AppointLockManager(ctx context.Context, project, principal string) error
	RemoveLockManager(ctx context.Context, project, principal string) error
	AddLockHolder(ctx context.Context, ref catalog.LockRef, role catalog.LockRole, principal string, until *time.Time) error
	RemoveLockHolder(ctx context.Context, ref catalog.LockRef, role catalog.LockRole, principal string) error
	PlaceLock(ctx context.Context, ref catalog.LockRef, namespace string) (*catalog.Lock, error)
	LiftLock(ctx context.Context, ref catalog.LockRef, namespace string) error
	ReleaseLock(ctx context.Context, ref catalog.LockRef, managers []string) error
}

// LakehouseLockReconciler makes the catalog hold each declared lock as declared. What a lock manager did at the
// catalog's doors beside it stays.
type LakehouseLockReconciler struct {
	client.Client
	Catalog LockCatalog
	// Events records what the operator found and did on a resource, where `kubectl describe` shows it.
	Events events.EventRecorder
	// Recheck is how long after a reconcile the resource is read against the catalog again.
	Recheck time.Duration
	// Scope is the projects each namespace may declare locks of.
	Scope LockScope
}

// +kubebuilder:rbac:groups=sjobod.dev,resources=lakehouselocks,verbs=get;list;watch;update;patch
// +kubebuilder:rbac:groups=sjobod.dev,resources=lakehouselocks/status,verbs=get;update;patch
// +kubebuilder:rbac:groups=sjobod.dev,resources=lakehouselocks/finalizers,verbs=update

// Reconcile makes the catalog hold the resource's lock as declared, or, once the resource is deleted, releases the lock.
func (r *LakehouseLockReconciler) Reconcile(ctx context.Context, req ctrl.Request) (ctrl.Result, error) {
	var lock sjobodv1alpha1.LakehouseLock
	if err := r.Get(ctx, req.NamespacedName, &lock); err != nil {
		return ctrl.Result{}, client.IgnoreNotFound(err)
	}

	// Check this before anything else: the catalog cannot tell one namespace's request from another's.
	if !r.Scope.allows(lock.Namespace, lock.Spec.ProjectRef.ID) {
		return r.declarations().outside(ctx, &lock, lockObject(lock.Spec), LockFinalizer)
	}

	ofProject, err := r.ofProject(ctx, &lock)
	if err != nil {
		return ctrl.Result{}, err
	}

	others := objects(slices.DeleteFunc(slices.Clone(ofProject), func(other sjobodv1alpha1.LakehouseLock) bool {
		return other.Spec.Name != lock.Spec.Name
	}))

	if !lock.DeletionTimestamp.IsZero() {
		if err := r.bequeath(ctx, &lock, others); err != nil {
			return ctrl.Result{}, err
		}
	}

	if holder := holderOf(&lock, others, LockFinalizer); holder != nil {
		return r.declarations().yield(ctx, &lock, holder, lockObject(lock.Spec), LockFinalizer)
	}

	if !lock.DeletionTimestamp.IsZero() {
		return r.declarations().finish(ctx, &lock, others, inItsNamespace(&lock), r.ending(&lock, ofProject))
	}

	if wrong := misdeclared(lock.Spec, time.Now()); wrong != "" {
		return r.declarations().refused(ctx, &lock, wrong)
	}

	if err := r.declarations().hold(ctx, &lock, LockFinalizer); err != nil {
		return ctrl.Result{}, err
	}

	return r.converge(ctx, &lock, ofProject)
}

func (r *LakehouseLockReconciler) declarations() declarations {
	return declarations{client: r.Client, events: r.Events, recheck: r.Recheck, scopedBy: lockList}
}

// lockObject names the lock a resource declares in a status message.
func lockObject(spec sjobodv1alpha1.LakehouseLockSpec) string {
	return fmt.Sprintf("lock %q of project %q", spec.Name, spec.ProjectRef.ID)
}

func lockRef(spec sjobodv1alpha1.LakehouseLockSpec) catalog.LockRef {
	return catalog.LockRef{Project: spec.ProjectRef.ID, Name: spec.Name}
}

// placesOf are the declared places by their names in the catalog.
func placesOf(spec sjobodv1alpha1.LakehouseLockSpec) []string {
	places := make([]string, 0, len(spec.Places))
	for _, place := range spec.Places {
		places = append(places, placeOf(place))
	}

	return places
}

// placeOf is the place's name in the catalog.
func placeOf(place sjobodv1alpha1.LockedPlace) string {
	return strings.Join(append([]string{place.Warehouse}, place.Path...), "$")
}

// ofProject are the resources that declare a lock of lock's project in a namespace that may declare one.
func (r *LakehouseLockReconciler) ofProject(ctx context.Context, lock *sjobodv1alpha1.LakehouseLock) ([]sjobodv1alpha1.LakehouseLock, error) {
	project := lock.Spec.ProjectRef.ID

	var listed sjobodv1alpha1.LakehouseLockList
	if err := r.List(ctx, &listed, client.MatchingFields{lockProjectField: project}); err != nil {
		return nil, fmt.Errorf("listing the resources that declare a lock of project %q: %w", project, err)
	}

	return slices.DeleteFunc(listed.Items, func(other sjobodv1alpha1.LakehouseLock) bool {
		return !r.Scope.allows(other.Namespace, project)
	}), nil
}

// namedElsewhere says whether a resource other than lock, and which counts admits, names principal as a manager.
func namedElsewhere(
	lock *sjobodv1alpha1.LakehouseLock,
	ofProject []sjobodv1alpha1.LakehouseLock,
	counts func(sjobodv1alpha1.LakehouseLock) bool,
) func(principal string) bool {
	return func(principal string) bool {
		return slices.ContainsFunc(ofProject, func(other sjobodv1alpha1.LakehouseLock) bool {
			return other.UID != lock.UID && counts(other) && slices.Contains(other.Spec.Managers, principal)
		})
	}
}

// bequeath records the managers a deleted resource appointed on the one that takes its lock over, which would otherwise
// not know which of them git once named and no longer does.
func (r *LakehouseLockReconciler) bequeath(ctx context.Context, lock *sjobodv1alpha1.LakehouseLock, others []client.Object) error {
	for _, other := range others {
		heir, ok := other.(*sjobodv1alpha1.LakehouseLock)
		if !ok || heir.UID == lock.UID || !heir.DeletionTimestamp.IsZero() {
			continue
		}

		before := heir.DeepCopy()
		if heir.Status.Managers = union(heir.Status.Managers, lock.Status.Managers); len(heir.Status.Managers) == len(before.Status.Managers) {
			continue
		}

		if err := r.Status().Patch(ctx, heir, client.MergeFrom(before)); err != nil {
			return fmt.Errorf("recording the managers of %s on %s/%s: %w", lockObject(lock.Spec), heir.Namespace, heir.Name, err)
		}
	}

	return nil
}

// converge makes the catalog hold the lock as declared, reporting drift before it corrects it.
func (r *LakehouseLockReconciler) converge(
	ctx context.Context,
	lock *sjobodv1alpha1.LakehouseLock,
	ofProject []sjobodv1alpha1.LakehouseLock,
) (ctrl.Result, error) {
	object, ref := lockObject(lock.Spec), lockRef(lock.Spec)

	held, err := r.Catalog.ReadLock(ctx, ref)
	if err != nil && !errors.Is(err, catalog.ErrNotFound) {
		return r.declarations().answered(ctx, lock, object, err)
	}

	if held != nil && !held.Git && !lock.Spec.Adopt {
		return r.declarations().notAdopted(ctx, lock, object)
	}

	managers, err := r.Catalog.LockManagers(ctx, ref.Project)
	if err != nil {
		return r.unmade(ctx, lock, object, err)
	}

	// Recorded before the first is appointed, so an appointment whose answer is lost is still known to be this resource's.
	if err := r.declarations().writeStatus(ctx, lock, func(*sjobodv1alpha1.DeclarationStatus) {
		lock.Status.Managers = union(lock.Status.Managers, lock.Spec.Managers)
	}); err != nil {
		return ctrl.Result{}, err
	}

	named := namedElsewhere(lock, ofProject, func(sjobodv1alpha1.LakehouseLock) bool { return true })

	differs := lockDifferences(lock, held, managers, named, time.Now())
	if err := r.reportDrift(ctx, lock, differs); err != nil {
		return ctrl.Result{}, err
	}

	if !differs.none() {
		if held, err = r.corrected(ctx, lock, differs); err != nil {
			return r.unmade(ctx, lock, object, err)
		}
	}

	return r.declarations().answered(ctx, lock, object, nil, func() {
		setWaiting(lock.Declared(), lock.Generation, ReasonResolved, "everything the lock names stands")

		lock.Status.Places = placesShown(lock.Spec, held)
		// One another resource names stays recorded, since that resource may stop naming it before it is ever reconciled.
		lock.Status.Managers = slices.DeleteFunc(lock.Status.Managers, func(principal string) bool {
			return !slices.Contains(lock.Spec.Managers, principal) && !named(principal)
		})
	})
}

// reportDrift records what differs where the last reconcile left nothing to make.
func (r *LakehouseLockReconciler) reportDrift(ctx context.Context, lock *sjobodv1alpha1.LakehouseLock, differs lockDifference) error {
	if differs.none() || !wasReady(lock) {
		return nil
	}

	return r.declarations().drifted(ctx, lock, differs.String())
}

// corrected is the lock once what differs is made as declared.
func (r *LakehouseLockReconciler) corrected(ctx context.Context, lock *sjobodv1alpha1.LakehouseLock, differs lockDifference) (*catalog.Lock, error) {
	ref := lockRef(lock.Spec)
	if err := r.correct(ctx, ref, lock.Spec, differs); err != nil {
		return nil, err
	}

	held, err := r.Catalog.ReadLock(ctx, ref)

	return held, settled(err)
}

// unmade reports what kept the lock from being made as declared: a wait for the project or a warehouse, or the
// catalog's answer.
func (r *LakehouseLockReconciler) unmade(ctx context.Context, lock *sjobodv1alpha1.LakehouseLock, object string, err error) (ctrl.Result, error) {
	waiting := wait{}
	if missing, ok := errors.AsType[*warehousesMissingError](err); ok && !partRefused(err) && !concurrent(err) {
		waiting = wait{ReasonWarehouseMissing, missing.Error()}
	} else if errors.Is(err, catalog.ErrNotFound) {
		waiting = wait{ReasonProjectMissing, fmt.Sprintf("the catalog holds no project %q; the lock is made once it does", lock.Spec.ProjectRef.ID)}
	}

	if waiting.none() {
		return r.declarations().answered(ctx, lock, object, err)
	}

	return ctrl.Result{RequeueAfter: r.declarations().next()}, r.declarations().awaiting(ctx, lock, waiting, func() {
		noConflict(lock.Declared(), lock.Generation)
		setAnswered(lock.Declared(), lock.Generation)
	})
}

// warehousesMissingError names every declared place where the project lacks the warehouse of at least one. It does not say
// which: the catalog answers a place in another project's warehouse otherwise than one in none, and the author of the resource may
// not learn that the warehouse of another project exists.
type warehousesMissingError struct {
	places []string
}

func (e *warehousesMissingError) Error() string {
	return "the project has no warehouse for at least one of " + strings.Join(e.places, ", ") +
		"; the lock is placed there once it does, and lifted from nowhere before"
}

// correct makes the catalog hold what differs as declared. A refusal of somebody the lock names, or of one place, is kept
// and told once the rest is made, so a mistyped account leaves no place open; any other error stops it. Whoever git no
// longer lets in goes first, and the places come last: the lock refuses everybody nobody let in. The definition names all
// of them before any is laid, since a project that waits for the lock opens once every place it names is locked.
func (r *LakehouseLockReconciler) correct(ctx context.Context, ref catalog.LockRef, spec sjobodv1alpha1.LakehouseLockSpec, differs lockDifference) error {
	if differs.definition {
		if err := r.Catalog.DefineLock(ctx, ref, spec.Description, placesOf(spec)); errors.Is(err, catalog.ErrForeignPlace) {
			return &warehousesMissingError{places: placesOf(spec)}
		} else if err != nil {
			return err
		}
	}

	var refused refusals
	if err := r.name(ctx, ref, differs, &refused); err != nil {
		return err
	}

	return r.place(ctx, ref, spec, differs, refused)
}

// name makes the managers and holders of the lock the declared ones, and keeps what is refused of them in refused.
//
// The door places no lock in a project without a lock manager. So a manager is appointed before another is removed, none is
// removed after a refused appointment, and a lock whose managers are all refused stays unplaced by the door's own refusal.
func (r *LakehouseLockReconciler) name(ctx context.Context, ref catalog.LockRef, differs lockDifference, refused *refusals) error {
	for _, holder := range differs.undeclared {
		err := settled(r.Catalog.RemoveLockHolder(ctx, ref, holder.role, holder.principal))
		if err := refused.keep("removing "+holder.String(), err); err != nil {
			return err
		}
	}

	dismissed, before := differs.dismissed, len(*refused)

	for _, principal := range differs.appointed {
		if err := refused.keep("appointing "+principal, r.Catalog.AppointLockManager(ctx, ref.Project, principal)); err != nil {
			return err
		}
	}

	if len(*refused) > before {
		dismissed = nil
	}

	for _, principal := range dismissed {
		if err := refused.keep("dismissing "+principal, r.Catalog.RemoveLockManager(ctx, ref.Project, principal)); err != nil {
			return err
		}
	}

	for _, holder := range differs.missing {
		err := settled(r.Catalog.AddLockHolder(ctx, ref, holder.role, holder.principal, holder.until))
		if err := refused.keep("naming "+holder.String(), err); err != nil {
			return err
		}
	}

	return nil
}

// place places the lock where it is missing, and lifts it from the places git no longer names only once every one it
// does name is locked and nothing was refused, so that what moves from one to another is never open.
func (r *LakehouseLockReconciler) place(ctx context.Context, ref catalog.LockRef, spec sjobodv1alpha1.LakehouseLockSpec, differs lockDifference, refused refusals) error {
	absent := false

	for _, namespace := range differs.unplaced {
		_, err := r.Catalog.PlaceLock(ctx, ref, namespace)
		if errors.Is(err, catalog.ErrNotFound) {
			absent = true

			continue
		}

		if err := refused.keep("placing the lock on "+namespace, err); err != nil {
			return err
		}
	}

	if absent {
		refused = append(refused, &warehousesMissingError{places: placesOf(spec)})
	}

	if len(refused) > 0 {
		return errors.Join(refused...)
	}

	if len(differs.unplaced) == 0 && len(differs.leftover) == 0 {
		return nil
	}

	held, err := r.Catalog.ReadLock(ctx, ref)
	if err != nil {
		return settled(err)
	}

	if open := unplaced(spec, held); len(open) > 0 {
		return fmt.Errorf("%w: the lock does not refuse yet at %s", catalog.ErrUnavailable, strings.Join(open, ", "))
	}

	for _, namespace := range differs.leftover {
		if err := r.Catalog.LiftLock(ctx, ref, namespace); err != nil {
			return settled(err)
		}
	}

	return nil
}

// settled is a door's answer about a lock that stood a moment ago. An answer that there is none is not believed but asked
// for again, since it would read as a missing project or as nothing left to release.
func settled(err error) error {
	if errors.Is(err, catalog.ErrNotFound) {
		return fmt.Errorf("%w: the lock was read a moment ago, and is now answered absent", catalog.ErrUnavailable)
	}

	return err
}

// ending releases the lock with the managers only this resource names. It lifts nothing, so there is no policy to
// delete a lock by.
func (r *LakehouseLockReconciler) ending(lock *sjobodv1alpha1.LakehouseLock, ofProject []sjobodv1alpha1.LakehouseLock) ending {
	ref := lockRef(lock.Spec)
	kept := namedElsewhere(lock, ofProject, func(other sjobodv1alpha1.LakehouseLock) bool { return other.DeletionTimestamp.IsZero() })

	return ending{
		object:    lockObject(lock.Spec),
		finalizer: LockFinalizer,
		held: func(ctx context.Context) (bool, error) {
			held, err := r.Catalog.ReadLock(ctx, ref)
			if err != nil {
				return false, err
			}

			// A lock that stood before, and that this resource never took over.
			if !held.Git && len(lock.Status.Managers) == 0 {
				return false, errNotHeld
			}

			return false, nil
		},
		// The doors of a lock prove the operator's right before they answer that none stands.
		authorized: func(context.Context) error { return nil },
		release: func(ctx context.Context) error {
			// held has just read the lock, so a 404 here is no proof that it went: letting the resource go would leave it git's.
			return settled(r.Catalog.ReleaseLock(ctx, ref, slices.DeleteFunc(union(lock.Status.Managers, nil), kept)))
		},
	}
}

// union is a and what b adds to it, sorted and never nil.
func union(a, b []string) []string {
	both := slices.Concat([]string{}, a, b)
	slices.Sort(both)

	return slices.Compact(both)
}

// SetupWithManager registers the reconciler for LakehouseLock.
func (r *LakehouseLockReconciler) SetupWithManager(mgr ctrl.Manager) error {
	if err := ctrl.NewControllerManagedBy(mgr).
		For(&sjobodv1alpha1.LakehouseLock{}, builder.WithPredicates(predicate.Or[client.Object](predicate.GenerationChangedPredicate{}, deletionStarted()))).
		Watches(&sjobodv1alpha1.LakehouseLock{}, handler.EnqueueRequestsFromMapFunc(r.sameLock), builder.WithPredicates(arrivedOrGone())).
		Watches(&sjobodv1alpha1.LakehouseProject{}, handler.EnqueueRequestsFromMapFunc(r.naming), builder.WithPredicates(readinessChanged())).
		Watches(&sjobodv1alpha1.LakehouseWarehouse{}, handler.EnqueueRequestsFromMapFunc(r.naming), builder.WithPredicates(readinessChanged())).
		WithOptions(retrying(r.Recheck)).
		Complete(traced("LakehouseLock", r)); err != nil {
		return fmt.Errorf("registering the lakehouselock controller: %w", err)
	}

	return nil
}

// sameLock are the other resources that declare the lock o declares.
func (r *LakehouseLockReconciler) sameLock(ctx context.Context, o client.Object) []reconcile.Request {
	lock, ok := o.(*sjobodv1alpha1.LakehouseLock)
	if !ok {
		return nil
	}

	return r.requests(ctx, func(other sjobodv1alpha1.LakehouseLock) bool {
		return other.UID != lock.UID && lockRef(other.Spec) == lockRef(lock.Spec)
	})
}

// naming are the lock resources that name what the project or warehouse resource o declares, in any namespace: they
// name it by its id in the catalog.
func (r *LakehouseLockReconciler) naming(ctx context.Context, o client.Object) []reconcile.Request {
	return r.requests(ctx, func(lock sjobodv1alpha1.LakehouseLock) bool {
		switch named := o.(type) {
		case *sjobodv1alpha1.LakehouseProject:
			return lock.Spec.ProjectRef.ID == named.Spec.ID
		case *sjobodv1alpha1.LakehouseWarehouse:
			return slices.ContainsFunc(lock.Spec.Places, func(place sjobodv1alpha1.LockedPlace) bool { return place.Warehouse == named.Spec.ID })
		default:
			return false
		}
	})
}

func (r *LakehouseLockReconciler) requests(ctx context.Context, wanted func(sjobodv1alpha1.LakehouseLock) bool) []reconcile.Request {
	var listed sjobodv1alpha1.LakehouseLockList
	if err := r.List(ctx, &listed); err != nil {
		// A map function has no error to return: the locks are reconciled again on their recheck.
		logf.FromContext(ctx).Error(err, "the lock resources could not be listed")

		return nil
	}

	return requestsOf(objects(slices.DeleteFunc(listed.Items, func(lock sjobodv1alpha1.LakehouseLock) bool { return !wanted(lock) })))
}

// placesShown are the declared places as held, for the resource's status.
func placesShown(spec sjobodv1alpha1.LakehouseLockSpec, held *catalog.Lock) []sjobodv1alpha1.PlaceStatus {
	shown := make([]sjobodv1alpha1.PlaceStatus, 0, len(spec.Places))

	for _, place := range spec.Places {
		for _, lies := range held.Places {
			if lies.Namespace == placeOf(place) {
				shown = append(shown, sjobodv1alpha1.PlaceStatus{Namespace: lies.Namespace, State: lies.State, Exists: lies.Exists})
			}
		}
	}

	return shown
}

func sameDefinition(held *catalog.Lock, spec sjobodv1alpha1.LakehouseLockSpec) bool {
	return ptr.Deref(held.Description, "") == ptr.Deref(spec.Description, "") &&
		slices.Equal(union(held.Declared, nil), union(placesOf(spec), nil))
}

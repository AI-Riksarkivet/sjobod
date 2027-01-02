// Package controller reconciles the lakehouse's resources with the catalog.
package controller

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strconv"
	"strings"
	"time"

	"k8s.io/apimachinery/pkg/api/equality"
	"k8s.io/client-go/tools/events"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/builder"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/handler"
	logf "sigs.k8s.io/controller-runtime/pkg/log"
	"sigs.k8s.io/controller-runtime/pkg/predicate"
	"sigs.k8s.io/controller-runtime/pkg/reconcile"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
	"sjobod.dev/operator/internal/catalog/doors"
)

// ProjectFinalizer holds a resource until the operator has released or deleted the project it declares.
const ProjectFinalizer = "sjobod.dev/project"

// ProjectCatalog is the part of the catalog a project's reconcile calls.
type ProjectCatalog interface {
	ReadProject(ctx context.Context, id string) (*doors.ProjectResponse, error)
	CreateProject(ctx context.Context, id string, adopt bool, expectsLocks []string) error
	ExpectLocks(ctx context.Context, project string, names []string) error
	SetProtection(ctx context.Context, id string, protected bool) error
	ReadPolicy(ctx context.Context, id string) (*doors.PolicyRequest, error)
	SetPolicy(ctx context.Context, id string, wanted doors.PolicyRequest) error
	DeletePolicy(ctx context.Context, id string) error
	Members(ctx context.Context, id string, rung doors.Rung) ([]catalog.Member, error)
	GrantMember(ctx context.Context, id, principal string, rung doors.Rung) error
	RevokeMember(ctx context.Context, id, user string, rung doors.Rung) error
	ReleaseProject(ctx context.Context, id string) error
	Authorized(ctx context.Context, project string) error
	DeleteProject(ctx context.Context, id string) error
}

// LakehouseProjectReconciler makes the catalog hold each declared project as declared, managed by git.
type LakehouseProjectReconciler struct {
	client.Client
	Catalog ProjectCatalog
	// Events records what the operator found and did on a resource, where `kubectl describe` shows it.
	Events events.EventRecorder
	// Recheck is how long after a reconcile the resource is read against the catalog again.
	Recheck time.Duration
	// Scope is what each watched namespace may declare.
	Scope Scope
	// Locks is which namespaces may declare locks, and so take a name off those a project waits for.
	Locks LockScope
}

// +kubebuilder:rbac:groups=sjobod.dev,resources=lakehouseprojects,verbs=get;list;watch;update;patch
// +kubebuilder:rbac:groups=sjobod.dev,resources=lakehouseprojects/status,verbs=get;update;patch
// +kubebuilder:rbac:groups=sjobod.dev,resources=lakehouseprojects/finalizers,verbs=update

// Reconcile makes the catalog hold the resource's project as declared, or, once the resource is deleted, releases or
// deletes the project as its deletion policy says.
func (r *LakehouseProjectReconciler) Reconcile(ctx context.Context, req ctrl.Request) (ctrl.Result, error) {
	var project sjobodv1alpha1.LakehouseProject
	if err := r.Get(ctx, req.NamespacedName, &project); err != nil {
		return ctrl.Result{}, client.IgnoreNotFound(err)
	}

	id := project.Spec.ID

	others, err := r.declaring(ctx, id)
	if err != nil {
		return ctrl.Result{}, err
	}

	// Check this before any door is called: the catalog cannot tell one namespace's request from another's.
	allowed := r.Scope.project(project.Namespace, id)
	others = inScope(&project, others, func(namespace string) bool { return r.Scope.project(namespace, id) })

	if holder := holderOf(&project, others, ProjectFinalizer); allowed && holder != nil {
		return r.declarations().yield(ctx, &project, holder, projectObject(id), ProjectFinalizer)
	}

	if !project.DeletionTimestamp.IsZero() {
		if waiting, err := r.dependentsRemain(ctx, &project); err != nil || waiting {
			return ctrl.Result{RequeueAfter: r.declarations().next()}, err
		}

		if !allowed {
			return r.declarations().outside(ctx, &project, others, r.ending(&project))
		}

		return r.declarations().finish(ctx, &project, others, inItsNamespace(&project), r.ending(&project))
	}

	if !allowed {
		return r.declarations().outside(ctx, &project, others, r.ending(&project))
	}

	if err := r.declarations().hold(ctx, &project, ProjectFinalizer); err != nil {
		return ctrl.Result{}, err
	}

	return r.converge(ctx, &project)
}

func (r *LakehouseProjectReconciler) declarations() declarations {
	return declarations{client: r.Client, events: r.Events, recheck: r.Recheck, scope: r.Scope, scopedBy: watchList}
}

// dependentsRemain says whether warehouse, role or grant resources still name a deleted project resource. They are ended
// first, since the deletion of each reads its project through this resource.
func (r *LakehouseProjectReconciler) dependentsRemain(ctx context.Context, project *sjobodv1alpha1.LakehouseProject) (bool, error) {
	naming := []client.ListOption{client.InNamespace(project.Namespace), client.MatchingFields{projectRefField: project.Name}}

	var warehouses sjobodv1alpha1.LakehouseWarehouseList
	if err := r.List(ctx, &warehouses, naming...); err != nil {
		return false, fmt.Errorf("listing the warehouse resources that name %s/%s: %w", project.Namespace, project.Name, err)
	}

	var roles sjobodv1alpha1.LakehouseRoleList
	if err := r.List(ctx, &roles, naming...); err != nil {
		return false, fmt.Errorf("listing the role resources that name %s/%s: %w", project.Namespace, project.Name, err)
	}

	names := make([]string, 0, len(warehouses.Items)+len(roles.Items))
	for i := range warehouses.Items {
		names = append(names, "warehouse "+warehouses.Items[i].Name)
	}

	for i := range roles.Items {
		names = append(names, "role "+roles.Items[i].Name)
	}

	return r.declarations().dependentsRemain(ctx, project, names...)
}

// projectObject names project id in a status message.
func projectObject(id string) string {
	return fmt.Sprintf("project %q", id)
}

// declaring are the resources of every watched namespace that declare project id.
func (r *LakehouseProjectReconciler) declaring(ctx context.Context, id string) ([]client.Object, error) {
	var listed sjobodv1alpha1.LakehouseProjectList
	if err := r.List(ctx, &listed, client.MatchingFields{idField: id}); err != nil {
		return nil, fmt.Errorf("listing the resources that declare project %q: %w", id, err)
	}

	return objects(listed.Items), nil
}

// converge makes the catalog hold the project as declared, reporting drift before it corrects it.
func (r *LakehouseProjectReconciler) converge(ctx context.Context, project *sjobodv1alpha1.LakehouseProject) (ctrl.Result, error) {
	id := project.Spec.ID

	record, err := r.Catalog.ReadProject(ctx, id)
	made := false

	if errors.Is(err, catalog.ErrNotFound) {
		if err = r.Catalog.CreateProject(ctx, id, project.Spec.Adopt, project.Spec.ExpectsLocks); err == nil {
			made = true
			record, err = r.Catalog.ReadProject(ctx, id)
		}
	}

	if catalog.NotDeclaredByGit(err) {
		return r.declarations().notAdopted(ctx, project, projectObject(id))
	}

	var admins []catalog.Member
	if err == nil {
		admins, err = r.Catalog.Members(ctx, id, catalog.AdminRung)
	}

	var policy *doors.PolicyRequest
	if err == nil {
		policy, err = r.Catalog.ReadPolicy(ctx, id)
	}

	if err != nil {
		return r.declarations().answered(ctx, project, projectObject(id), err)
	}

	differs := differences(project.Spec, record, admins, policy, r.Locks.allows(project.Namespace, id))
	if differs.none() {
		return r.declarations().answered(ctx, project, projectObject(id), keptLocks(project, differs.kept))
	}

	if !made && wasReady(project) {
		if err := r.declarations().drifted(ctx, project, differs.String()); err != nil {
			return ctrl.Result{}, err
		}
	}

	err = r.correct(ctx, id, differs)
	if kept := keptLocks(project, differs.kept); kept != nil {
		refused := refusals{kept}
		if err = refused.keep("the rest of the project", err); err == nil {
			err = errors.Join(refused...)
		}
	}

	return r.declarations().answered(ctx, project, projectObject(id), err)
}

// correct makes the catalog hold what differs as declared. It grants before it revokes, since the catalog refuses to
// leave a project with no administrator. The locks the project waits for come first, so nobody is let in before them.
func (r *LakehouseProjectReconciler) correct(ctx context.Context, id string, differs difference) error {
	if differs.expects != nil {
		if err := r.Catalog.ExpectLocks(ctx, id, differs.expects.declared); err != nil {
			return err
		}
	}

	for _, principal := range differs.missing {
		if err := r.Catalog.GrantMember(ctx, id, principal, catalog.AdminRung); err != nil {
			return err
		}
	}

	for _, user := range differs.undeclared {
		if err := r.Catalog.RevokeMember(ctx, id, user, catalog.AdminRung); err != nil {
			return err
		}
	}

	if differs.protected != nil {
		if err := r.Catalog.SetProtection(ctx, id, *differs.protected); err != nil {
			return err
		}
	}

	switch {
	case differs.policy == nil:
		return nil
	case differs.policy.declared == nil:
		return r.Catalog.DeletePolicy(ctx, id)
	default:
		return r.Catalog.SetPolicy(ctx, id, *differs.policy.declared)
	}
}

func (r *LakehouseProjectReconciler) ending(project *sjobodv1alpha1.LakehouseProject) ending {
	id := project.Spec.ID

	return ending{
		object:    projectObject(id),
		finalizer: ProjectFinalizer,
		deleting:  project.Spec.DeletionPolicy == sjobodv1alpha1.DeletionPolicyDelete,
		protected: project.Spec.Protected,
		held: func(ctx context.Context) (bool, error) {
			record, err := r.Catalog.ReadProject(ctx, id)
			if err != nil {
				return false, cannotExist(err)
			}

			return record.Protected != nil && *record.Protected, nil
		},
		authorized: func(ctx context.Context) error { return r.Catalog.Authorized(ctx, id) },
		release:    func(ctx context.Context) error { return r.Catalog.ReleaseProject(ctx, id) },
		unprotect:  func(ctx context.Context) error { return r.Catalog.SetProtection(ctx, id, false) },
		remove:     func(ctx context.Context) error { return r.Catalog.DeleteProject(ctx, id) },
	}
}

// difference is what the catalog holds otherwise than the resource declares.
type difference struct {
	// expects is set where the project waits for other locks than declared.
	expects *locksDiffer
	// kept are the locks it waits for that the resource no longer declares and may not take off. They are no part of
	// what is corrected.
	kept []string
	// missing are declared admins the catalog does not hold, by principal.
	missing []string
	// undeclared are admins git granted that the resource no longer declares, as the catalog names them.
	undeclared []string
	// protected is the declared protection, where the catalog holds the other.
	protected *bool
	// policy is set where the catalog holds another maintenance policy than the declared one.
	policy *policyDiffers
}

// locksDiffer is the locks a project waits for in the catalog, otherwise than declared.
type locksDiffer struct {
	declared, held []string
}

// expectedDifference compares the locks a project waits for with the declared ones, or is nil where they agree. Without
// mayTakeOff the held names that are not declared are kept, and sent along with any added: to take one off opens rows.
func expectedDifference(declared, held []string, mayTakeOff bool) (*locksDiffer, []string) {
	differ := locksDiffer{declared: union(declared, nil), held: held}

	var kept []string
	if !mayTakeOff {
		kept = slices.DeleteFunc(union(held, nil), func(name string) bool { return slices.Contains(declared, name) })
		differ.declared = union(declared, kept)
	}

	if slices.Equal(differ.declared, union(held, nil)) {
		return nil, kept
	}

	return &differ, kept
}

// keptLocks refuses to take names off the locks project waits for, or is nil where there is none to take off.
func keptLocks(project *sjobodv1alpha1.LakehouseProject, names []string) error {
	if len(names) == 0 {
		return nil
	}

	return &stepRefusedError{fmt.Sprintf("the project still expects the locks %s, which this resource does not name: to take one off opens rows, and "+
		"namespace %s is not allowed to declare locks of %s (the operator's %s list)",
		strings.Join(names, ", "), project.Namespace, projectObject(project.Spec.ID), lockList)}
}

// policyDiffers is a maintenance policy the catalog holds otherwise than declared; nil is no policy, on either side.
type policyDiffers struct {
	declared, held *doors.PolicyRequest
}

// policyDifference compares the maintenance policy the catalog holds with the declared one, or is nil where they agree.
func policyDifference(spec *sjobodv1alpha1.MaintenancePolicy, held *doors.PolicyRequest) *policyDiffers {
	var declared *doors.PolicyRequest
	if spec != nil {
		declared = &doors.PolicyRequest{
			RetentionDays:          wide(spec.RetentionDays),
			RetainVersions:         wide(spec.RetainVersions),
			CleanupEnabled:         &spec.CleanupEnabled,
			CompactEnabled:         &spec.CompactEnabled,
			OptimizeIndicesEnabled: &spec.OptimizeIndicesEnabled,
			CompactIntervalHours:   wide(spec.CompactIntervalHours),
			TargetRowsPerFragment:  wide(spec.TargetRowsPerFragment),
		}
	}

	if equality.Semantic.DeepEqual(declared, held) {
		return nil
	}

	return &policyDiffers{declared: declared, held: held}
}

func wide(number *int32) *int {
	if number == nil {
		return nil
	}

	return new(int(*number))
}

// policyOf spells a maintenance policy for a status message.
func policyOf(policy *doors.PolicyRequest) string {
	if policy == nil {
		return "none"
	}

	number := func(n *int) string {
		if n == nil {
			return "default"
		}

		return strconv.Itoa(*n)
	}
	enabled := func(b *bool) string { return strconv.FormatBool(b == nil || *b) }

	return strings.Join([]string{
		"retentionDays " + number(policy.RetentionDays),
		"retainVersions " + number(policy.RetainVersions),
		"cleanupEnabled " + enabled(policy.CleanupEnabled),
		"compactEnabled " + enabled(policy.CompactEnabled),
		"optimizeIndicesEnabled " + enabled(policy.OptimizeIndicesEnabled),
		"compactIntervalHours " + number(policy.CompactIntervalHours),
		"targetRowsPerFragment " + number(policy.TargetRowsPerFragment),
	}, ", ")
}

// differences compares the catalog's record, admins and maintenance policy of a project with its declaration. An
// undeclared admin granted at a door is no difference.
func differences(
	spec sjobodv1alpha1.LakehouseProjectSpec,
	record *doors.ProjectResponse,
	admins []catalog.Member,
	policy *doors.PolicyRequest,
	mayTakeOff bool,
) difference {
	differs := difference{policy: policyDifference(spec.MaintenancePolicy, policy)}
	differs.expects, differs.kept = expectedDifference(spec.ExpectsLocks, record.ExpectedLocks.Names, mayTakeOff)

	held := make(map[string]bool, len(admins))
	for _, admin := range admins {
		held[admin.User] = true
	}

	declared := make(map[string]bool, len(spec.Admins))
	for _, principal := range spec.Admins {
		declared[catalog.UserOf(principal)] = true

		if !held[catalog.UserOf(principal)] {
			differs.missing = append(differs.missing, principal)
		}
	}

	for _, admin := range admins {
		if admin.Git && !declared[admin.User] {
			differs.undeclared = append(differs.undeclared, admin.User)
		}
	}

	if protected := record.Protected != nil && *record.Protected; protected != spec.Protected {
		differs.protected = &spec.Protected
	}

	return differs
}

func (d difference) none() bool {
	return d.expects == nil && len(d.missing) == 0 && len(d.undeclared) == 0 && d.protected == nil && d.policy == nil
}

func (d difference) String() string {
	var parts []string
	if d.expects != nil {
		parts = append(parts, fmt.Sprintf("waiting for locks: [%s]", strings.Join(d.expects.held, ", ")))
	}

	if len(d.missing) > 0 {
		parts = append(parts, "admins missing: "+strings.Join(d.missing, ", "))
	}

	if len(d.undeclared) > 0 {
		parts = append(parts, "admins git no longer declares: "+strings.Join(d.undeclared, ", "))
	}

	if d.protected != nil {
		parts = append(parts, fmt.Sprintf("protected: %t declared", *d.protected))
	}

	if d.policy != nil {
		parts = append(parts, "held with maintenance policy: "+policyOf(d.policy.held))
	}

	return strings.Join(parts, "; ")
}

// SetupWithManager registers the reconciler for LakehouseProject.
func (r *LakehouseProjectReconciler) SetupWithManager(mgr ctrl.Manager) error {
	if err := ctrl.NewControllerManagedBy(mgr).
		For(&sjobodv1alpha1.LakehouseProject{}, builder.WithPredicates(predicate.Or[client.Object](predicate.GenerationChangedPredicate{}, deletionStarted()))).
		Watches(&sjobodv1alpha1.LakehouseProject{}, handler.EnqueueRequestsFromMapFunc(r.sameID),
			builder.WithPredicates(arrivedOrGone())).
		Watches(&sjobodv1alpha1.LakehouseWarehouse{}, handler.EnqueueRequestsFromMapFunc(projectNamed),
			builder.WithPredicates(gone())).
		Watches(&sjobodv1alpha1.LakehouseRole{}, handler.EnqueueRequestsFromMapFunc(projectNamed),
			builder.WithPredicates(gone())).
		Watches(&sjobodv1alpha1.LakehouseGrant{}, handler.EnqueueRequestsFromMapFunc(projectNamed),
			builder.WithPredicates(gone())).
		Named("lakehouseproject").
		WithOptions(retrying(r.Recheck)).
		Complete(traced("LakehouseProject", r)); err != nil {
		return fmt.Errorf("registering the project controller: %w", err)
	}

	return nil
}

// sameID are the other resources that declare the project o declares.
func (r *LakehouseProjectReconciler) sameID(ctx context.Context, o client.Object) []reconcile.Request {
	project, ok := o.(*sjobodv1alpha1.LakehouseProject)
	if !ok {
		return nil
	}

	others, err := r.declaring(ctx, project.Spec.ID)
	if err != nil {
		// A map function has no error to return: the others are reconciled again on their recheck.
		logf.FromContext(ctx).Error(err, "the resources declaring a project could not be listed", "project", project.Spec.ID)

		return nil
	}

	return requestsFor(others, project)
}

// projectNamed is the project resource the warehouse, role or grant resource o names, in its namespace: none for a grant
// on a warehouse or a namespace.
func projectNamed(_ context.Context, o client.Object) []reconcile.Request {
	var ref sjobodv1alpha1.ProjectReference

	switch named := o.(type) {
	case *sjobodv1alpha1.LakehouseWarehouse:
		ref = named.Spec.ProjectRef
	case *sjobodv1alpha1.LakehouseRole:
		ref = named.Spec.ProjectRef
	case *sjobodv1alpha1.LakehouseGrant:
		if named.Spec.Target.ProjectRef == nil {
			return nil
		}

		ref = *named.Spec.Target.ProjectRef
	default:
		return nil
	}

	return []reconcile.Request{{Namespace: o.GetNamespace(), Name: ref.Name}}
}

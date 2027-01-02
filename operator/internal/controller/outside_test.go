package controller

import (
	"context"
	"slices"
	"testing"
	"time"

	openapi_types "github.com/oapi-codegen/runtime/types"
	apierrors "k8s.io/apimachinery/pkg/api/errors"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/apimachinery/pkg/runtime"
	"k8s.io/apimachinery/pkg/types"
	"k8s.io/client-go/tools/events"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/client/fake"
	"sigs.k8s.io/controller-runtime/pkg/reconcile"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
	"sjobod.dev/operator/internal/catalog/doors"
)

// releasedCatalog holds a lock that git declares and records the managers it is released with. Any other door panics.
type releasedCatalog struct {
	LockCatalog
	released [][]string
}

func (c *releasedCatalog) ReadLock(context.Context, catalog.LockRef) (*catalog.Lock, error) {
	return heldLock(), nil
}

func (c *releasedCatalog) ReleaseLock(_ context.Context, _ catalog.LockRef, managers []string) error {
	c.released = append(c.released, managers)

	return nil
}

// TestADeletedLockResourceOfAnUnlistedNamespaceChangesNothing deletes a resource whose finalizer and status anybody who
// may write there could have set by hand.
func TestADeletedLockResourceOfAnUnlistedNamespaceChangesNothing(t *testing.T) {
	t.Parallel()

	for name, declaredToo := range map[string]bool{"alone": false, "beside one that is listed": true} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()

			outsider := declaredLock()
			outsider.Namespace, outsider.Name, outsider.UID = unlisted, pii, "outsider"
			outsider.Finalizers, outsider.DeletionTimestamp = []string{LockFinalizer}, new(metav1.Now())
			outsider.Status.Managers = []string{"dex~olga"}

			listed := declaredLock()
			listed.Namespace, listed.Name, listed.UID = listedForLocks, pii, "listed"

			objects := []client.Object{outsider}
			if declaredToo {
				objects = append(objects, listed)
			}

			held := &releasedCatalog{}
			reconciler := &LakehouseLockReconciler{
				Client: resources(t, objects...), Catalog: held, Events: events.NewFakeRecorder(1), Recheck: time.Minute,
				Scope: LockScope{listedForLocks: {acme}},
			}

			if _, err := reconciler.Reconcile(t.Context(), ctrl.Request{NamespacedName: client.ObjectKeyFromObject(outsider)}); err != nil {
				t.Fatal(err)
			}

			if len(held.released) > 0 {
				t.Errorf("released the lock with %v", held.released)
			}

			var left sjobodv1alpha1.LakehouseLock
			if err := reconciler.Get(t.Context(), client.ObjectKeyFromObject(outsider), &left); !apierrors.IsNotFound(err) {
				t.Errorf("the deleted resource is still there (%v), held by %v", err, left.Finalizers)
			}

			if !declaredToo {
				return
			}

			if err := reconciler.Get(t.Context(), client.ObjectKeyFromObject(listed), listed); err != nil {
				t.Fatal(err)
			}

			if !slices.Equal(listed.Status.Managers, []string{"dex~mina"}) {
				t.Errorf("the listed resource records the managers %v, want its own", listed.Status.Managers)
			}
		})
	}
}

// calledCatalog holds whatever it is asked for as git's, and records the doors that change something. Any other door panics.
type calledCatalog struct {
	ProjectCatalog
	WarehouseCatalog
	RoleCatalog
	GrantCatalog
	called []string
}

func (c *calledCatalog) ReadProject(context.Context, string) (*doors.ProjectResponse, error) {
	return &doors.ProjectResponse{}, nil
}

func (c *calledCatalog) ReleaseProject(_ context.Context, id string) error {
	return c.record("release project " + id)
}

func (c *calledCatalog) ReadWarehouse(context.Context, string) (*doors.WarehouseResponse, error) {
	return &doors.WarehouseResponse{Project: acme, Bucket: "sales-data"}, nil
}

func (c *calledCatalog) ReleaseWarehouse(_ context.Context, id string) error {
	return c.record("release warehouse " + id)
}

func (c *calledCatalog) ReadRole(context.Context, string, openapi_types.UUID) (*doors.Role, error) {
	return &doors.Role{Project: acme, Name: "readers"}, nil
}

func (c *calledCatalog) DeleteRole(_ context.Context, project string, _ openapi_types.UUID) error {
	return c.record("delete role of " + project)
}

func (c *calledCatalog) RevokeAccess(_ context.Context, a catalog.Access) (catalog.Outcome, error) {
	return catalog.Outcome{}, c.record("revoke " + a.Kind + " " + a.ID)
}

func (c *calledCatalog) Authorized(context.Context, string) error { return nil }

func (c *calledCatalog) Members(context.Context, string, doors.Rung) ([]catalog.Member, error) {
	return nil, nil
}

func (c *calledCatalog) GrantMember(context.Context, string, string, doors.Rung) error {
	return c.record("grant member")
}

func (c *calledCatalog) RevokeMember(context.Context, string, string, doors.Rung) error {
	return c.record("revoke member")
}

func (c *calledCatalog) record(door string) error {
	c.called = append(c.called, door)

	return nil
}

// TestADeletedResourceEndsOnlyWhatItsNamespaceMayDeclare deletes one resource of a namespace, each with its finalizer and
// status as somebody who may write there could have set them by hand.
func TestADeletedResourceEndsOnlyWhatItsNamespaceMayDeclare(t *testing.T) {
	t.Parallel()

	all := Declarable{Projects: []string{acme}, Warehouses: []string{sales}}

	tests := []struct {
		name string
		kind string
		// on is the kind a grant is made on.
		on   string
		may  Declarable
		want []string
	}{
		{name: "a project", kind: catalog.KindProject},
		{name: "a warehouse", kind: catalog.KindWarehouse, may: Declarable{Projects: []string{acme}}},
		{name: "a warehouse of a project it may not", kind: catalog.KindWarehouse, may: Declarable{Warehouses: []string{sales}}},
		{name: "a role", kind: roleKind},
		{name: "a role, allowed", kind: roleKind, may: all, want: []string{"delete role of acme"}},
		{name: "a grant on a project", kind: grantKind, on: catalog.KindProject},
		{name: "a grant on a warehouse", kind: grantKind, on: catalog.KindWarehouse, may: Declarable{Projects: []string{acme}}},
		{
			name: "a grant on a warehouse of a project it may not", kind: grantKind, on: catalog.KindWarehouse,
			may: Declarable{Warehouses: []string{sales}},
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()

			declared := declaredIn(unlisted, tt.on)
			deleted := declared[tt.kind]
			deleted.SetDeletionTimestamp(new(metav1.Now()))

			objects := []client.Object{declared[catalog.KindProject]}
			if tt.kind != catalog.KindProject {
				objects = append(objects, declared[catalog.KindWarehouse])
			}

			if tt.kind == roleKind || tt.kind == grantKind {
				objects = append(objects, deleted)
			}

			// An older resource for the same project, in a namespace that may declare nothing, holds it against nobody.
			rival := declaredIn("rivals", "")[catalog.KindProject]
			rival.SetCreationTimestamp(metav1.NewTime(time.Unix(1, 0)))

			held := &calledCatalog{}
			read := resources(t, append(objects, rival)...)

			if _, err := reconcilerOf(tt.kind, read, held, Scope{unlisted: tt.may}).Reconcile(t.Context(),
				ctrl.Request{NamespacedName: client.ObjectKeyFromObject(deleted)}); err != nil {
				t.Fatal(err)
			}

			if !slices.Equal(held.called, tt.want) {
				t.Errorf("called %v, want %v", held.called, tt.want)
			}

			if err := read.Get(t.Context(), client.ObjectKeyFromObject(deleted), deleted); !apierrors.IsNotFound(err) {
				t.Errorf("the deleted resource is still there (%v), held by %v", err, deleted.GetFinalizers())
			}
		})
	}
}

// The kinds of resource that are no target of a grant.
const (
	roleKind  = "role"
	grantKind = "grant"
)

// declaredIn is one resource of each kind in namespace, by kind: acme, its warehouse and a role, and a grant on the one on names.
func declaredIn(namespace, on string) map[string]client.Object {
	inAcme := sjobodv1alpha1.ProjectReference{Name: acme}

	project := &sjobodv1alpha1.LakehouseProject{Spec: sjobodv1alpha1.LakehouseProjectSpec{ID: acme}}
	project.Finalizers = []string{ProjectFinalizer}

	warehouse := &sjobodv1alpha1.LakehouseWarehouse{Spec: sjobodv1alpha1.LakehouseWarehouseSpec{ID: sales, Bucket: "sales-data", ProjectRef: inAcme}}
	warehouse.Finalizers = []string{WarehouseFinalizer}

	role := &sjobodv1alpha1.LakehouseRole{Spec: sjobodv1alpha1.LakehouseRoleSpec{
		Name: "readers", ProjectRef: inAcme, DeletionPolicy: sjobodv1alpha1.DeletionPolicyDelete,
	}}
	role.Finalizers, role.Status.ID = []string{RoleFinalizer}, "69a9c742-102e-483a-a347-135efdbfb249"

	target := sjobodv1alpha1.GrantTarget{ProjectRef: &inAcme}
	granted := sjobodv1alpha1.GrantedObject{Kind: on, ID: acme, User: "user:dex~olga"}

	if on == catalog.KindWarehouse {
		target, granted.ID = sjobodv1alpha1.GrantTarget{WarehouseRef: &sjobodv1alpha1.WarehouseReference{Name: sales}}, sales
	}

	grant := &sjobodv1alpha1.LakehouseGrant{Spec: sjobodv1alpha1.LakehouseGrantSpec{Target: target, Relation: "describer", Principal: "dex~olga"}}
	grant.Finalizers, grant.Status.Granted = []string{GrantFinalizer}, &granted

	declared := map[string]client.Object{
		catalog.KindProject: project, catalog.KindWarehouse: warehouse, roleKind: role, grantKind: grant,
	}
	for kind, resource := range declared {
		resource.SetNamespace(namespace)
		resource.SetUID(types.UID(namespace + "-" + kind))
		resource.SetCreationTimestamp(metav1.NewTime(time.Unix(2, 0)))
	}

	project.Name, warehouse.Name, role.Name, grant.Name = acme, sales, "readers", "olga"

	return declared
}

func reconcilerOf(kind string, read client.Client, held *calledCatalog, scope Scope) reconcile.Reconciler {
	recorder := events.NewFakeRecorder(1)

	switch kind {
	case catalog.KindProject:
		return &LakehouseProjectReconciler{Client: read, Catalog: held, Events: recorder, Recheck: time.Minute, Scope: scope}
	case catalog.KindWarehouse:
		return &LakehouseWarehouseReconciler{Client: read, Catalog: held, Events: recorder, Recheck: time.Minute, Scope: scope}
	case roleKind:
		return &LakehouseRoleReconciler{Client: read, Catalog: held, Events: recorder, Recheck: time.Minute, Scope: scope}
	default:
		return &LakehouseGrantReconciler{Client: read, Catalog: held, Events: recorder, Recheck: time.Minute, Scope: scope}
	}
}

// indexing hands IndexFields a client builder in a manager's place.
type indexing struct {
	ctrl.Manager
	built *fake.ClientBuilder
}

func (i indexing) GetFieldIndexer() client.FieldIndexer { return i }

func (i indexing) IndexField(_ context.Context, of client.Object, field string, extract client.IndexerFunc) error {
	i.built.WithIndex(of, field, extract)

	return nil
}

// resources is a cluster that holds objects, read by the operator's own indexes.
func resources(t *testing.T, objects ...client.Object) client.Client {
	t.Helper()

	scheme := runtime.NewScheme()
	if err := sjobodv1alpha1.AddToScheme(scheme); err != nil {
		t.Fatal(err)
	}

	built := fake.NewClientBuilder().WithScheme(scheme).WithObjects(objects...).WithStatusSubresource(
		&sjobodv1alpha1.LakehouseProject{}, &sjobodv1alpha1.LakehouseWarehouse{}, &sjobodv1alpha1.LakehouseRole{},
		&sjobodv1alpha1.LakehouseGrant{}, &sjobodv1alpha1.LakehouseLock{},
	)
	if err := IndexFields(t.Context(), indexing{built: built}); err != nil {
		t.Fatal(err)
	}

	return built.Build()
}

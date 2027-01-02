//go:build lane

package lane

import (
	"net/http"
	"testing"

	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"sigs.k8s.io/controller-runtime/pkg/client"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/controller"
)

// TestATenantIsTakenOverFromANamespaceThatLeftTheListThoughItsResourcesStillStand runs the operator with one list and then
// with the other, as an upgrade of its release does. No resource sets adopt.
func TestATenantIsTakenOverFromANamespaceThatLeftTheListThoughItsResourcesStillStand(t *testing.T) {
	t.Parallel()

	const home, left, arrived, id = "tenant-moving", "tenant-left", "tenant-arrived", "lane-handover"

	for _, name := range []string{home, left, arrived} {
		layOutNamespace(t, name)
	}

	spec := sjobodv1alpha1.LakehouseProjectSpec{ID: id, Admins: []string{alice}}

	var made string

	// The first operator stops with its subtest.
	t.Run("declared", func(t *testing.T) {
		startOperator(t, home, catalogURL, `{"tenant-left": {"projects": ["lane-handover"], "warehouses": ["lane-handover"]}}`, "")
		apply(t, left, "tenant", spec)
		warehouseReady(t, applyWarehouse(t, left, "tenant", ofProject("tenant", id)))
		made = roleReady(t, applyRole(t, left, "readers", inProject("tenant", "readers", bob)))
	})

	startOperator(t, home, catalogURL,
		`{"tenant-left": {}, "tenant-arrived": {"projects": ["lane-handover"], "warehouses": ["lane-handover"]}}`, "")

	spec.Admins = append(spec.Admins, bob)
	project := apply(t, arrived, "tenant", spec)
	conditionOf[sjobodv1alpha1.LakehouseProject](t, project, controller.ConditionReady, metav1.ConditionTrue, controller.ReasonDeclared)

	warehouse := applyWarehouse(t, arrived, "tenant", ofProject("tenant", id))
	warehouseReady(t, warehouse)

	readers := applyRole(t, arrived, "readers", inProject("tenant", "readers", carol))
	if taken := roleReady(t, readers); taken != made {
		t.Errorf("the role is %s, want %s, which stood", taken, made)
	}

	holds(t, id, made, carol)

	if held := projectOf(t, id); held == nil || held.ManagedBy != byGit || len(held.Admins) != 2 {
		t.Errorf("the catalog holds %+v, want it git's and administered as the listed namespace says", held)
	}

	old := client.ObjectKey{Namespace: left, Name: "tenant"}
	conditionOf[sjobodv1alpha1.LakehouseProject](t, old, controller.ConditionConflict, metav1.ConditionTrue, controller.ReasonNotAllowed)

	remove[sjobodv1alpha1.LakehouseRole](t, readers)
	remove[sjobodv1alpha1.LakehouseWarehouse](t, warehouse)
	remove[sjobodv1alpha1.LakehouseProject](t, project)
	gone[sjobodv1alpha1.LakehouseProject](t, project)

	if held := projectOf(t, id); held == nil || held.ManagedBy != byDoors {
		t.Errorf("the catalog holds %+v, want the project released to its doors", held)
	}

	if held := warehouseOf(t, id); held == nil || held.ManagedBy != byDoors {
		t.Errorf("the catalog holds %+v, want the warehouse released to its doors", held)
	}

	if held := roleOf(t, id, made); held == nil || held.ManagedBy != byDoors {
		t.Errorf("the catalog holds %+v, want the role released to its doors", held)
	}
}

func TestALockIsTakenOverAfterItsResourceWasDeletedInANamespaceThatLeftTheList(t *testing.T) {
	t.Parallel()

	const home, left, arrived, id = "locks-moving", "locks-left", "locks-arrived", "lane-lock-handover"

	for _, name := range []string{home, left, arrived} {
		layOutNamespace(t, name)
	}

	spec := lockOn(id, "pii", id)
	old := client.ObjectKey{Namespace: left, Name: "pii"}

	t.Run("declared", func(t *testing.T) {
		startOperator(t, home, catalogURL, "", `{"locks-left": ["lane-lock-handover"]}`)
		declareProject(t, home, "tenant", id)
		warehouseReady(t, applyWarehouse(t, home, "tenant", ofProject("tenant", id)))
		lockReady(t, applyLock(t, old.Namespace, old.Name, spec))
	})

	startOperator(t, home, catalogURL, "", `{"locks-left": [], "locks-arrived": ["lane-lock-handover"]}`)

	conditionOf[sjobodv1alpha1.LakehouseLock](t, old, controller.ConditionConflict, metav1.ConditionTrue, controller.ReasonNotAllowed)
	remove[sjobodv1alpha1.LakehouseLock](t, old)
	gone[sjobodv1alpha1.LakehouseLock](t, old)

	if held := lockOf(t, id, "pii"); held.Definition.ManagedBy != byGit || len(held.Places) != 1 || held.Places[0].ManagedBy != byGit {
		t.Fatalf("the catalog holds %+v, want the lock still git's on raw", held)
	}

	spec.Cleared = append(spec.Cleared, sjobodv1alpha1.Clearance{Principal: bob})
	taken := applyLock(t, arrived, "pii", spec)
	lockReady(t, taken)

	if cleared := clearedAt(t, id, "pii"); len(cleared) != 2 || cleared[alice] != byGit || cleared[bob] != byGit {
		t.Errorf("the lock lets in %v, want %s and %s, as git's", cleared, alice, bob)
	}

	remove[sjobodv1alpha1.LakehouseLock](t, taken)
	gone[sjobodv1alpha1.LakehouseLock](t, taken)

	if held := lockOf(t, id, "pii"); held.Definition.ManagedBy != "" || len(held.Places) != 1 || held.Places[0].State != lockedState {
		t.Errorf("the catalog holds %+v, want the lock on raw, no longer git's", held)
	}

	if status := call(t, auditorToken, http.MethodDelete, "/management/v1/projects/"+id+"/locks/pii/places",
		map[string]string{"kind": "namespace", "id": id + "$raw"}); status != http.StatusOK {
		t.Errorf("its manager's lift answered %d, want 200", status)
	}
}

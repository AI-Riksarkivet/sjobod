//go:build lane

package lane

import (
	"net/http"
	"slices"
	"strings"
	"testing"
	"time"

	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"sigs.k8s.io/controller-runtime/pkg/client"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/controller"
)

const (
	// rawPath is the namespace the tests lock, and lockedState what the catalog answers of one where a lock refuses.
	rawPath     = "raw"
	lockedState = "locked"
)

// holder is somebody a lock names, or a lock manager, as the catalog answers them.
type holder struct {
	Principal string `json:"principal"`
	ManagedBy string `json:"managed_by"`
}

// heldLock is the catalog's record of a lock.
type heldLock struct {
	Definition struct {
		ManagedBy string `json:"managed_by"`
	} `json:"definition"`
	Places []struct {
		ID        string `json:"id"`
		State     string `json:"state"`
		ManagedBy string `json:"managed_by"`
	} `json:"places"`
	Cleared []holder `json:"cleared"`
}

func applyLock(t *testing.T, ns, name string, spec sjobodv1alpha1.LakehouseLockSpec) client.ObjectKey {
	t.Helper()

	resource := &sjobodv1alpha1.LakehouseLock{Name: name, Namespace: ns, Spec: spec}
	if err := admin.Create(t.Context(), resource); err != nil {
		t.Fatalf("applying %s/%s: %v", ns, name, err)
	}

	return client.ObjectKeyFromObject(resource)
}

func lockReady(t *testing.T, key client.ObjectKey) *sjobodv1alpha1.LakehouseLock {
	t.Helper()

	lock, _ := conditionOf[sjobodv1alpha1.LakehouseLock](t, key, controller.ConditionReady, metav1.ConditionTrue, controller.ReasonDeclared)

	return lock
}

// lockOn declares name on the namespace raw of warehouse, managed by alice, who it lets in.
func lockOn(project, name, warehouse string) sjobodv1alpha1.LakehouseLockSpec {
	return sjobodv1alpha1.LakehouseLockSpec{
		ProjectRef: sjobodv1alpha1.CatalogProjectReference{ID: project},
		Name:       name,
		Managers:   []string{alice},
		Places:     []sjobodv1alpha1.LockedPlace{{Warehouse: warehouse, Path: []string{rawPath}}},
		Cleared:    []sjobodv1alpha1.Clearance{{Principal: alice}},
	}
}

// lockOf is the catalog's record of a lock, as its manager reads it.
func lockOf(t *testing.T, project, name string) heldLock {
	t.Helper()

	var held heldLock
	if status := catalogGet(t, "/management/v1/projects/"+project+"/locks/"+name, &held); status != http.StatusOK {
		t.Fatalf("reading lock %s of project %s answered %d", name, project, status)
	}

	return held
}

// clearedAt is who a lock lets in, each with what declares them.
func clearedAt(t *testing.T, project, name string) map[string]string {
	t.Helper()

	cleared := map[string]string{}
	for _, one := range lockOf(t, project, name).Cleared {
		cleared[one.Principal] = one.ManagedBy
	}

	return cleared
}

// declaresATable asks for a table as the holder of token and answers the door's status.
func declaresATable(t *testing.T, token, id string) int {
	t.Helper()

	return call(t, token, http.MethodPost, "/v1/table/"+id+"/declare", map[string]string{})
}

// TestAProjectInstalledFromGitInTheWorstOrderIsShutUntilItsLocksStand applies a lock before its project and the project before its
// warehouse, and leaves the other of its two locks out at first.
func TestAProjectInstalledFromGitInTheWorstOrderIsShutUntilItsLocksStand(t *testing.T) {
	t.Parallel()

	const project, warehouse = "lane-lock-worst", "lane-lock-worst-wh"

	pii := applyLock(t, locksHome, "worst-pii", lockOn(project, "pii", warehouse))
	conditionOf[sjobodv1alpha1.LakehouseLock](t, pii, controller.ConditionWaiting, metav1.ConditionTrue, controller.ReasonProjectMissing)

	apply(t, namespace, "lock-worst", sjobodv1alpha1.LakehouseProjectSpec{
		ID: project, Admins: []string{alice, bob}, ExpectsLocks: []string{"pii", "secret"},
	})
	conditionOf[sjobodv1alpha1.LakehouseLock](t, pii, controller.ConditionWaiting, metav1.ConditionTrue, controller.ReasonWarehouseMissing)
	warehouseReady(t, applyWarehouse(t, namespace, "lock-worst-wh", ofProject("lock-worst", warehouse)))

	if places := lockReady(t, pii).Status.Places; len(places) != 1 || places[0].State != lockedState || places[0].Exists == nil || *places[0].Exists {
		t.Errorf("the resource shows places %+v, want raw locked and not there yet", places)
	}

	changeNamespace(t, warehouse+"$raw", "create")
	changeNamespace(t, warehouse+"$open", "create")

	for path, token := range map[string]string{rawPath: auditorToken, "open": memberToken} {
		if status := declaresATable(t, token, warehouse+"$"+path+"$early"); status != http.StatusForbidden {
			t.Errorf("a table in %s answered %d while one of the project's locks is missing, want 403", path, status)
		}
	}

	secret := lockOn(project, "secret", warehouse)
	secret.Places[0].Path = []string{"sealed"}
	secret.Cleared = append(secret.Cleared, sjobodv1alpha1.Clearance{Principal: "nowhere~carol"})
	sealed := applyLock(t, locksHome, "worst-secret", secret)

	_, ready := conditionOf[sjobodv1alpha1.LakehouseLock](t, sealed, controller.ConditionReady, metav1.ConditionFalse, controller.ReasonRefused)
	if !strings.Contains(ready.Message, "naming nowhere~carol (cleared): ") {
		t.Errorf("the resource says %q, want the clearance that was refused", ready.Message)
	}

	if places := lockOf(t, project, "secret").Places; len(places) != 1 || places[0].State != lockedState {
		t.Errorf("the lock lies on %+v after the catalog refused a clearance, want sealed locked", places)
	}

	changed(t, sealed, func(lock *sjobodv1alpha1.LakehouseLock) { lock.Spec.Cleared = lock.Spec.Cleared[:1] })
	lockReady(t, sealed)

	for path, want := range map[string]int{rawPath: http.StatusForbidden, "open": http.StatusOK} {
		if status := declaresATable(t, memberToken, warehouse+"$"+path+"$t"); status != want {
			t.Errorf("an administrator whom no lock lets in was answered %d for a table in %s, want %d", status, path, want)
		}
	}

	if status := declaresATable(t, auditorToken, warehouse+"$raw$mine"); status != http.StatusOK {
		t.Errorf("whoever the lock lets in was answered %d for a table in raw, want 200", status)
	}

	changesKeepWhatAManagerGave(t, pii, project)
}

// changesKeepWhatAManagerGave takes one person out of the resource and lets another in with an end that passes, beside
// one a lock manager let in at the door.
func changesKeepWhatAManagerGave(t *testing.T, key client.ObjectKey, project string) {
	t.Helper()

	given := map[string]string{"role": "cleared", "principal": carol}
	if status := call(t, auditorToken, http.MethodPut, "/management/v1/projects/"+project+"/locks/pii/holders", given); status != http.StatusOK {
		t.Fatalf("a lock manager's clearance answered %d", status)
	}

	gone := metav1.NewTime(time.Now().Add(-time.Hour).Truncate(time.Second))

	changed(t, key, func(lock *sjobodv1alpha1.LakehouseLock) {
		lock.Spec.Cleared = []sjobodv1alpha1.Clearance{{Principal: bob, Until: &gone}}
	})
	lockReady(t, key)

	if cleared := clearedAt(t, project, "pii"); len(cleared) != 1 || cleared[carol] != "" {
		t.Errorf("the lock lets in %v, want %s alone, by hand", cleared, carol)
	}
}

func TestDeletingALockResourceUnlocksNothingAndHandsItToItsManagers(t *testing.T) {
	t.Parallel()

	const project, warehouse = "lane-lock-left", "lane-lock-left-wh"

	apply(t, namespace, "lock-left", sjobodv1alpha1.LakehouseProjectSpec{ID: project, Admins: []string{alice, bob}})
	warehouseReady(t, applyWarehouse(t, namespace, "lock-left-wh", ofProject("lock-left", warehouse)))

	key := applyLock(t, locksHome, "left", lockOn(project, "pii", warehouse))
	lockReady(t, key)
	changeNamespace(t, warehouse+"$raw", "create")

	remove[sjobodv1alpha1.LakehouseLock](t, key)
	gone[sjobodv1alpha1.LakehouseLock](t, key)

	held := lockOf(t, project, "pii")
	if len(held.Places) != 1 || held.Places[0].State != lockedState || held.Places[0].ManagedBy != "" || held.Definition.ManagedBy != "" {
		t.Errorf("the catalog holds %+v, want the lock on raw, no longer git's", held)
	}

	if cleared := clearedAt(t, project, "pii"); len(cleared) != 1 || cleared[alice] != "" {
		t.Errorf("the lock lets in %v, want %s alone, no longer git's", cleared, alice)
	}

	var managers struct {
		Managers []holder `json:"managers"`
	}
	if status := catalogGet(t, "/management/v1/projects/"+project+"/lock-managers", &managers); status != http.StatusOK ||
		len(managers.Managers) != 1 || managers.Managers[0] != (holder{Principal: alice}) {
		t.Errorf("the project's lock managers answered %d %+v, want %s, no longer git's", status, managers.Managers, alice)
	}

	if status := declaresATable(t, memberToken, warehouse+"$raw$t"); status != http.StatusForbidden {
		t.Errorf("an administrator whom the lock does not let in was answered %d, want 403", status)
	}
}

func TestALockIsTakenOnlyFromANamespaceListedForLocksAndOnlyWhole(t *testing.T) {
	t.Parallel()

	const project = "lane-lock-scope"

	declareProject(t, namespace, "lock-scope", project)

	// The operator's own namespace and a watched one may declare the project, and no lock of it.
	for _, ns := range []string{namespace, neighbour} {
		key := applyLock(t, ns, "scope", lockOn(project, "pii", "lane-lock-scope-wh"))
		conditionOf[sjobodv1alpha1.LakehouseLock](t, key, controller.ConditionConflict, metav1.ConditionTrue, controller.ReasonNotAllowed)
	}

	twice := lockOn(project, "pii", "lane-lock-scope-wh")
	twice.Places = append(twice.Places, twice.Places[0])
	key := applyLock(t, locksHome, "scope", twice)
	conditionOf[sjobodv1alpha1.LakehouseLock](t, key, controller.ConditionReady, metav1.ConditionFalse, controller.ReasonRefused)

	if status := catalogGet(t, "/management/v1/projects/"+project+"/locks/pii", nil); status == http.StatusOK {
		t.Error("the catalog holds a lock that no resource may make")
	}
}

// TestAProjectsResourceTakesNoNameOffTheLocksItWaitsFor declares a project from a namespace that may declare no lock of it.
func TestAProjectsResourceTakesNoNameOffTheLocksItWaitsFor(t *testing.T) {
	t.Parallel()

	const project = "lane-lock-expects"

	expected := func() []string {
		var held struct {
			ExpectedLocks struct {
				Names []string `json:"names"`
			} `json:"expected_locks"`
		}
		if status := catalogGet(t, "/management/v1/projects/"+project, &held); status != http.StatusOK {
			t.Fatalf("reading project %s answered %d", project, status)
		}

		slices.Sort(held.ExpectedLocks.Names)

		return held.ExpectedLocks.Names
	}

	made := map[string]any{"id": project, "expects_locks": []string{"kept"}}
	if status := call(t, auditorToken, http.MethodPost, "/management/v1/projects", made); status != http.StatusOK {
		t.Fatalf("making the project at its door answered %d", status)
	}

	key := apply(t, namespace, "lock-expects", sjobodv1alpha1.LakehouseProjectSpec{
		ID: project, Admins: []string{alice, bob}, Adopt: true, ExpectsLocks: []string{"added"},
	})

	_, ready := conditionOf[sjobodv1alpha1.LakehouseProject](t, key, controller.ConditionReady, metav1.ConditionFalse, controller.ReasonRefused)
	if !strings.Contains(ready.Message, "still expects the locks kept,") || !strings.Contains(ready.Message, "lockNamespaces") {
		t.Errorf("the resource says %q, want the name that stays and the list that decides it", ready.Message)
	}

	if names := expected(); !slices.Equal(names, []string{"added", "kept"}) {
		t.Errorf("the project expects %v, want both", names)
	}

	if held := projectOf(t, project); held == nil || !slices.Contains(held.Admins, bob) {
		t.Errorf("the catalog holds %+v, want %s among its administrators", held, bob)
	}

	edit(t, key, func(spec *sjobodv1alpha1.LakehouseProjectSpec) { spec.ExpectsLocks = []string{"kept", "added"} })
	conditionOf[sjobodv1alpha1.LakehouseProject](t, key, controller.ConditionReady, metav1.ConditionTrue, controller.ReasonDeclared)
}

func TestAProjectOpensOnlyOnceItsLockLiesOnEveryPlaceGitNames(t *testing.T) {
	t.Parallel()

	const project, first, second = "lane-lock-places", "lane-lock-places-first", "lane-lock-places-second"

	apply(t, namespace, "lock-places", sjobodv1alpha1.LakehouseProjectSpec{
		ID: project, Admins: []string{alice, bob}, ExpectsLocks: []string{"pii"},
	})
	warehouseReady(t, applyWarehouse(t, namespace, "lock-places-first", ofProject("lock-places", first)))
	changeNamespace(t, first+"$open", "create")

	spec := lockOn(project, "pii", first)
	spec.Places = append(spec.Places, sjobodv1alpha1.LockedPlace{Warehouse: second, Path: []string{rawPath}})
	key := applyLock(t, locksHome, "places", spec)
	conditionOf[sjobodv1alpha1.LakehouseLock](t, key, controller.ConditionWaiting, metav1.ConditionTrue, controller.ReasonWarehouseMissing)

	if places := lockOf(t, project, "pii").Places; len(places) != 1 || places[0].ID != first+"$raw" || places[0].State != lockedState {
		t.Errorf("the lock lies on %+v, want the place whose warehouse stands", places)
	}

	if status := declaresATable(t, memberToken, first+"$open$early"); status != http.StatusForbidden {
		t.Errorf("a table answered %d while the lock lies on one of its two places, want 403", status)
	}

	warehouseReady(t, applyWarehouse(t, namespace, "lock-places-second", ofProject("lock-places", second)))
	lockReady(t, key)

	if status := declaresATable(t, memberToken, first+"$open$t"); status != http.StatusOK {
		t.Errorf("a table answered %d once the lock lies on both places, want 200", status)
	}
}

func TestALockSaysTheSameOfAnotherProjectsWarehouseAsOfNone(t *testing.T) {
	t.Parallel()

	const project, others = "lane-lock-foreign", "lane-lock-foreign-other"

	declareProject(t, namespace, "lock-foreign", project)
	declareProject(t, namespace, "lock-foreign-other", others)
	warehouseReady(t, applyWarehouse(t, namespace, "lock-foreign-wh", ofProject("lock-foreign", project)))
	warehouseReady(t, applyWarehouse(t, namespace, "lock-foreign-other-wh", ofProject("lock-foreign-other", others)))

	said := map[string]string{}

	for name, warehouse := range map[string]string{"another": others, "none": "lane-lock-foreign-none"} {
		spec := lockOn(project, name, project)
		spec.Places = append(spec.Places, sjobodv1alpha1.LockedPlace{Warehouse: warehouse, Path: []string{rawPath}})

		_, waiting := conditionOf[sjobodv1alpha1.LakehouseLock](t, applyLock(t, locksHome, "foreign-"+name, spec),
			controller.ConditionWaiting, metav1.ConditionTrue, controller.ReasonWarehouseMissing)
		if !strings.Contains(waiting.Message, warehouse+"$raw") {
			t.Errorf("the lock says %q, want the place %s$raw named", waiting.Message, warehouse)
		}

		said[name] = strings.ReplaceAll(waiting.Message, warehouse, "<warehouse>")
	}

	if said["another"] != said["none"] {
		t.Errorf("the lock says %q of another project's warehouse and %q of one that is not there", said["another"], said["none"])
	}
}

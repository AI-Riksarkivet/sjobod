//go:build lane

package lane

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"slices"
	"strings"
	"testing"
	"time"

	apierrors "k8s.io/apimachinery/pkg/api/errors"
	"k8s.io/apimachinery/pkg/api/meta"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"sigs.k8s.io/controller-runtime/pkg/client"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
	"sjobod.dev/operator/internal/controller"
)

const (
	rungDescriber = "describer"
	rungReader    = "reader"
	rungWriter    = "writer"
)

func applyGrant(t *testing.T, ns, name string, spec sjobodv1alpha1.LakehouseGrantSpec) client.ObjectKey {
	t.Helper()

	resource := &sjobodv1alpha1.LakehouseGrant{Name: name, Namespace: ns, Spec: spec}
	if err := admin.Create(t.Context(), resource); err != nil {
		t.Fatalf("applying %s/%s: %v", ns, name, err)
	}

	return client.ObjectKeyFromObject(resource)
}

// grantReady waits until the grant resource reports Ready for its generation, and is the grant it reports made.
func grantReady(t *testing.T, key client.ObjectKey) sjobodv1alpha1.GrantedObject {
	t.Helper()

	resource, _ := conditionOf[sjobodv1alpha1.LakehouseGrant](t, key, controller.ConditionReady, metav1.ConditionTrue, controller.ReasonDeclared)
	if resource.Status.Granted == nil {
		t.Fatalf("%s is Ready and reports no grant", key)
	}

	return *resource.Status.Granted
}

// declareWarehouse declares a project administered by alice and a warehouse in it, and waits until both are Ready.
func declareWarehouse(t *testing.T, project, id string) {
	t.Helper()
	declareProject(t, namespace, project, id)
	warehouseReady(t, applyWarehouse(t, namespace, project+"-wh", ofProject(project, id+"-wh")))
}

// changeNamespace creates or drops a namespace (warehouse$path) as the estate admin.
func changeNamespace(t *testing.T, id, action string) {
	t.Helper()

	if status := call(t, auditorToken, http.MethodPost, "/v1/namespace/"+id+"/"+action, map[string]string{}); status != http.StatusOK {
		t.Fatalf("%s namespace %s answered %d", action, id, status)
	}
}

func onProject(name string) sjobodv1alpha1.GrantTarget {
	return sjobodv1alpha1.GrantTarget{ProjectRef: &sjobodv1alpha1.ProjectReference{Name: name}}
}

func onWarehouse(name string) sjobodv1alpha1.GrantTarget {
	return sjobodv1alpha1.GrantTarget{WarehouseRef: &sjobodv1alpha1.WarehouseReference{Name: name}}
}

func onNamespace(warehouse string, path ...string) sjobodv1alpha1.GrantTarget {
	return sjobodv1alpha1.GrantTarget{Namespace: &sjobodv1alpha1.NamespaceTarget{WarehouseRef: sjobodv1alpha1.WarehouseReference{Name: warehouse}, Path: path}}
}

// heldUntil waits until the catalog's holding of the tuple is as wanted.
func heldUntil(t *testing.T, want tuple, held bool) {
	t.Helper()

	for deadline := time.Now().Add(settle); time.Now().Before(deadline); time.Sleep(time.Second) {
		if slices.Contains(tuplesOn(t, want.Object), want) == held {
			return
		}
	}

	t.Fatalf("the catalog's holding of %+v never became %t", want, held)
}

func TestAGrantOnAProjectAWarehouseAndANamespaceGivesAPersonAMachineOrARoleItsRung(t *testing.T) {
	t.Parallel()
	declareWarehouse(t, "grant-home", "lane-grant")
	changeNamespace(t, "lane-grant-wh$raw", "create")
	roleID := roleReady(t, applyRole(t, namespace, "grant-readers", inProject("grant-home", "readers", carol)))

	// user is the subject the grant names, holder an account that holds the rung through it, and action the audit
	// action of the door the grant goes through.
	cases := []struct {
		name   string
		spec   sjobodv1alpha1.LakehouseGrantSpec
		user   string
		holder string
		kind   string
		action string
	}{
		{
			"member-bob",
			sjobodv1alpha1.LakehouseGrantSpec{Target: onProject("grant-home"), Relation: "member", Principal: bob},
			catalog.UserOf(bob), catalog.UserOf(bob), "project:lane-grant", auditMemberGrant,
		},
		{
			"describer-pipeline",
			sjobodv1alpha1.LakehouseGrantSpec{Target: onProject("grant-home"), Relation: rungDescriber, Principal: pipeline},
			catalog.UserOf(pipeline), catalog.UserOf(pipeline), "project:lane-grant", auditAccessGrant,
		},
		{
			"reader-pipeline",
			sjobodv1alpha1.LakehouseGrantSpec{Target: onWarehouse("grant-home-wh"), Relation: rungReader, Principal: pipeline},
			catalog.UserOf(pipeline), catalog.UserOf(pipeline), "warehouse:", auditAccessGrant,
		},
		{
			"writer-readers",
			sjobodv1alpha1.LakehouseGrantSpec{Target: onNamespace("grant-home-wh", "raw"), Relation: rungWriter, RoleRef: &sjobodv1alpha1.RoleReference{Name: "grant-readers"}},
			"role:" + roleID + "#assignee", catalog.UserOf(carol), "namespace:", auditAccessGrant,
		},
	}

	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			granted := grantReady(t, applyGrant(t, namespace, c.name, c.spec))
			want := tuple{User: c.user, Relation: c.spec.Relation, Object: granted.Object}

			if !strings.HasPrefix(granted.Object, c.kind) || !slices.Contains(tuplesOn(t, granted.Object), want) {
				t.Errorf("the catalog holds %v on %s, want %+v on a %s", tuplesOn(t, granted.Object), granted.Object, want, c.kind)
			}

			if !allowed(t, c.holder, c.spec.Relation, granted.Object) {
				t.Errorf("the catalog's access check finds %s without %s on %s", c.holder, c.spec.Relation, granted.Object)
			}

			rechecksAskNothing(t, map[string]string{
				"audit.action": c.action, "audit.subject": principal, "audit.resource": granted.Object, "audit.relation": c.spec.Relation,
			})
		})
	}
}

// The audit actions of a grant: at an access door, and at a project's members door.
const (
	auditAccessGrant = "access_grant"
	auditMemberGrant = "project_member_grant"
)

// rechecksAskNothing fails where rechecks of a Ready grant ask for it again, which would add audit records matching
// made. It counts once the first record has reached the collector, and again after several rechecks.
func rechecksAskNothing(t *testing.T, made map[string]string) {
	t.Helper()

	quiet := 5 * recheck

	for deadline := time.Now().Add(settle); audits(t, made) == 0; time.Sleep(time.Second) {
		if time.Now().After(deadline) {
			t.Fatalf("no audit record %v reached the collector", made)
		}
	}

	time.Sleep(quiet)

	before := audits(t, made)

	time.Sleep(quiet)

	if after := audits(t, made); after != before {
		t.Errorf("%d rechecks of a held grant made %d more audited grants %v, want none", quiet/recheck, after-before, made)
	}
}

// allowed is the catalog's own check of whether user holds relation on object.
func allowed(t *testing.T, user, relation, object string) bool {
	t.Helper()

	var payload bytes.Buffer
	if err := json.NewEncoder(&payload).Encode(tuple{User: user, Relation: relation, Object: object}); err != nil {
		t.Fatal(err)
	}

	req, err := http.NewRequestWithContext(t.Context(), http.MethodPost, catalogURL+"/management/v1/access/check", &payload)
	if err != nil {
		t.Fatal(err)
	}

	req.Header.Set("Authorization", "Bearer "+auditorToken)
	req.Header.Set("Content-Type", "application/json")

	answer, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("checking %s %s on %s: %v", user, relation, object, err)
	}
	defer closeBody(answer.Body)

	if answer.StatusCode != http.StatusOK {
		t.Fatalf("checking %s %s on %s answered %d", user, relation, object, answer.StatusCode)
	}

	var verdict struct {
		Allowed bool `json:"allowed"`
	}
	if err := json.NewDecoder(answer.Body).Decode(&verdict); err != nil {
		t.Fatalf("decoding the check of %s %s on %s: %v", user, relation, object, err)
	}

	return verdict.Allowed
}

func TestAGrantOnANamespaceWaitsForItAndIsMadeAgainWhenItIsCreatedAgain(t *testing.T) {
	t.Parallel()
	declareWarehouse(t, "grant-later-home", "lane-grant-later")
	key := applyGrant(t, namespace, "later-reader", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onNamespace("grant-later-home-wh", "later"), Relation: rungReader, Principal: bob,
	})

	conditionOf[sjobodv1alpha1.LakehouseGrant](t, key, controller.ConditionWaiting, metav1.ConditionTrue, controller.ReasonNamespaceMissing)

	changeNamespace(t, "lane-grant-later-wh$later", "create")
	first := tuple{User: catalog.UserOf(bob), Relation: rungReader, Object: grantReady(t, key).Object}
	heldUntil(t, first, true)

	changeNamespace(t, "lane-grant-later-wh$later", "drop")
	heldUntil(t, first, false)
	changeNamespace(t, "lane-grant-later-wh$later", "create")

	for deadline := time.Now().Add(settle); time.Now().Before(deadline); time.Sleep(time.Second) {
		var resource sjobodv1alpha1.LakehouseGrant
		if err := admin.Get(t.Context(), key, &resource); err != nil {
			t.Fatal(err)
		}

		if again := resource.Status.Granted; again != nil {
			want := tuple{User: first.User, Relation: first.Relation, Object: again.Object}
			if slices.Contains(tuplesOn(t, want.Object), want) {
				return
			}
		}
	}

	t.Fatalf("the namespace created again never received the grant")
}

func TestARungTheModelDoesNotAdmitForThePrincipalIsRefusedShownAndItsResourceStillGoes(t *testing.T) {
	t.Parallel()
	declareProject(t, namespace, "grant-refused-home", "lane-grant-refused")
	roleID := roleReady(t, applyRole(t, namespace, "grant-deciders", inProject("grant-refused-home", "deciders", bob)))

	// A decision rung names one account, never a role's members.
	key := applyGrant(t, namespace, "decider-role", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onProject("grant-refused-home"), Relation: "decider", RoleRef: &sjobodv1alpha1.RoleReference{Name: "grant-deciders"},
	})

	_, ready := conditionOf[sjobodv1alpha1.LakehouseGrant](t, key, controller.ConditionReady, metav1.ConditionFalse, controller.ReasonRefused)
	if !strings.Contains(ready.Message, "cannot name") {
		t.Errorf("Ready says %q, want the catalog's refusal of the rung for a role", ready.Message)
	}

	refused := tuple{User: "role:" + roleID + "#assignee", Relation: "decider", Object: "project:lane-grant-refused"}
	if slices.Contains(tuplesOn(t, refused.Object), refused) {
		t.Errorf("the refused grant %+v is held", refused)
	}

	// The revoke is refused as the grant was, and a resource git removes still goes.
	remove[sjobodv1alpha1.LakehouseGrant](t, key)
	gone[sjobodv1alpha1.LakehouseGrant](t, key)
}

// TestAResourceTheCatalogNeverTakesStillGoes declares a relation no endpoint grants and a name no role can have.
func TestAResourceTheCatalogNeverTakesStillGoes(t *testing.T) {
	t.Parallel()

	const home = "never-home"

	declareProject(t, namespace, home, "lane-never")

	grant := applyGrant(t, namespace, "never-grant", sjobodv1alpha1.LakehouseGrantSpec{Target: onProject(home), Relation: "lock_manager", Principal: bob})
	role := applyRole(t, namespace, "never-role", inProject(home, "not$a-name"))

	conditionOf[sjobodv1alpha1.LakehouseGrant](t, grant, controller.ConditionReady, metav1.ConditionFalse, controller.ReasonRefused)
	conditionOf[sjobodv1alpha1.LakehouseRole](t, role, controller.ConditionReady, metav1.ConditionFalse, controller.ReasonRefused)

	project := client.ObjectKey{Namespace: namespace, Name: home}

	remove[sjobodv1alpha1.LakehouseGrant](t, grant)
	remove[sjobodv1alpha1.LakehouseRole](t, role)
	gone[sjobodv1alpha1.LakehouseGrant](t, grant)
	gone[sjobodv1alpha1.LakehouseRole](t, role)
	remove[sjobodv1alpha1.LakehouseProject](t, project)
	gone[sjobodv1alpha1.LakehouseProject](t, project)
}

func TestAGrantRevokedBehindTheDeclarationIsReportedAndMadeAgain(t *testing.T) {
	t.Parallel()
	declareWarehouse(t, "grant-drift-home", "lane-grant-drift")
	key := applyGrant(t, namespace, "drift-reader", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onWarehouse("grant-drift-home-wh"), Relation: rungReader, Principal: bob,
	})
	want := tuple{User: catalog.UserOf(bob), Relation: rungReader, Object: grantReady(t, key).Object}

	if status := call(t, auditorToken, http.MethodDelete, "/management/v1/access/tuples", want); status != http.StatusOK {
		t.Fatalf("deleting %+v at the raw tuple door answered %d", want, status)
	}

	conditionOf[sjobodv1alpha1.LakehouseGrant](t, key, controller.ConditionDrifted, metav1.ConditionFalse, controller.ReasonCorrected)

	if note := driftRecorded(t, key); !strings.Contains(note, "revoked") {
		t.Errorf("the Drifted event says %q, want it saying the grant had been revoked", note)
	}

	heldUntil(t, want, true)
}

func TestDeletingAGrantResourceRevokesItsGrantAndLeavesTheSameGrantMadeAtADoor(t *testing.T) {
	t.Parallel()
	declareWarehouse(t, "grant-ending-home", "lane-grant-ending")

	door := tuple{User: bob, Relation: rungWriter}
	if status := call(t, auditorToken, http.MethodPost, "/management/v1/warehouse/lane-grant-ending-wh/access/grant", door); status != http.StatusOK {
		t.Fatalf("granting %v at the warehouse's access door answered %d", door, status)
	}

	kept := applyGrant(t, namespace, "ending-writer", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onWarehouse("grant-ending-home-wh"), Relation: rungWriter, Principal: bob,
	})
	revoked := applyGrant(t, namespace, "ending-reader", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onWarehouse("grant-ending-home-wh"), Relation: rungReader, Principal: pipeline,
	})
	object := grantReady(t, kept).Object
	grantReady(t, revoked)

	for _, key := range []client.ObjectKey{kept, revoked} {
		remove[sjobodv1alpha1.LakehouseGrant](t, key)
		gone[sjobodv1alpha1.LakehouseGrant](t, key)
	}

	heldUntil(t, tuple{User: catalog.UserOf(pipeline), Relation: rungReader, Object: object}, false)

	if madeAtTheDoor := (tuple{User: catalog.UserOf(bob), Relation: rungWriter, Object: object}); !slices.Contains(tuplesOn(t, object), madeAtTheDoor) {
		t.Errorf("the grant %+v made at the door is gone with the resource", madeAtTheDoor)
	}
}

func TestAGrantIsRevokedThoughEveryResourceItNamesIsDeletedBeforeIt(t *testing.T) {
	t.Parallel()
	declareWarehouse(t, "grant-first-home", "lane-grant-first")
	roleID := roleReady(t, applyRole(t, namespace, "grant-first-role", inProject("grant-first-home", "first", carol)))

	project := client.ObjectKey{Namespace: namespace, Name: "grant-first-home"}
	warehouse := client.ObjectKey{Namespace: namespace, Name: "grant-first-home-wh"}
	role := client.ObjectKey{Namespace: namespace, Name: "grant-first-role"}

	onTheProject := applyGrant(t, namespace, "first-describer", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onProject(project.Name), Relation: rungDescriber, Principal: pipeline,
	})
	onTheWarehouse := applyGrant(t, namespace, "first-reader", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onWarehouse(warehouse.Name), Relation: rungReader, Principal: pipeline,
	})
	toTheRole := applyGrant(t, namespace, "first-writer", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onWarehouse(warehouse.Name), Relation: rungWriter, RoleRef: &sjobodv1alpha1.RoleReference{Name: role.Name},
	})
	described := tuple{User: catalog.UserOf(pipeline), Relation: rungDescriber, Object: grantReady(t, onTheProject).Object}
	read := tuple{User: catalog.UserOf(pipeline), Relation: rungReader, Object: grantReady(t, onTheWarehouse).Object}
	written := tuple{User: "role:" + roleID + "#assignee", Relation: rungWriter, Object: grantReady(t, toTheRole).Object}

	// Others that declare the warehouse's id and do not hold it. Taking one of them for the holder revokes nothing.
	for n := range 4 {
		applyWarehouse(t, namespace, fmt.Sprintf("grant-first-other-%d", n), ofProject("grant-first-missing", "lane-grant-first-wh"))
	}

	remove[sjobodv1alpha1.LakehouseProject](t, project)
	remove[sjobodv1alpha1.LakehouseWarehouse](t, warehouse)
	remove[sjobodv1alpha1.LakehouseRole](t, role)

	waitsFor[sjobodv1alpha1.LakehouseRole](t, role, "grant first-writer")
	waitsFor[sjobodv1alpha1.LakehouseWarehouse](t, warehouse, "grant first-reader, grant first-writer")
	staysAsWritten[sjobodv1alpha1.LakehouseWarehouse](t, warehouse)
	remove[sjobodv1alpha1.LakehouseGrant](t, onTheWarehouse)
	unreported(t, toTheRole)
	remove[sjobodv1alpha1.LakehouseGrant](t, toTheRole)
	gone[sjobodv1alpha1.LakehouseWarehouse](t, warehouse)
	gone[sjobodv1alpha1.LakehouseRole](t, role)

	waitsFor[sjobodv1alpha1.LakehouseProject](t, project, "grant first-describer")
	unreported(t, onTheProject)
	remove[sjobodv1alpha1.LakehouseGrant](t, onTheProject)
	gone[sjobodv1alpha1.LakehouseProject](t, project)

	for _, grant := range []tuple{described, read, written} {
		if slices.Contains(tuplesOn(t, grant.Object), grant) {
			t.Errorf("the catalog still holds %+v after the resource that declared it was deleted", grant)
		}
	}
}

func TestAGrantOnANamespaceOfADeactivatedWarehouseEndsWithBothResources(t *testing.T) {
	t.Parallel()
	declareWarehouse(t, "grant-inactive-home", "lane-grant-inactive")
	changeNamespace(t, "lane-grant-inactive-wh$raw", "create")

	warehouse := client.ObjectKey{Namespace: namespace, Name: "grant-inactive-home-wh"}
	key := applyGrant(t, namespace, "inactive-reader", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onNamespace(warehouse.Name, "raw"), Relation: rungReader, Principal: pipeline,
	})
	read := tuple{User: catalog.UserOf(pipeline), Relation: rungReader, Object: grantReady(t, key).Object}

	editWarehouse(t, warehouse, func(s *sjobodv1alpha1.LakehouseWarehouseSpec) { s.Active = false })
	warehouseReady(t, warehouse)

	remove[sjobodv1alpha1.LakehouseWarehouse](t, warehouse)
	remove[sjobodv1alpha1.LakehouseGrant](t, key)
	gone[sjobodv1alpha1.LakehouseGrant](t, key)
	gone[sjobodv1alpha1.LakehouseWarehouse](t, warehouse)

	if slices.Contains(tuplesOn(t, read.Object), read) {
		t.Errorf("the catalog still holds %+v after the resource that declared it was deleted", read)
	}
}

// unreported leaves the grant resource as an operator that stopped before its status write would: the catalog holds the
// grant and the status names none. Call it once a resource the grant names is being deleted, or a reconcile reports the
// grant again.
func unreported(t *testing.T, key client.ObjectKey) {
	t.Helper()

	var grant sjobodv1alpha1.LakehouseGrant
	if err := admin.Get(t.Context(), key, &grant); err != nil {
		t.Fatal(err)
	}

	before := grant.DeepCopy()
	grant.Status.Granted = nil

	if err := admin.Status().Patch(t.Context(), &grant, client.MergeFrom(before)); err != nil {
		t.Fatalf("clearing the grant %s reports: %v", key, err)
	}
}

// waitsFor fails where the deleted resource goes before those that name it, and otherwise waits until it reports that
// it waits for exactly dependents.
func waitsFor[T any, P declaring[T]](t *testing.T, key client.ObjectKey, dependents string) {
	t.Helper()

	last := P(new(T))
	for deadline := time.Now().Add(settle); time.Now().Before(deadline); time.Sleep(time.Second) {
		if err := admin.Get(t.Context(), key, last); apierrors.IsNotFound(err) {
			t.Errorf("%s went before %s, which names it", key, dependents)

			return
		} else if err != nil {
			t.Fatalf("reading %s: %v", key, err)
		}

		ready := meta.FindStatusCondition(last.Declared().Conditions, controller.ConditionReady)
		if ready != nil && ready.Reason == controller.ReasonDependentsRemain && strings.HasSuffix(ready.Message, ": "+dependents) {
			return
		}
	}

	t.Fatalf("%s never reported that it waits for %s; status: %+v", key, dependents, *last.Declared())
}

// staysAsWritten fails where the operator writes the resource again within several rechecks.
func staysAsWritten[T any, P declaring[T]](t *testing.T, key client.ObjectKey) {
	t.Helper()

	before, after := P(new(T)), P(new(T))
	if err := admin.Get(t.Context(), key, before); err != nil {
		t.Fatalf("reading %s: %v", key, err)
	}

	time.Sleep(6 * recheck)

	if err := admin.Get(t.Context(), key, after); err != nil {
		t.Fatalf("reading %s: %v", key, err)
	}

	if before.GetResourceVersion() != after.GetResourceVersion() {
		t.Errorf("%s was written again though nothing changed: %+v, then %+v", key, *before.Declared(), *after.Declared())
	}
}

func TestAGrantsTargetRungAndPrincipalAreFixedAfterCreation(t *testing.T) {
	t.Parallel()
	key := applyGrant(t, elsewhere, "fixed-grant", sjobodv1alpha1.LakehouseGrantSpec{Target: onProject("anything"), Relation: rungDescriber, Principal: bob})

	edits := []struct {
		name   string
		change func(*sjobodv1alpha1.LakehouseGrantSpec)
	}{
		{"target", func(s *sjobodv1alpha1.LakehouseGrantSpec) { s.Target = onWarehouse("anything") }},
		{"relation", func(s *sjobodv1alpha1.LakehouseGrantSpec) { s.Relation = "modifier" }},
		{"principal", func(s *sjobodv1alpha1.LakehouseGrantSpec) { s.Principal = pipeline }},
	}

	for _, edit := range edits {
		t.Run(edit.name, func(t *testing.T) {
			t.Parallel()

			var resource sjobodv1alpha1.LakehouseGrant
			if err := admin.Get(t.Context(), key, &resource); err != nil {
				t.Fatal(err)
			}

			edit.change(&resource.Spec)

			if err := admin.Update(t.Context(), &resource); !apierrors.IsInvalid(err) || !strings.Contains(err.Error(), "fixed after creation") {
				t.Errorf("the edit answered %v, want the schema's refusal", err)
			}
		})
	}
}

type controlEvent struct {
	Action     string         `json:"action"`
	ObjectType string         `json:"object_type"`
	ObjectID   string         `json:"object_id"`
	Extra      map[string]any `json:"extra"`
}

// eventsAfter are the control events after cursor, and the cursor after them.
func eventsAfter(t *testing.T, cursor int) ([]controlEvent, int) {
	t.Helper()

	var page struct {
		Events []controlEvent `json:"events"`
		Cursor int            `json:"cursor"`
	}
	if status := catalogGet(t, fmt.Sprintf("/management/v1/events?since=%d", cursor), &page); status != http.StatusOK {
		t.Fatalf("reading the control events after %d answered %d", cursor, status)
	}

	return page.Events, page.Cursor
}

// announced waits until a control event of action announces the grant of relation to user on object after cursor.
func announced(t *testing.T, cursor int, action, user, relation, object string) {
	t.Helper()

	var seen []controlEvent

	for deadline := time.Now().Add(settle); time.Now().Before(deadline); time.Sleep(time.Second) {
		events, _ := eventsAfter(t, cursor)
		seen = events

		if slices.ContainsFunc(events, func(e controlEvent) bool {
			return e.Action == action && e.ObjectType == "grant" && e.ObjectID == object && e.Extra["subject"] == user && e.Extra[relationKey] == relation
		}) {
			return
		}
	}

	t.Fatalf("no %s of %s to %s on %s was announced; the events after %d: %+v", action, relation, user, object, cursor, seen)
}

func TestEachGrantAndRevokeIsAnnouncedAsADoorsGrantIs(t *testing.T) {
	t.Parallel()
	declareWarehouse(t, "grant-told-home", "lane-grant-told")

	_, cursor := eventsAfter(t, 0)
	key := applyGrant(t, namespace, "told-reader", sjobodv1alpha1.LakehouseGrantSpec{
		Target: onWarehouse("grant-told-home-wh"), Relation: rungReader, Principal: bob,
	})
	object := grantReady(t, key).Object
	announced(t, cursor, "grant_added", catalog.UserOf(bob), rungReader, object)

	_, cursor = eventsAfter(t, cursor)
	remove[sjobodv1alpha1.LakehouseGrant](t, key)
	gone[sjobodv1alpha1.LakehouseGrant](t, key)
	announced(t, cursor, "grant_revoked", catalog.UserOf(bob), rungReader, object)
}

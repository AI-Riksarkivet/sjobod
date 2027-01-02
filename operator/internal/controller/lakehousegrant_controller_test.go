package controller

import (
	"context"
	"net/http"
	"testing"
	"time"

	apierrors "k8s.io/apimachinery/pkg/api/errors"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/client-go/tools/events"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
	"sjobod.dev/operator/internal/catalog/doors"
)

// refusingGrants refuses every revoke, and answers the grants git declared with listed or unlisted.
type refusingGrants struct {
	calledCatalog
	refusal  error
	listed   []doors.DeclaredGrant
	unlisted error
}

func (c *refusingGrants) RevokeAccess(context.Context, catalog.Access) (catalog.Outcome, error) {
	return catalog.Outcome{}, c.refusal
}

func (c *refusingGrants) DeclaredGrants(context.Context, string, string) ([]doors.DeclaredGrant, error) {
	return c.listed, c.unlisted
}

// TestARefusedRevokeKeepsTheResourceOnlyForAGrantTheCatalogRecords sets the status as whoever writes in the namespace could.
func TestARefusedRevokeKeepsTheResourceOnlyForAGrantTheCatalogRecords(t *testing.T) {
	t.Parallel()

	forbidden := &catalog.ProblemError{Status: http.StatusForbidden, Code: 15, Type: "/errors/permissiondeniederror"}
	invalid := &catalog.ProblemError{Status: http.StatusBadRequest, Code: 13, Type: "/errors/invalidinputerror"}
	recorded := []doors.DeclaredGrant{{Grantee: "dex~olga", Relation: "describer", Held: true}}

	tests := []struct {
		name     string
		refusal  error
		listed   []doors.DeclaredGrant
		unlisted error
		reported bool
		kept     bool
	}{
		{name: "a relation no endpoint grants", refusal: forbidden},
		{name: "the same, with a grant reported by hand", refusal: forbidden, reported: true},
		{name: "a recorded grant whose report was emptied", refusal: forbidden, listed: recorded, kept: true},
		{name: "the same, refused as invalid", refusal: invalid, listed: recorded, kept: true},
		{name: "another's recorded grant", refusal: forbidden, listed: []doors.DeclaredGrant{{Grantee: "dex~pia", Relation: "describer"}}},
		{name: "an operator without its role", refusal: forbidden, unlisted: forbidden, kept: true},
		{name: "an object no id of which can stand", refusal: invalid, unlisted: invalid},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()

			declared := declaredIn(listedForLocks, catalog.KindProject)

			project, ok := declared[catalog.KindProject].(*sjobodv1alpha1.LakehouseProject)
			if !ok {
				t.Fatal("no project")
			}

			noConflict(&project.Status, 0)
			project.Status.Conditions = append(project.Status.Conditions, readyCondition("", 0, nil))

			grant, ok := declared[grantKind].(*sjobodv1alpha1.LakehouseGrant)
			if !ok {
				t.Fatal("no grant")
			}

			grant.DeletionTimestamp = new(metav1.Now())
			if !tt.reported {
				grant.Status.Granted = nil
			}

			read := resources(t, project, grant)
			reconciler := &LakehouseGrantReconciler{
				Client: read, Catalog: &refusingGrants{refusal: tt.refusal, listed: tt.listed, unlisted: tt.unlisted},
				Events: events.NewFakeRecorder(1), Recheck: time.Minute, Scope: Scope{listedForLocks: {Projects: []string{acme}}},
			}

			if _, err := reconciler.Reconcile(t.Context(), ctrl.Request{NamespacedName: client.ObjectKeyFromObject(grant)}); err != nil {
				t.Fatal(err)
			}

			err := read.Get(t.Context(), client.ObjectKeyFromObject(grant), grant)
			if kept := err == nil; kept != tt.kept || err != nil && !apierrors.IsNotFound(err) {
				t.Errorf("the deleted resource is kept: %t (%v), want %t", kept, err, tt.kept)
			}
		})
	}
}

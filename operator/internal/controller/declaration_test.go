package controller

import (
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"k8s.io/apimachinery/pkg/api/meta"
	"k8s.io/client-go/tools/events"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/reconcile"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
	"sjobod.dev/operator/internal/catalog/doors"
)

// busyProjects and busyLocks send the one request a catalog refuses while it ends a table through the operator's own client.
type busyProjects struct {
	calledCatalog
	asked *catalog.Client
}

func (b *busyProjects) ReadProject(context.Context, string) (*doors.ProjectResponse, error) {
	return &doors.ProjectResponse{ExpectedLocks: &doors.ExpectedLocks{}}, nil
}

func (b *busyProjects) ReadPolicy(context.Context, string) (*doors.PolicyRequest, error) {
	return nil, nil //nolint:nilnil // the client's answer for a project without a policy
}

func (b *busyProjects) ExpectLocks(ctx context.Context, project string, names []string) error {
	return b.asked.ExpectLocks(ctx, project, names)
}

type busyLocks struct {
	movingCatalog
	asked *catalog.Client
}

func (b *busyLocks) LockManagers(context.Context, string) ([]catalog.LockHolder, error) {
	return []catalog.LockHolder{gitHolder("dex~mina")}, nil
}

func (b *busyLocks) PlaceLock(ctx context.Context, ref catalog.LockRef, namespace string) (*catalog.Lock, error) {
	if _, err := b.asked.PlaceLock(ctx, ref, namespace); err != nil {
		return nil, err
	}

	return b.movingCatalog.PlaceLock(ctx, ref, namespace)
}

func TestAChangeTheCatalogRefusesWhileItEndsATableIsWaitedForAndSentAgain(t *testing.T) {
	t.Parallel()

	const recheck = time.Hour

	tests := []struct {
		name     string
		resource declaring
		with     func(client.Client, *catalog.Client) reconcile.Reconciler
	}{
		{
			name: "the locks a project expects",
			resource: &sjobodv1alpha1.LakehouseProject{
				Name: acme, Namespace: listedForLocks, Spec: sjobodv1alpha1.LakehouseProjectSpec{ID: acme, ExpectsLocks: []string{pii}},
			},
			with: func(read client.Client, asked *catalog.Client) reconcile.Reconciler {
				return &LakehouseProjectReconciler{
					Client: read, Catalog: &busyProjects{asked: asked}, Events: events.NewFakeRecorder(1), Recheck: recheck,
					Scope: Scope{listedForLocks: {Projects: []string{acme}}},
				}
			},
		},
		{
			name: "a place of a lock",
			resource: &sjobodv1alpha1.LakehouseLock{
				Name: pii, Namespace: listedForLocks, Spec: declaredLock().Spec,
			},
			with: func(read client.Client, asked *catalog.Client) reconcile.Reconciler {
				held := heldLock()
				held.Places = nil

				return &LakehouseLockReconciler{
					Client: read, Catalog: &busyLocks{held: held, placed: string(doors.Locked), asked: asked},
					Events: events.NewFakeRecorder(1), Recheck: recheck, Scope: LockScope{listedForLocks: {acme}},
				}
			},
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()

			asked, ended := endingATable(t)
			read := resources(t, tt.resource)
			reconciler, request := tt.with(read, asked), ctrl.Request{NamespacedName: client.ObjectKeyFromObject(tt.resource)}

			again, err := reconciler.Reconcile(t.Context(), request)
			if err != nil {
				t.Fatal(err)
			}

			if again.RequeueAfter <= 0 || again.RequeueAfter > time.Minute {
				t.Errorf("sends it again after %s, want within the minute the catalog needs", again.RequeueAfter)
			}

			if err := read.Get(t.Context(), request.NamespacedName, tt.resource); err != nil {
				t.Fatal(err)
			}

			ready := meta.FindStatusCondition(tt.resource.Declared().Conditions, ConditionReady)
			if ready == nil || ready.Reason != ReasonWaiting || !strings.Contains(ready.Message, "is being ended") {
				t.Errorf("reports %+v, want it waiting for what the catalog named", ready)
			}

			ended.Store(true)

			if _, err := reconciler.Reconcile(t.Context(), request); err != nil {
				t.Fatal(err)
			}

			if err := read.Get(t.Context(), request.NamespacedName, tt.resource); err != nil {
				t.Fatal(err)
			}

			if now := tt.resource.Declared().Conditions; !meta.IsStatusConditionTrue(now, ConditionReady) || meta.IsStatusConditionTrue(now, ConditionWaiting) {
				t.Errorf("reports %+v once the table ended, want Ready and waiting for nothing", now)
			}
		})
	}
}

// endingATable is a client of a catalog that refuses each request with 409 until the table it ends is gone.
func endingATable(t *testing.T) (*catalog.Client, *atomic.Bool) {
	t.Helper()

	var ended atomic.Bool

	served := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		kind, status, body := "application/json", http.StatusOK, "{}"
		if !ended.Load() {
			kind, status = "application/problem+json", http.StatusConflict
			body = `{"type": "/errors/concurrentmodificationerror", "code": 14, "error": "", "detail": "a table of the project is being ended"}`
		}

		w.Header().Set("Content-Type", kind)
		w.WriteHeader(status)

		if _, err := w.Write([]byte(body)); err != nil {
			t.Error(err)
		}
	}))
	t.Cleanup(served.Close)

	token := filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(token, []byte("token"), 0o600); err != nil {
		t.Fatal(err)
	}

	asked, err := catalog.New(served.URL, token, nil)
	if err != nil {
		t.Fatal(err)
	}

	return asked, &ended
}

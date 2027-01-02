package controller

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
	"sjobod.dev/operator/internal/catalog/doors"
)

const unknownRita = "nowhere~rita"

// movingCatalog holds one lock whose places take the state it is given, and records what is asked of it. It refuses whoever
// refuses names with its error. Any other door panics.
type movingCatalog struct {
	LockCatalog
	held    *catalog.Lock
	placed  string
	refuses map[string]error
	// order is what was defined and placed, in the order it was asked for.
	order     []string
	lifted    []string
	dismissed []string
}

func (m *movingCatalog) AppointLockManager(_ context.Context, _, principal string) error {
	return m.refuses[principal]
}

func (m *movingCatalog) RemoveLockManager(_ context.Context, _, principal string) error {
	m.dismissed = append(m.dismissed, principal)

	return nil
}

func (m *movingCatalog) AddLockHolder(_ context.Context, _ catalog.LockRef, _ catalog.LockRole, principal string, _ *time.Time) error {
	return m.refuses[principal]
}

func (m *movingCatalog) ReadLock(context.Context, catalog.LockRef) (*catalog.Lock, error) {
	return m.held, nil
}

func (m *movingCatalog) DefineLock(_ context.Context, _ catalog.LockRef, _ *string, places []string) error {
	m.order = append(m.order, "define "+strings.Join(places, ","))

	return nil
}

func (m *movingCatalog) PlaceLock(_ context.Context, _ catalog.LockRef, namespace string) (*catalog.Lock, error) {
	m.order = append(m.order, "place "+namespace)

	if m.placed == "" {
		return nil, catalog.ErrNotFound
	}

	m.held.Places = append(m.held.Places, catalog.LockPlace{Namespace: namespace, Git: true, State: m.placed})

	return m.held, nil
}

func (m *movingCatalog) LiftLock(_ context.Context, _ catalog.LockRef, namespace string) error {
	m.lifted = append(m.lifted, namespace)

	return nil
}

func TestAnOldPlaceIsLiftedOnlyOnceEveryNewOneIsLocked(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name, placed string
		want         []string
		reason       string
	}{
		{name: "locked", placed: string(doors.Locked), want: []string{salesRaw}, reason: ReasonDeclared},
		{name: "still locking", placed: string(doors.Locking), reason: ReasonCatalogUnreachable},
		{name: "no such warehouse yet", reason: ReasonWarehouseMissing},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()

			lock, held := declaredLock(), &movingCatalog{held: heldLock(), placed: tt.placed}
			lock.Spec.Places = []sjobodv1alpha1.LockedPlace{{Warehouse: "archive", Path: []string{raw}}, {Warehouse: "lab", Path: []string{raw}}}

			differs := lockDifferences(lock, held.held, []catalog.LockHolder{gitHolder("dex~mina")}, func(string) bool { return false }, lockClock)
			reconciler := &LakehouseLockReconciler{Catalog: held}

			err := reconciler.correct(t.Context(), lockRef(lock.Spec), lock.Spec, differs)
			if got := reasonOf(err); got != tt.reason {
				t.Errorf("reports %s (%v), want %s", got, err, tt.reason)
			}

			if want := []string{"define archive$raw,lab$raw", "place archive$raw", "place lab$raw"}; !slices.Equal(held.order, want) {
				t.Errorf("asked for %v, want every place defined before any is laid: %v", held.order, want)
			}

			if !slices.Equal(held.lifted, tt.want) {
				t.Errorf("lifted from %v, want %v", held.lifted, tt.want)
			}
		})
	}
}

// reasonOf is the reason a lock resource reports for what correct answered.
func reasonOf(err error) string {
	if _, ok := errors.AsType[*warehousesMissingError](err); ok {
		return ReasonWarehouseMissing
	}

	return readyCondition("the lock", 1, err).Reason
}

func TestALockIsPlacedThoughTheCatalogRefusesSomebodyItNames(t *testing.T) {
	t.Parallel()

	unknown := &catalog.ProblemError{Status: http.StatusBadRequest, Type: "/errors/invalidinput", Detail: "no such issuer"}

	tests := []struct {
		name    string
		refuses map[string]error
		placed  bool
		want    string
	}{
		{
			name:    "a clearance and an upkeep account",
			refuses: map[string]error{unknownRita: unknown, "nowhere-client~tender": unknown},
			placed:  true,
			want: "naming nowhere~rita (cleared): /errors/invalidinput: no such issuer; " +
				"naming nowhere-client~tender (upkeep): /errors/invalidinput: no such issuer",
		},
		{
			name:    "a manager",
			refuses: map[string]error{"nowhere~mina": unknown},
			placed:  true,
			want:    "appointing nowhere~mina: /errors/invalidinput: no such issuer",
		},
		{
			name:    "an outage",
			refuses: map[string]error{unknownRita: catalog.ErrUnavailable},
			want:    catalog.ErrUnavailable.Error(),
		},
		{
			name:    "the missing role",
			refuses: map[string]error{unknownRita: fmt.Errorf("%w: %w", catalog.ErrMayNotDeclareLocks, unknown)},
			want:    "operator.declaresLocks: true",
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()

			lock, held := declaredLock(), &movingCatalog{held: heldLock(), placed: string(doors.Locked), refuses: tt.refuses}
			lock.Spec.Managers = []string{"nowhere~mina"}
			lock.Spec.Cleared = []sjobodv1alpha1.Clearance{{Principal: "dex~rita"}, {Principal: unknownRita}}
			lock.Spec.Upkeep = append(lock.Spec.Upkeep, "nowhere-client~tender")
			lock.Spec.Places = []sjobodv1alpha1.LockedPlace{{Warehouse: "archive", Path: []string{raw}}}

			differs := lockDifferences(lock, held.held, []catalog.LockHolder{gitHolder("dex~mina")}, func(string) bool { return false }, lockClock)
			err := (&LakehouseLockReconciler{Catalog: held}).correct(t.Context(), lockRef(lock.Spec), lock.Spec, differs)

			if placed := len(held.held.Places) > 1; placed != tt.placed {
				t.Errorf("placed at the new place: %t, want %t", placed, tt.placed)
			}

			if len(held.lifted) > 0 {
				t.Errorf("lifted from %v after a refusal", held.lifted)
			}

			// The one manager the project has is the one the door asks for before it places a lock.
			if kept := len(held.dismissed) == 0; kept != (tt.refuses["nowhere~mina"] != nil) {
				t.Errorf("dismissed %v", held.dismissed)
			}

			if ready := readyCondition("the lock", 1, err); ready.Status != metav1.ConditionFalse || !strings.Contains(ready.Message, tt.want) {
				t.Errorf("reports %s (%s): %s, want %q", ready.Status, ready.Reason, ready.Message, tt.want)
			}
		})
	}
}

func TestALockRefusedForTheMissingRoleNamesTheChartValueThatGrantsIt(t *testing.T) {
	t.Parallel()

	refusing := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/problem+json")
		w.WriteHeader(http.StatusForbidden)

		if _, err := w.Write([]byte(`{"type": "/errors/permissiondeniederror", "code": 15, "error": "", "detail": "only a lock manager"}`)); err != nil {
			t.Error(err)
		}
	}))
	t.Cleanup(refusing.Close)

	token := filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(token, []byte("token"), 0o600); err != nil {
		t.Fatal(err)
	}

	asked, err := catalog.New(refusing.URL, token, nil)
	if err != nil {
		t.Fatal(err)
	}

	_, err = asked.ReadLock(t.Context(), catalog.LockRef{Project: acme, Name: pii})

	ready := readyCondition("the lock", 1, err)
	if ready.Reason != ReasonOperatorRoleMissing || !strings.Contains(ready.Message, "operator.declaresLocks: true") {
		t.Errorf("reports %s: %s, want the role missing and the value that grants it", ready.Reason, ready.Message)
	}
}

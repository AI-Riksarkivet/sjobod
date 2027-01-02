package controller

import (
	"slices"
	"testing"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog/doors"
)

func TestANameIsTakenOffTheExpectedLocksOnlyFromANamespaceThatMayDeclareThem(t *testing.T) {
	t.Parallel()

	locks := LockScope{listedForLocks: {acme}}

	tests := []struct {
		name, namespace string
		declared        []string
		wantSent        []string
		wantKept        []string
	}{
		{name: "a namespace that may", namespace: listedForLocks, declared: []string{pii}, wantSent: []string{pii}},
		{name: "one that may not", namespace: unlisted, declared: []string{pii}, wantKept: []string{secret}},
		{name: "one that may not, adding too", namespace: unlisted, declared: []string{raw}, wantSent: []string{pii, raw, secret}, wantKept: []string{pii, secret}},
		{name: "one that may not, adding alone", namespace: unlisted, declared: []string{pii, raw, secret}, wantSent: []string{pii, raw, secret}},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			t.Parallel()

			spec := sjobodv1alpha1.LakehouseProjectSpec{ID: acme, ExpectsLocks: tt.declared}
			record := &doors.ProjectResponse{ExpectedLocks: &doors.ExpectedLocks{Names: []string{secret, pii}}}

			differs := differences(spec, record, nil, nil, locks.allows(tt.namespace, spec.ID))

			var sent []string
			if differs.expects != nil {
				sent = differs.expects.declared
			}

			if !slices.Equal(sent, tt.wantSent) {
				t.Errorf("sends %v, want %v", sent, tt.wantSent)
			}

			if !slices.Equal(differs.kept, tt.wantKept) {
				t.Errorf("keeps %v, want %v", differs.kept, tt.wantKept)
			}
		})
	}
}

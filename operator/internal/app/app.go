// Package app builds the operator's manager from its environment and runs it.
package app

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"maps"
	"net/http"
	"os"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/go-logr/logr"
	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"
	"go.opentelemetry.io/otel"
	"k8s.io/apimachinery/pkg/runtime"
	clientgoscheme "k8s.io/client-go/kubernetes/scheme"
	"k8s.io/client-go/rest"
	ctrl "sigs.k8s.io/controller-runtime"
	"sigs.k8s.io/controller-runtime/pkg/cache"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/config"
	"sigs.k8s.io/controller-runtime/pkg/healthz"
	metricsserver "sigs.k8s.io/controller-runtime/pkg/metrics/server"

	sjobodv1alpha1 "sjobod.dev/operator/api/v1alpha1"
	"sjobod.dev/operator/internal/catalog"
	"sjobod.dev/operator/internal/controller"
	"sjobod.dev/operator/internal/telemetry"
)

// The leader-election lease in the operator's own namespace, and the events the election records.
// +kubebuilder:rbac:groups=coordination.k8s.io,resources=leases,verbs=get;list;watch;create;update;patch
// +kubebuilder:rbac:groups="",resources=events,verbs=create;patch
// +kubebuilder:rbac:groups=events.k8s.io,resources=events,verbs=create;patch

// leaseName names the leader-election lease, one per release namespace.
const leaseName = "sjobod-operator.sjobod.dev"

// defaultRecheck is how often a resource is read against the catalog when nothing changed it. A few hundred resources
// then ask the catalog a few times a second at most.
const defaultRecheck = 5 * time.Minute

// reconcileTimeout bounds one reconcile, so one that cannot finish gives its worker back to the other resources.
const reconcileTimeout = 2 * time.Minute

// Config is the operator's configuration.
type Config struct {
	CatalogURL string
	// CatalogTokenFile holds the pod's projected token for the catalog's audience.
	CatalogTokenFile string
	// Namespace is the operator's own, which holds its leader-election lease.
	Namespace string
	// Watch maps each watched namespace to what it may declare. Namespace is always watched, and may declare any id
	// unless Watch names it with lists of its own.
	Watch controller.Scope
	// Locks maps each namespace that may declare locks to the projects it may declare them of. Watch stands in for none of it,
	// and Namespace is not exempt.
	Locks controller.LockScope
	// Recheck is how long after a reconcile a resource is read against the catalog again.
	Recheck        time.Duration
	LeaderElection bool
	// HealthAddr serves the liveness and readiness probes; "0" serves none.
	HealthAddr string
	Telemetry  telemetry.Config
}

// ErrMissingSetting reports the environment variables the operator cannot run without.
var ErrMissingSetting = errors.New("a required setting is unset")

// ConfigFromEnv reads the configuration the chart renders.
func ConfigFromEnv() (Config, error) {
	cfg := Config{
		CatalogURL:       os.Getenv("SJOBOD_CATALOG_URL"),
		CatalogTokenFile: os.Getenv("SJOBOD_CATALOG_TOKEN_FILE"),
		Namespace:        os.Getenv("POD_NAMESPACE"),
		Recheck:          defaultRecheck,
		LeaderElection:   true,
		HealthAddr:       ":8081",
		Telemetry: telemetry.Config{
			Endpoint:  os.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT"),
			TokenFile: os.Getenv("SJOBOD_OTLP_TOKEN_FILE"),
		},
	}
	if raw := os.Getenv("SJOBOD_WATCH"); raw != "" {
		if err := json.Unmarshal([]byte(raw), &cfg.Watch); err != nil {
			return Config{}, fmt.Errorf("SJOBOD_WATCH must map each watched namespace to its projects and warehouses: %w", err)
		}
	}

	if raw := os.Getenv("SJOBOD_LOCKS"); raw != "" {
		if err := json.Unmarshal([]byte(raw), &cfg.Locks); err != nil {
			return Config{}, fmt.Errorf("SJOBOD_LOCKS must map each namespace to the projects it may declare locks of: %w", err)
		}
	}

	if raw := os.Getenv("SJOBOD_RECHECK_SECONDS"); raw != "" {
		seconds, err := strconv.Atoi(raw)
		if err != nil || seconds <= 0 {
			return Config{}, fmt.Errorf("SJOBOD_RECHECK_SECONDS must be a positive number of seconds, not %q", raw)
		}

		cfg.Recheck = time.Duration(seconds) * time.Second
	}

	missing := []string{}

	for name, value := range map[string]string{
		"SJOBOD_CATALOG_URL":        cfg.CatalogURL,
		"SJOBOD_CATALOG_TOKEN_FILE": cfg.CatalogTokenFile,
		"POD_NAMESPACE":             cfg.Namespace,
	} {
		if value == "" {
			missing = append(missing, name)
		}
	}

	if len(missing) > 0 {
		return Config{}, fmt.Errorf("%w: %s", ErrMissingSetting, strings.Join(missing, ", "))
	}

	return cfg, nil
}

// Run reconciles until ctx is cancelled, as the identity restConfig authenticates.
func Run(ctx context.Context, restConfig *rest.Config, cfg Config, log *slog.Logger) error {
	ctrl.SetLogger(logr.FromSlogHandler(log.Handler()))

	scheme := runtime.NewScheme()
	if err := clientgoscheme.AddToScheme(scheme); err != nil {
		return fmt.Errorf("registering the core kinds: %w", err)
	}

	if err := sjobodv1alpha1.AddToScheme(scheme); err != nil {
		return fmt.Errorf("registering the lakehouse kinds: %w", err)
	}

	scope := scopeOf(cfg)
	if err := errors.Join(scope.Validate(), cfg.Locks.Validate()); err != nil {
		return err
	}

	watched := slices.Sorted(maps.Keys(scope))

	mgr, err := ctrl.NewManager(restConfig, ctrl.Options{
		Scheme: scheme,
		Cache:  readFrom(scope, cfg.Locks),
		// No scrape port: package telemetry pushes the controller's metrics.
		Metrics:                       metricsserver.Options{BindAddress: "0"},
		HealthProbeBindAddress:        cfg.HealthAddr,
		LeaderElection:                cfg.LeaderElection,
		LeaderElectionID:              leaseName,
		LeaderElectionNamespace:       cfg.Namespace,
		LeaderElectionReleaseOnCancel: true,
		Controller:                    config.Controller{ReconciliationTimeout: reconcileTimeout},
	})
	if err != nil {
		return fmt.Errorf("building the manager: %w", err)
	}

	doors, err := catalog.New(cfg.CatalogURL, cfg.CatalogTokenFile, func(next http.RoundTripper) http.RoundTripper {
		return otelhttp.NewTransport(next)
	})
	if err != nil {
		return fmt.Errorf("building the catalog client: %w", err)
	}

	if err := controller.IndexFields(ctx, mgr); err != nil {
		return err
	}

	if err := register(mgr, doors, cfg, scope); err != nil {
		return err
	}

	if err := controller.ObserveReadiness(mgr, otel.Meter("sjobod.operator")); err != nil {
		return err
	}

	if err := mgr.AddHealthzCheck("ping", healthz.Ping); err != nil {
		return fmt.Errorf("adding the liveness check: %w", err)
	}

	if err := mgr.AddReadyzCheck("ping", healthz.Ping); err != nil {
		return fmt.Errorf("adding the readiness check: %w", err)
	}

	log.InfoContext(ctx, "operator starting", "namespace", cfg.Namespace, "watching", watched, "locksFrom", slices.Sorted(maps.Keys(cfg.Locks)))

	if err := mgr.Start(ctx); err != nil {
		return fmt.Errorf("running the manager: %w", err)
	}

	return nil
}

// readFrom is the namespaces each kind is read from: the watched ones, and for a lock those it may be declared in too. One
// applied in a watched namespace that may declare none is read so that it can say so.
func readFrom(scope controller.Scope, locks controller.LockScope) cache.Options {
	watched, locking := map[string]cache.Config{}, map[string]cache.Config{}
	for name := range scope {
		watched[name], locking[name] = cache.Config{}, cache.Config{}
	}

	for name := range locks {
		locking[name] = cache.Config{}
	}

	return cache.Options{
		DefaultNamespaces: watched,
		ByObject:          map[client.Object]cache.ByObject{&sjobodv1alpha1.LakehouseLock{}: {Namespaces: locking}},
	}
}

// scopeOf is cfg.Watch, with the operator's own namespace allowed every id where Watch gives it no lists.
func scopeOf(cfg Config) controller.Scope {
	scope := make(controller.Scope, len(cfg.Watch)+1)
	maps.Copy(scope, cfg.Watch)

	if _, listed := scope[cfg.Namespace]; !listed {
		scope[cfg.Namespace] = controller.Declarable{Projects: []string{"*"}, Warehouses: []string{"*"}}
	}

	return scope
}

// register adds a reconciler of each lakehouse kind to the manager.
func register(mgr ctrl.Manager, doors *catalog.Client, cfg Config, scope controller.Scope) error {
	recheck := cfg.Recheck
	events := mgr.GetEventRecorder("sjobod-operator")
	reconcilers := []interface{ SetupWithManager(ctrl.Manager) error }{
		&controller.LakehouseProjectReconciler{Client: mgr.GetClient(), Catalog: doors, Events: events, Recheck: recheck, Scope: scope, Locks: cfg.Locks},
		&controller.LakehouseWarehouseReconciler{Client: mgr.GetClient(), Catalog: doors, Events: events, Recheck: recheck, Scope: scope},
		&controller.LakehouseRoleReconciler{Client: mgr.GetClient(), Catalog: doors, Events: events, Recheck: recheck, Scope: scope},
		&controller.LakehouseGrantReconciler{Client: mgr.GetClient(), Catalog: doors, Events: events, Recheck: recheck, Scope: scope},
		&controller.LakehouseLockReconciler{Client: mgr.GetClient(), Catalog: doors, Events: events, Recheck: recheck, Scope: cfg.Locks},
	}

	for _, r := range reconcilers {
		if err := r.SetupWithManager(mgr); err != nil {
			return err
		}
	}

	return nil
}

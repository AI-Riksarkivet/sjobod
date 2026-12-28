package main

import (
	"context"
	"fmt"

	"dagger/sjobod/internal/dagger"
)

// greptimeImage is the GreptimeDB the observability fixture runs (deploy/fixtures/observability). Move both together:
// the alert drill checks the rules against this engine.
const greptimeImage = "docker.io/greptime/greptimedb:v1.3.3"

// chartsBase is the container of the chart gates: make, the tools they run and the source.
func (m *Sjobod) chartsBase(src *dagger.Directory) *dagger.Container {
	return dag.Container().
		From(debianImage).
		WithExec([]string{"apt-get", "update"}).
		WithExec([]string{"apt-get", "install", "-y", "--no-install-recommends", "make", "ca-certificates"}).
		With(withTools(src, "helm", "helm-docs", "promtool", "schema")).
		WithDirectory("/src", src, dagger.ContainerWithDirectoryOpts{
			Exclude: []string{"**/.env", "**/.env.*", ".venv", ".git", "node_modules", ".dagger", "frontend/node_modules", ".localbin"},
		}).
		WithWorkdir("/src")
}

// Charts runs the chart's gates: helm lint, the renders and what they must hold, the production overlay's render check,
// the alert rules under promtool, and whether the generated chart docs are current. It stops at the first failure.
func (m *Sjobod) Charts(
	ctx context.Context,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
) (string, error) {
	// The helm module's own default image is not pinned.
	lintBase := dag.Container().From(debianImage).
		WithExec([]string{"apt-get", "update"}).
		WithExec([]string{"apt-get", "install", "-y", "--no-install-recommends", "ca-certificates"}).
		With(withTools(src, "helm"))
	if _, err := dag.Helm(src.Directory("chart"), dagger.HelmOpts{BaseHelmContainer: lintBase}).Lint(ctx); err != nil {
		return "", fmt.Errorf("helm lint: %w", err)
	}
	return m.chartsBase(src).
		// Git ignores chart/charts/, so a fresh checkout has no subcharts and no render succeeds.
		WithExec([]string{"make", "k3s-deps"}).
		// `helm lint` exits 0 on a chart whose `required` guards refuse every render.
		WithExec([]string{"sh", "-c", "helm template sjobod chart " + renderArgs + " >/dev/null"}).
		WithExec([]string{"bash", "-c", networkPolicyGate}).
		WithExec([]string{"bash", "-c", securityGate}).
		WithExec([]string{"make", "prod-render-check"}).
		WithExec([]string{"make", "alert-rules-check"}).
		WithExec([]string{"make", "chart-docs-check"}).
		Stdout(ctx)
}

// renderArgs is the least a real deployment must state for the chart to render: each argument answers a guard in
// chart/templates that refuses the render without it. Naming `image.repository` is what makes it a real deployment;
// tests/chart renders with `image.localImages` instead. The addresses are documentation ranges and example.com names.
const renderArgs = "--set image.repository=ghcr.io/example/sjobod " +
	"--set-string image.tags.lance-rest-catalog=1.2.3 --set-string image.tags.web-console=1.2.3 " +
	"--set-string nats.url=tls://nats.example.com:4222 " +
	"--set route.parentRefs[0].name=edge --set route.parentRefs[0].namespace=edge-system " +
	"--set route.hostnames[0]=lance.example.com " +
	"--set networkPolicy.apiServerEgress[0].to[0].ipBlock.cidr=192.0.2.10/32 " +
	"--set networkPolicy.apiServerEgress[0].ports[0].port=6443 " +
	"--api-versions external-secrets.io/v1/ExternalSecret " +
	"--api-versions generators.external-secrets.io/v1alpha1/VaultDynamicSecret " +
	"--set-string auth.oidc.issuer=https://auth.example.com/dex " +
	"--set-string auth.oidc.idpId=corp " +
	"--set-string auth.oidc.connectors.ldap=corp " +
	"--set-string auth.bootstrapAdmin=corp~estate-admin " +
	"--set openbao.enabled=false " +
	"--set-string openbao.externalAddr=https://vault.example.com:8200 " +
	"--set openbao.egress[0].to[0].ipBlock.cidr=198.51.100.20/32 " +
	"--set openbao.egress[0].ports[0].port=8200 " +
	"--set signing.provisioned=true " +
	"--set nats.auth.provisioned=true " +
	"--set objectStore.events.provisioned=true " +
	"--set objectStore.enabled=false " +
	"--set-string objectStore.externalEndpoint=https://s3.example.com " +
	"--set postgres.enabled=false " +
	"--set-string postgres.externalHost=pg.example.com " +
	"--set postgres.egress[0].to[0].ipBlock.cidr=198.51.100.40/32 " +
	"--set postgres.egress[0].ports[0].port=5432 " +
	"--set-string openfga.podAnnotations.sjobod\\\\.dev/openfga-datastore=pg.example.com:5432/openfga " +
	"--set objectStore.egress[0].to[0].ipBlock.cidr=203.0.113.20/32 " +
	"--set objectStore.egress[0].ports[0].port=443 " +
	"--set nats.egress[0].to[0].ipBlock.cidr=198.51.100.30/32 " +
	"--set nats.egress[0].ports[0].port=4222 " +
	"--set auth.oidc.egress[0].to[0].ipBlock.cidr=203.0.113.30/32 " +
	"--set auth.oidc.egress[0].ports[0].port=443 " +
	"--set dex.enabled=false"

// networkPolicyGate checks that `networkPolicy.enabled=false` renders no NetworkPolicy and `true` the isolation set.
const networkPolicyGate = `set -euo pipefail
RENDER_ARGS="` + renderArgs + `"
# Comment lines are dropped, so no check below is met, or failed, by a comment.
render() { helm template sjobod chart $RENDER_ARGS "$@" | grep -v '^[[:space:]]*#'; }
# A render goes to a file first, so that one that fails stops the script: in '$(render | grep -c X || true)' it would count
# as no X. The Deployment shows that something was rendered.
render --set networkPolicy.enabled=false > /tmp/np-off.yaml
grep -q "kind: Deployment" /tmp/np-off.yaml
off=$(grep -c "kind: NetworkPolicy" /tmp/np-off.yaml || true); [ "$off" = "0" ] || exit 1
render --set networkPolicy.enabled=true > /tmp/np.yaml
count=$(grep -c "kind: NetworkPolicy" /tmp/np.yaml); [ "$count" -ge 9 ] || exit 1
grep -q "default-deny" /tmp/np.yaml
grep -q "allow-dns" /tmp/np.yaml
grep -q "k8s-app: kube-dns" /tmp/np.yaml
grep -q -- "-allow-secret-store-egress" /tmp/np.yaml
grep -q "NotIn" /tmp/np.yaml`

// securityGate checks that every workload names a ServiceAccount the chart renders, that a first-party account has no
// token unless a binding uses it, and that no pod runs as a database's uid.
const securityGate = `set -euo pipefail
RENDER_ARGS="` + renderArgs + `"
# Comment lines are dropped, so no check below is met, or failed, by a comment.
render() { helm template sjobod chart $RENDER_ARGS "$@" | grep -v '^[[:space:]]*#'; }
# To a file first, as in networkPolicyGate: a render that fails stops the script.
render > /tmp/sa.yaml
grep -q "kind: Deployment" /tmp/sa.yaml
# Every workload's pod names a ServiceAccount this render creates, so none runs as the namespace's shared 'default'.
workloads=$(grep -cE '^kind: (Deployment|StatefulSet|DaemonSet|Job|CronJob)$' /tmp/sa.yaml || true)
named=$(grep -E '^ +serviceAccountName: ' /tmp/sa.yaml | awk '{print $2}' | tr -d '"' | sort || true)
[ "$(grep -c . <<<"$named" || true)" -ge "$workloads" ] || exit 1
rendered=$(awk '/^kind: ServiceAccount$/{sa=1;next} sa && /^  name: /{print $2; sa=0}' /tmp/sa.yaml | tr -d '"' | sort -u)
[ -z "$(comm -23 <(sort -u <<<"$named") <(echo "$rendered"))" ] || exit 1
# A first-party account ('-sa-' in its name) has no token unless a binding uses it: a token nothing uses is a credential for
# whoever reads the pod.
tokened=$(awk '/^---/{if(n!="" && !off) print n; n=""; off=0; sa=0} /^kind: ServiceAccount$/{sa=1} sa && /^  name: /{n=$2} sa && /^automountServiceAccountToken: false/{off=1} END{if(n!="" && !off) print n}' /tmp/sa.yaml | tr -d '"' | grep -- '-sa-' | sort -u || true)
bound=$(grep -A1 -E '^ +- kind: ServiceAccount$' /tmp/sa.yaml | awk '/name:/{print $2}' | tr -d '"' | sort -u || true)
[ -z "$(comm -23 <(echo "$tokened") <(echo "$bound"))" ] || exit 1
# 'if', not '!': set -e ignores a negated command, so '! grep -q' could never fail this gate.
if grep -q "runAsUser: 999" /tmp/sa.yaml; then exit 1; fi
grep -q "runAsUser: 65532" /tmp/sa.yaml`

// AlertRulesDrill checks that GreptimeDB accepts the expression of every shipped alert rule. promtool, which
// `make alert-rules-check` runs, accepts expressions GreptimeDB answers with an error, and such a rule never fires. An
// empty store lets a wrong join pass, so the script first writes a sample of every series the rules' cases name. A join
// with a metric an estate has never seen is refused there and not here.
//
// It runs the script and not `make alert-rules-drill`, which passes when no datasource answers.
func (m *Sjobod) AlertRulesDrill(
	ctx context.Context,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
) (string, error) {
	greptime := dag.Container().
		From(greptimeImage).
		WithExposedPort(4000).
		// Dagger does not put an image's ENTRYPOINT before a service's default args, so the binary is named.
		WithDefaultArgs([]string{"greptime", "standalone", "start", "--http-addr", "0.0.0.0:4000"}).
		AsService()

	return m.base(src).
		WithServiceBinding("greptimedb", greptime).
		WithEnvVariable("SJOBOD_GREPTIME_URL", "http://greptimedb:4000").
		WithExec([]string{"uv", "run", "--no-sync", "python", "scripts/alert_rules_drill.py", "--write-samples"}).
		Stdout(ctx)
}

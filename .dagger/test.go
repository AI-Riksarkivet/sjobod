package main

import (
	"context"
	"strconv"

	"dagger/sjobod/internal/dagger"
)

// natsImage is the server version the NATS fixture deploys (deploy/fixtures/nats).
const natsImage = "nats:2.15.4-alpine"

// withRenderableChart gives a container what it needs to render the chart: the helm `src` pins and the subcharts, which
// chart/charts/ holds only after `make k3s-deps`, since git ignores it.
func withRenderableChart(src *dagger.Directory) dagger.WithContainerFunc {
	return func(c *dagger.Container) *dagger.Container {
		return c.
			WithExec([]string{"apt-get", "update"}).
			// git is for the comment gate's tests, which make a repository.
			WithExec([]string{"apt-get", "install", "-y", "--no-install-recommends", "make", "ca-certificates", "git"}).
			With(withTools(src, "helm")).
			// `make k3s-deps` runs again on every source change, so what helm fetches is cached.
			WithMountedCache("/root/.cache/helm", dag.CacheVolume("sjobod-helm-cache")).
			WithMountedCache("/root/.local/share/helm", dag.CacheVolume("sjobod-helm-data")).
			WithExec([]string{"make", "k3s-deps"})
	}
}

// Test runs the offline pytest suite: every testpath but tests/chart, which ChartTests runs, without the `e2e` marker.
// `--ignore=tests/chart` would not do: pytest 9.1 still collects a directory `testpaths` names.
//
// The suite's Postgres server is laid out where `make postgres` puts it, `.localbin/postgres`, and root conftest.py
// starts it.
//
// With `splits` above 1 it runs one group of that many, numbered from 1. `least_duration` with no stored durations deals
// the tests out in turn, so each test runs in exactly one group and no file of durations has to be kept up to date.
func (m *Sjobod) Test(
	ctx context.Context,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
	// +optional
	// +default=1
	splits int,
	// +optional
	// +default=1
	group int,
) (string, error) {
	postgres, err := postgresInstall(ctx, src.File(postgresValues))
	if err != nil {
		return "", err
	}
	argv := append(pytestArgv(), "-m", "not e2e", "--ignore-glob=tests/chart/*",
		"--splitting-algorithm=least_duration", "--splits", strconv.Itoa(splits), "--group", strconv.Itoa(group))
	return m.pytestLane(src).
		WithDirectory("/src/.localbin/postgres", postgres).
		WithExec(argv).
		Stdout(ctx)
}

// ChartTests runs tests/chart: the render tests of the product chart and the fixtures' charts, and the secret store
// fixture's converge against its own `bao` and the suite's Postgres.
func (m *Sjobod) ChartTests(
	ctx context.Context,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
) (string, error) {
	postgres, err := postgresInstall(ctx, src.File(postgresValues))
	if err != nil {
		return "", err
	}
	bao, err := openbaoBinary(ctx, src.File(openbaoValues))
	if err != nil {
		return "", err
	}
	return m.pytestLane(src).
		WithDirectory("/src/.localbin/postgres", postgres).
		WithFile("/usr/local/bin/bao", bao, dagger.ContainerWithFileOpts{Permissions: 0o755}).
		WithExec(append(pytestArgv(), "tests/chart")).
		Stdout(ctx)
}

// pytestArgv is the pytest command both lanes run.
//
// Dagger buffers an exec's output until it completes, so a hung suite would print nothing. The per-test timeout is there
// to find a hang, far above what any test takes, and its thread method prints every thread's stack. It is not in
// `addopts`, where it would cut off a run under a debugger.
//
// A hosted runner has four cores, hence `-n 4`. The container sets neither CI nor GITHUB_ACTIONS, from which hypothesis
// would pick its ci profile (fixed inputs, no deadline), so the profile is named.
func pytestArgv() []string {
	return []string{"uv", "run", "--no-sync", "pytest", "-q", "-n", "4", "--timeout=300", "--timeout-method=thread", "--hypothesis-profile=ci"}
}

// pytestLane is the container the pytest lanes run in: the synced workspace, a renderable chart, and the OpenFGA server
// root conftest.py starts for each worker.
func (m *Sjobod) pytestLane(src *dagger.Directory) *dagger.Container {
	return m.base(src).
		With(withRenderableChart(src)).
		WithFile("/usr/local/bin/openfga", dag.Container().From(openfgaImage).File("/openfga"))
}

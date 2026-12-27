package main

import (
	"context"

	"dagger/sjobod/internal/dagger"
)

// frontendBase is the pinned bun with the source and the frontend workspace installed from its lockfile.
func (m *Sjobod) frontendBase(src *dagger.Directory) *dagger.Container {
	return dag.Container().
		From(debianImage).
		With(withTools(src, "bun")).
		WithMountedCache("/root/.bun/install/cache", dag.CacheVolume("lance-ns-bun")).
		WithDirectory("/src", src, dagger.ContainerWithDirectoryOpts{
			Exclude: []string{
				// A developer's `.env` holds secrets and is no input of the gates.
				"**/.env",
				"**/.env.*",
				".git",
				"node_modules",
				"frontend/node_modules",
				"frontend/console/.svelte-kit",
				"frontend/console/build",
				"frontend/console/test-results",
			},
		}).
		WithWorkdir("/src/frontend").
		WithExec([]string{"bun", "install", "--frozen-lockfile"})
}

// Frontend runs scripts/frontend_check.sh, as `make frontend-check` does. The Playwright suite needs a browser and has a
// CI job of its own.
func (m *Sjobod) Frontend(
	ctx context.Context,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
) (string, error) {
	return m.frontendBase(src).
		WithExec([]string{"bash", "../scripts/frontend_check.sh"}).
		Stdout(ctx)
}

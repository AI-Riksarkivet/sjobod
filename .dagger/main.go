// Sjobod's build: its gates, images, end-to-end lanes and releases, each called as `dagger call <kebab-case-name>`.
package main

import (
	"dagger/sjobod/internal/dagger"
)

type Sjobod struct{}

// UvPythonImage is the Python and uv the gates run, at the digest the builder stage of .docker/rest-catalog.dockerfile
// names. Move both together.
const UvPythonImage = "ghcr.io/astral-sh/uv:0.14.0-python3.15-trixie-slim@sha256:864fec3566dc96fed76c6cc5aeb3b7d4f508f857b9ab976f418afcc502baafcf"

// base is tools with the workspace installed, so its callers run `uv run --no-sync`. `--all-packages` installs the
// members, which a bare `uv sync` of a workspace leaves out; `--locked` fails on a stale uv.lock instead of resolving
// again.
func (m *Sjobod) base(src *dagger.Directory) *dagger.Container {
	return m.tools(src).WithExec([]string{"uv", "sync", "--all-packages", "--locked"})
}

// tools is the uv image with the source, for a lane that runs scripts and charts and imports no workspace member.
func (m *Sjobod) tools(src *dagger.Directory) *dagger.Container {
	return dag.Container().
		From(UvPythonImage).
		WithMountedCache("/root/.cache/uv", dag.CacheVolume("sjobod-uv-cache")).
		WithDirectory("/src", src, dagger.ContainerWithDirectoryOpts{
			// `.dagger` stays in: some gates and tests read its files.
			Exclude: []string{"**/.env", "**/.env.*", ".venv", ".hypothesis", ".git", "node_modules", "frontend/node_modules"},
		}).
		WithWorkdir("/src")
}

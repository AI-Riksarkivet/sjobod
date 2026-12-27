package main

import (
	"context"

	"dagger/sjobod/internal/dagger"
)

// Lint runs scripts/lint.sh, as `make lint` does.
func (m *Sjobod) Lint(
	ctx context.Context,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
) (string, error) {
	return m.base(src).
		WithEnvVariable("UV_NO_SYNC", "1").
		With(withTools(src, "shellcheck")).
		// For scripts/one_version_each.sh.
		WithFile(miseBinary, miseBase(src).File(miseBinary)).
		WithEnvVariable("MISE_INSTALL_PATH", miseBinary).
		WithExec([]string{"bash", "scripts/lint.sh"}).
		Stdout(ctx)
}

// CommentGate checks the comments on the lines a change adds (scripts/comment_history_gate.py). The caller makes the
// diff, because a tree handed to a Dagger function carries no `.git`.
func (m *Sjobod) CommentGate(
	ctx context.Context,
	// The change set: `git diff --unified=0 --no-color --no-ext-diff --src-prefix=a/ --dst-prefix=b/ <base>`.
	changes *dagger.File,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
) (string, error) {
	return m.base(src).
		WithFile("/tmp/changes.diff", changes).
		WithExec([]string{"uv", "run", "--no-sync", "python", "scripts/comment_history_gate.py", "--diff", "/tmp/changes.diff"}).
		Stdout(ctx)
}

// Typecheck runs the ty type-checker at the version uv.lock pins.
func (m *Sjobod) Typecheck(
	ctx context.Context,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
) (string, error) {
	return m.base(src).WithExec([]string{"uv", "run", "--no-sync", "ty", "check"}).Stdout(ctx)
}

// goImage is the Go toolchain of the gates, at the release operator/go.mod's `go` directive names.
const goImage = "golang:1.27.5-trixie@sha256:9e90ede802d84ae4c908cea5ebd9751386bd5c925d94e51c45b38844341e4e50"

// GoFmt fails where a file of `.dagger` is not gofmt-formatted; GoFmtFixed formats them.
func (m *Sjobod) GoFmt(
	ctx context.Context,
	// +defaultPath="/.dagger"
	// +optional
	src *dagger.Directory,
) (string, error) {
	return dag.Container().
		From(goImage).
		WithDirectory("/src", src).
		WithWorkdir("/src").
		// `gofmt -l` lists the files and exits 0 either way.
		WithExec([]string{"sh", "-c", `out=$(gofmt -l .); if [ -n "$out" ]; then echo "gofmt: these files are not formatted:"; echo "$out"; exit 1; fi; echo "gofmt: clean"`}).
		Stdout(ctx)
}

// GoFmtFixed returns the `.dagger` tree with gofmt applied: `dagger call go-fmt-fixed export --path=.dagger`.
func (m *Sjobod) GoFmtFixed(
	// +defaultPath="/.dagger"
	// +optional
	src *dagger.Directory,
) *dagger.Directory {
	return dag.Container().
		From(goImage).
		WithDirectory("/src", src).
		WithWorkdir("/src").
		WithExec([]string{"gofmt", "-w", "."}).
		Directory("/src")
}

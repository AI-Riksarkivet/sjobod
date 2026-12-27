package main

import (
	"context"

	"dagger/sjobod/internal/dagger"
)

// Docs builds the documentation site (zensical.toml) with the rendered decks in it, and returns it. It fails on a dead link,
// a missing picture, or a page or a deck that does not build. The tools are pinned by hash, because the site they write is published.
func (m *Sjobod) Docs(
	ctx context.Context,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
) (*dagger.Directory, error) {
	decks, err := m.Slides(ctx, src)
	if err != nil {
		return nil, err
	}
	return m.tools(src).
		// The decks take the place of their sources, which the site would otherwise publish as pages.
		WithoutDirectory("docs/slides").
		WithDirectory("docs/slides", decks).
		WithExec([]string{"uv", "pip", "install", "--system", "--require-hashes", "-r", ".github/docs-requirements.txt"}).
		WithExec([]string{"zensical", "build", "--clean", "--strict"}).
		Directory("site").
		Sync(ctx)
}

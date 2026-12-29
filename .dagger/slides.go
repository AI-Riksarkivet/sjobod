package main

import (
	"context"

	"dagger/sjobod/internal/dagger"
)

// marpImage renders a deck: Marp, and the browser it draws with.
const marpImage = "marpteam/marp-cli:v4.5.1@sha256:3cf660df7b9737f875e57f7169dff0b08d1d3ab604ea2d655ab761102942fa42"

// renderDecks renders each deck in the working directory to HTML and PDF. It first renders a copy that measures itself, and
// fails on a slide whose content does not fit or whose picture does not load.
const renderDecks = `set -eu
marp() { node /home/marp/.cli/marp-cli.js --no-stdin --html --allow-local-files --theme sjobod.css "$@"; }
mkdir -p /out/assets
for deck in [0-9]*.md; do
  name="${deck%.md}"
  marp --template bare -o "$name.check.html" "$deck"
  { echo '<script>'; cat /overflow.js; echo '</script>'; } >> "$name.check.html"
  found="$("$CHROME_PATH" --headless --no-sandbox --allow-file-access-from-files --virtual-time-budget=10000 --dump-dom "file://$PWD/$name.check.html" \
    | grep -o '<title>overflow: [^<]*' | head -n 1)"
  if [ "$found" != '<title>overflow: none' ]; then echo "$deck: $found" >&2; exit 1; fi
  marp -o "/out/$name.html" "$deck"
  marp --pdf -o "/out/$name.pdf" "$deck"
done
cp assets/* /out/assets/
`

// Slides builds the decks of docs/slides as HTML and PDF. It fails when a deck names a file that is not there, when a
// slide or a diagram holds more than a room can take in, and when a slide overflows.
func (m *Sjobod) Slides(
	ctx context.Context,
	// +defaultPath="/"
	// +optional
	src *dagger.Directory,
) (*dagger.Directory, error) {
	prepared := m.tools(src).
		WithExec([]string{"python", "docs/slides/build.py", "/decks"}).
		Directory("/decks")
	return dag.Container().
		From(marpImage).
		WithUser("root").
		WithEnvVariable("CHROME_NO_SANDBOX", "true").
		WithDirectory("/decks", prepared).
		WithFile("/overflow.js", src.File("docs/slides/overflow.js")).
		WithWorkdir("/decks").
		WithExec([]string{"sh", "-c", renderDecks}).
		Directory("/out").
		Sync(ctx)
}

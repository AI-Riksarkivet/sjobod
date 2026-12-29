#!/usr/bin/env bash
# Check one deck and picture it, six slides to a sheet, in seconds: scripts/slides_preview.sh 05 <directory>
#
# Prints how full its slides are and what `make slides` would refuse, then the sheets it wrote. CHROME_PATH names the browser.
set -euo pipefail

number="${1:?the number of a deck, such as 05}"
out="${2:?a directory to write to}"
root="$(cd "$(dirname "$0")/.." && pwd)"
slides="$root/docs/slides"
chrome="${CHROME_PATH:-$(command -v chromium || command -v google-chrome)}"
export SJOBOD_TOOLS="bun,uv"
# shellcheck source=scripts/tools.sh
. "$root/scripts/tools.sh"

mkdir -p "$out"
out="$(cd "$out" && pwd)"
rm -rf "$out/assets" "$out"/sheet-*.png "$out"/*.html "$out"/*.md
uv run --quiet --frozen --project "$root" python "$slides/build.py" --only "$number" "$out" || true
cd "$out"
marp="$(sed -n 's/^const marpImage = ".*:v\([0-9.]*\)@.*/\1/p' "$root/.dagger/slides.go")"
bunx "@marp-team/marp-cli@$marp" --no-stdin --html --allow-local-files --theme sjobod.css --template bare -o deck.html "$number"-*.md 2>/dev/null

browse() {
  "$chrome" --headless --no-sandbox --disable-background-networking --disable-component-update --hide-scrollbars --allow-file-access-from-files --user-data-dir="$out/.chrome-$1" \
    --virtual-time-budget=10000 "${@:2}" 2>/dev/null
  rm -rf "$out/.chrome-$1"
}

check() {
  { cat deck.html; echo '<script>'; cat "$slides/overflow.js"; echo '</script>'; } >check.html
  browse check --dump-dom "file://$out/check.html" | grep -o '<title>overflow: [^<]*' | sed 's/<title>//; s/; /\n/g'
}

sheet() {
  {
    cat deck.html
    echo "<style>body{display:grid;grid-template-columns:1000px 1000px;grid-auto-rows:563px;gap:10px;background:#888}"
    echo "body>svg:not(:nth-of-type(n+$(($1 * 6 + 1))):nth-of-type(-n+$(($1 * 6 + 6)))){display:none}</style>"
  } >"sheet-$1.html"
  browse "$1" --window-size=2010,1709 --screenshot="$out/sheet-$1.png" "file://$out/sheet-$1.html"
  echo "$out/sheet-$1.png"
}

count="$(grep -o '<section' deck.html | wc -l)"
check &
for ((index = 0; index * 6 < count; index++)); do sheet "$index" & done
wait

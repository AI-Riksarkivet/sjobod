#!/usr/bin/env bash
# Fail where a tool or an image has one version in one file and another in the next.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/tools.sh

failed=0
say() { printf '!! %s\n' "$1" >&2; failed=1; }
# pinned <tool>: its version in mise.toml.
pinned() { sed -n "s/^$1 = \"\(.*\)\"$/\1/p" mise.toml; }
# held <image>: the version another file gives the program that image brings, and the file.
held() {
  case "$1" in
    ghcr.io/astral-sh/uv) echo "$(pinned uv) mise.toml" ;;
    oven/bun) echo "$(pinned bun) mise.toml" ;;
    golang) echo "$(sed -n 's/^go //p' operator/go.mod) operator/go.mod" ;;
    python) echo "$(cat .python-version) .python-version" ;;
    # The bus's chart carries the version of the server it runs.
    nats) echo "$(sed -n '/- name: nats$/,/version:/s/.*version: "\(.*\)"/\1/p' deploy/fixtures/nats/chart/Chart.yaml) deploy/fixtures/nats/chart/Chart.yaml" ;;
    rancher/k3s) echo "$(sed -n 's/^K3S_VERSION="v\([0-9.]*\).*/\1/p' scripts/k3s-install.sh) scripts/k3s-install.sh" ;;
  esac
}

# Offline: mise.lock has an address and a digest for each tool at its version, on every platform.
project_mise lock --check >/dev/null || say "mise.lock is not what mise.toml asks for: run bin/mise lock"

# references: each `name:tag` as `<name> <tag> <file>:<line>`, written on one line or, as a chart's values have it, on a
# `repository:` line and a `tag:` line below it. A `charts` directory holds the subcharts `make k3s-deps` fetches.
references() {
  grep -rnE --exclude-dir=charts --include='*.go' --include='*.dockerfile' --include='*.yaml' --include='*.yml' --include='*.sh' \
    '[a-z0-9]:v?[0-9]' .dagger .docker .github chart deploy scripts |
    grep -vE '^[^:]+:[0-9]+:[[:space:]]*(#|//)' |
    sed -nE 's#@sha256:[0-9a-f]+##g; s#^([^:]+:[0-9]+):.*[^a-z0-9./_-](([a-z0-9.-]+/)*[a-z][a-z0-9_-]*):(v?[0-9][a-zA-Z0-9._-]*).*$#\2 \4 \1#p'
  find chart deploy -name charts -prune -o -name '*.yaml' -exec awk '
    { match($0, /^ */); indent = RLENGTH; value = $2; gsub(/"/, "", value) }
    $1 == "repository:" { name = value; at = indent; line = FNR }
    $1 == "tag:" && name != "" && indent == at && FNR - line > 0 && FNR - line < 4 { print name, value, FILENAME ":" FNR }' {} +
}
# Each image and its version: a tag without its `v`, its variant (`-alpine`) and its digest. A tag of one short number
# (`postgres:19`) counts only for an image that has a version with a dot elsewhere: other names carry a port there.
images="$(references | sed -E 's#^docker\.io/(library/)?##' | awk '
  { version = $2; sub(/^v/, "", version); sub(/-.*/, "", version) }
  version ~ /^[0-9]+(\.[0-9]+)(\.[0-9]+)?$/ { dotted[$1]; print $1, version, $3; next }
  version ~ /^[0-9][0-9]?[0-9]?$/ { short[++n] = $1 " " version " " $3 }
  END { for (i = 1; i <= n; i++) { split(short[i], part, " "); if (part[1] in dotted) print short[i] } }' | sort -u)"
while read -r image version where; do
  read -r other elsewhere <<<"$(awk -v image="$image" '$1 == image { print $2, $3; exit }' <<<"$images")"
  [[ "$version" == "$other" ]] || say "$image is $version in $where and $other in $elsewhere"
  read -r other elsewhere <<<"$(held "$image")"
  [[ "$version" == "${other:-$version}" ]] || say "$image is $version in $where and $other in $elsewhere"
done <<<"$images"

engine="$(sed -n 's/.*"engineVersion": *"v\([^"]*\)".*/\1/p' dagger.json)"
[[ "$engine" == "$(pinned dagger)" ]] || say "Dagger is $engine in dagger.json and $(pinned dagger) in mise.toml"

[[ "$failed" == 0 ]] || exit 1
echo "one version each: $(grep -c . <<<"$images") image references, and mise.lock"

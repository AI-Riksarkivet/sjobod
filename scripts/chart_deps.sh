#!/usr/bin/env bash
# Fetch the charts that a chart names as its dependencies into its charts/ directory, which git ignores.
#
#   scripts/chart_deps.sh <chart directory>
set -euo pipefail

CHART="${1:?usage: scripts/chart_deps.sh <chart directory>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
. "$ROOT/scripts/tools.sh"
AGAIN="$ROOT/scripts/again.sh"
HELM="$ROOT/scripts/helm.sh"
[ -f "$CHART/Chart.yaml" ] || { echo "no Chart.yaml in $CHART" >&2; exit 2; }

# `helm dependency build` never removes an archive, and helm renders every one it finds, so a subchart Chart.yaml no
# longer names would still be rendered.
rm -f "$CHART"/charts/*.tgz
grep -q '^dependencies:' "$CHART/Chart.yaml" || exit 0

# `helm dependency build` resolves an https repository only when the local helm config knows it, and an `oci://` one always.
mapfile -t URLS < <("$HELM" dependency list "$CHART" | awk 'NR > 1 && $3 ~ /^https?:/ { print $3 }' | sort -u)
for url in "${URLS[@]}"; do
  "$AGAIN" "$HELM" repo add --force-update "chart-$(printf '%s' "$url" | sha256sum | cut -c1-8)" "$url" >/dev/null
done
"$AGAIN" "$HELM" dependency build --skip-refresh "$CHART" >/dev/null

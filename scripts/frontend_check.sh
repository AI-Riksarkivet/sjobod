#!/usr/bin/env bash
# Every check of the console but its browser suite: `make frontend-check` and CI's `dagger call frontend` both run this.
# All of them run, and it fails if any did.
set -euo pipefail
cd "$(dirname "$0")/../frontend"
. ../scripts/tools.sh

failed=()
for task in check lint fmt:check test knip; do
  echo "== bun run $task"
  bun run "$task" || failed+=("$task")
done
[ "${#failed[@]}" -eq 0 ] || { echo "!! failed: ${failed[*]}" >&2; exit 1; }

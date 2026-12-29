#!/usr/bin/env bash
# Lint the Python, the shell scripts, the YAML and the repository's own rules. `make lint` and CI's `dagger call lint` both
# run this, so neither judges what the other does not. The console's lint is one of scripts/frontend_check.sh's, and the
# operator's is in `make operator-check`.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/tools.sh

uv run ruff check .
uv run ruff format --check .
bash scripts/shellcheck.sh
bash scripts/one_version_each.sh
uv run python scripts/lakehouse_names_no_client.py
uv run python scripts/refused_names.py
uv run python scripts/one_audit_writer.py
uv run yamllint --strict chart deploy operator/charts
uv run python scripts/every_ci_lane_has_a_make_target.py
uv run python scripts/every_e2e_suite_runs_in_a_lane.py

#!/usr/bin/env bash
# Check the OpenFGA model: model.fga is valid, the tests in model.fga.yaml pass, and model.json, which the services read, is
# what model.fga transforms to. `make fga-test` and CI's ms-authz job both run this.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/tools.sh

model=packages/lakehouse/src/lakehouse/governed/auth/model
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# First, because `model transform` writes JSON for an invalid model too (fga v0.9.0).
fga model validate --file "$model.fga"
fga model test --tests "$model.fga.yaml"
fga model transform --file "$model.fga" | jq -S . >"$work/transformed.json"
jq -S . "$model.json" | diff -u - "$work/transformed.json" || { echo "!! model.json drifted from model.fga" >&2; exit 1; }

#!/usr/bin/env bash
# Run the Dagger CLI mise.toml pins, on the engine `make dagger-engine` starts: scripts/dagger.sh call lint.
#
# The engine is always named, because a CLI given none starts its own and removes every `dagger-engine-*` container on
# the host, other repositories' too (v1.0.0). DAGGER_ENGINE chooses another; `image://` lets the CLI start its own, for a
# fresh runner.
set -euo pipefail

. "$(dirname "${BASH_SOURCE[0]}")/tools.sh"
export DAGGER_ENGINE="${DAGGER_ENGINE:-container+docker://${DAGGER_ENGINE_NAME:-sjobod-dagger-engine}}"
exec dagger "$@"

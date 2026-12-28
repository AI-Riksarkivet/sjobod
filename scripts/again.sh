#!/usr/bin/env bash
# Run a command that fetches from another project's server, and again when it fails: such a server cuts a connection now
# and then. Five times in about half a minute; the last failure is this script's.
#
#   scripts/again.sh <command> [<argument>...]
set -uo pipefail

for pause in 2 4 8 16; do
  "$@" && exit 0
  echo "!! failed, again in $pause s: ${1##*/} ${*:2}" >&2
  sleep "$pause"
done
exec "$@"

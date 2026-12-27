#!/usr/bin/env bash
# Put the tools mise.toml pins first on PATH, installing what is missing. A script that needs one of them sources this. Run
# as a program, it runs its arguments with them: `scripts/tools.sh kubectl get pods`.
#
# TOOLS_PATH is the PATH of those tools. A caller that brings them itself, as a Dagger lane does, sets it beforehand, and
# nothing is installed then. SJOBOD_TOOLS names the only ones to install, separated by commas.
#
# Every way a tool could stay out is an error here, because the script would otherwise run the computer's own.

# project_mise <argument>...: mise with this project's files alone. A person's own settings, or a file in a directory above,
# could turn a tool off, add one that cannot be fetched, or ignore the lock.
project_mise() {
  local root none
  root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  # No such file: mise 2026.12.20 takes that for no settings, and refuses /dev/null.
  none="$root/.mise-settings-of-nobody.toml"
  env -u MISE_ENABLE_TOOLS -u MISE_DISABLE_TOOLS -u MISE_IDIOMATIC_VERSION_FILE_ENABLE_TOOLS -u MISE_LOCKFILE -u MISE_LOCKED \
    ${SJOBOD_TOOLS:+"MISE_ENABLE_TOOLS=$SJOBOD_TOOLS"} "MISE_GLOBAL_CONFIG_FILE=$none" "MISE_SYSTEM_CONFIG_FILE=$none" \
    "MISE_CEILING_PATHS=$(dirname "$root")" "MISE_TRUSTED_CONFIG_PATHS=$root" "$root/bin/mise" --cd "$root" "$@"
}

tools_path() {
  local wanted found
  # Fails on a version that mise.lock does not hold, which `mise ls --missing` and `mise bin-paths` only leave out.
  project_mise install --quiet >&2 || return 1
  if [[ -n "${SJOBOD_TOOLS:-}" ]]; then
    wanted="$(tr , '\n' <<<"$SJOBOD_TOOLS" | grep -c .)"
  else
    wanted="$(grep -c '^\[\[tools\.' "$(dirname "${BASH_SOURCE[0]}")/../mise.lock")"
  fi
  found="$(project_mise ls --local --installed --json | grep -c '"installed": true')"
  if [[ "$found" != "$wanted" ]]; then
    echo "!! mise brought $found of the $wanted tools asked of it" >&2
    return 1
  fi
  project_mise bin-paths | paste -sd: -
}
TOOLS_PATH="${TOOLS_PATH:-$(tools_path)}"
[[ -n "$TOOLS_PATH" ]] || { echo "!! the tools mise.toml pins could not be installed" >&2; exit 1; }
export TOOLS_PATH PATH="$TOOLS_PATH:$PATH"
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then exec "$@"; fi

# shellcheck shell=bash
# Sourced by the e2e scripts. Each credential is a file in CREDENTIALS, which the suites find through
# LANCE_E2E_CREDENTIALS, and never an exported value: every process the run starts would inherit that.
# The sourcing script removes the directory when it exits.

CREDENTIALS="$(mktemp -d)"

# keep NAME VALUE: write the credential NAME, readable by this user alone. printf is a builtin, so VALUE reaches no argv.
keep() { (umask 077; printf '%s' "$2" > "$CREDENTIALS/$1"); }

# authorized TOKEN CURL-ARGS...: curl with TOKEN as its bearer. The header is read on stdin, so the token reaches no argv;
# pass a request body with -d.
authorized() { local token="$1"; shift; printf 'authorization: Bearer %s\n' "$token" | curl -H @- "$@"; }

# password_grant TOKEN-URL CLIENT SECRET SCOPE USERNAME PASSWORD: the identity token Dex issues. The form is read on
# stdin, so no secret reaches an argv.
password_grant() {
  printf 'grant_type=password&client_id=%s&client_secret=%s&scope=%s&username=%s&password=%s' "$2" "$3" "$4" "$5" "$6" \
    | curl -s -m 20 "$1" --data @- \
    | uv run python -c "import sys,json;print(json.load(sys.stdin).get('id_token',''))"
}

# suites_store_token <release>: print a two-hour token of the ServiceAccount `sjobod-e2e-suites` for the audience the
# release's store trusts. A suite exchanges it at the store's STS, so no suite holds the store's root pair. It fails when
# the release names no audience or the token cannot be issued.
suites_store_token() {
  local release="$1" audience
  audience="$("$(dirname "${BASH_SOURCE[0]}")/helm.sh" get values "$release" --all -o json \
    | python3 -c 'import json, sys; print(json.load(sys.stdin)["objectStore"]["identity"]["audience"])')" || return 1
  [ -n "$audience" ] || return 1
  kubectl create token sjobod-e2e-suites --audience "$audience" --duration 2h
}

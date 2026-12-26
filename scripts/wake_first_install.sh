#!/usr/bin/env bash
# wake_first_install.sh [<release>]: wake what waits while the release is installed for the first time beside the
# development fixtures. Runs in the background of that install and ends with it. Where everything already runs it changes
# nothing.
#
# On an empty cluster each step waits for the one before: the secret store for the seed scripts this release renders,
# Postgres and the object store for passwords from the secret store, the catalog for a login that only a provisioned
# Postgres can issue. Nobody tells the waiting side that its turn has come: the External Secrets Operator (v2.10.0) asks
# again after up to 7 minutes, and the kubelet looks for a missing mount again after up to 2.
set -uo pipefail
RELEASE="${1:-sjobod}"
LIMIT="${LIMIT:-600}"
K=(kubectl ${NAMESPACE:+--namespace "$NAMESPACE"})
# The release and the fixtures that wait for it.
OWN=(--selector "app.kubernetes.io/instance in ($RELEASE,dex,nats,postgres,rustfs)")

# until_it_is <kubectl wait argument>...: wait while the install that started this script runs. It gives up quietly, because
# the install itself says what is wrong.
until_it_is() {
  while [ "$SECONDS" -lt "$LIMIT" ] && kill -0 "$PPID" 2>/dev/null; do
    "${K[@]}" wait --timeout=5s "$@" >/dev/null 2>&1 && return
    sleep 1
  done
  exit 0
}

# ask_again <JSONPath condition>: ask for each secret that is not there and that meets the condition, and wait until it is.
ask_again() {
  local missing
  missing="$("${K[@]}" get externalsecrets "${OWN[@]}" -o jsonpath="{range .items[?($1)]}{.metadata.name}={.status.conditions[?(@.type==\"Ready\")].status}{\"\\n\"}{end}" |
    sed -n '/=True$/d; s/=.*//p' | xargs)"
  [ -n "$missing" ] || return 0
  echo "   asking again for $missing"
  # shellcheck disable=SC2086 # a list of names
  "${K[@]}" annotate externalsecret $missing "external-secrets.io/force-sync=$(date +%s)" --overwrite >/dev/null
  # shellcheck disable=SC2086
  until_it_is --for=condition=Ready externalsecret $missing
}

# look_again: replace each pod that looked for a mount in vain and has not started. It holds nothing, and a new pod looks at
# once.
look_again() {
  local waiting
  waiting="$(comm -12 \
    <("${K[@]}" get pods "${OWN[@]}" --field-selector=status.phase=Pending --no-headers -o custom-columns=:.metadata.name 2>/dev/null | sort) \
    <("${K[@]}" get events --field-selector=reason=FailedMount --no-headers -o custom-columns=:.involvedObject.name 2>/dev/null | sort -u) |
    xargs)"
  [ -n "$waiting" ] || return 0
  echo "   starting again $waiting"
  # shellcheck disable=SC2086 # a list of names
  "${K[@]}" delete pod $waiting --wait=false >/dev/null
}

until_it_is --for=create "configmap/$RELEASE-openbao-seed"
look_again

until_it_is --for=condition=Available "deploy/$RELEASE-openbao"
"${K[@]}" wait --for=condition=Ready "secretstore/$RELEASE-vault" --timeout=1s >/dev/null 2>&1 ||
  "${K[@]}" annotate secretstore "$RELEASE-vault" "sjobod.dev/store-seeded=$(date +%s)" --overwrite >/dev/null
until_it_is --for=condition=Ready "secretstore/$RELEASE-vault"
# Not the certificate of a client's own database: it comes from the client's namespace, once the client is installed.
ask_again "@.spec.secretStoreRef.name==\"$RELEASE-vault\""
look_again

until_it_is --for=condition=Complete job --selector app.kubernetes.io/component=postgres-provision
# The logins that the secret store's database engine issues, which it cannot before.
ask_again '@.spec.dataFrom[0].sourceRef.generatorRef.kind=="VaultDynamicSecret"'
look_again

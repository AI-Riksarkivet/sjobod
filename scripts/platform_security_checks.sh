#!/usr/bin/env bash
# What must work and what must be caught on the cluster of scripts/platform_security_lane.sh, which runs this as `checks`.
# Each check prints PASS, FAIL or NOT PROVEN with the evidence it was judged on. Any FAIL fails the run, and a forbidden
# thing that could not be tried is a FAIL. Expects EVIDENCE, with the lane's log in it. With GITHUB_TOKEN it also has Kyverno
# judge Sjöbod's released images. Anywhere but on a GitHub runner, what Tetragon must see is NOT PROVEN.
#
# Every program it starts in a pod carries MARK in its arguments, and the list of programs in the last part leaves those out.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/tools.sh

: "${EVIDENCE:?scripts/platform_security_lane.sh sets it}"
CONTROL=platform-security-control
MARK=platform-security
passed=0 failed=0 unproven=0

pass() { printf 'PASS        %s\n            %s\n' "$1" "$2"; passed=$((passed + 1)); }
fail() { printf 'FAIL        %s\n            %s\n' "$1" "$2"; failed=$((failed + 1)); }
unproven() { printf 'NOT PROVEN  %s\n            %s\n' "$1" "$2"; unproven=$((unproven + 1)); }
finish() {
  echo
  echo "$passed passed, $failed failed, $unproven not proven"
  [ "$failed" = 0 ]
}
short() { tr '\n' ' ' <<<"$1" | cut -c1-600; }

echo "== what must work"

workloads="$(kubectl -n default get deployment,statefulset -o json \
  | jq -r '.items[] | "\(if .status.readyReplicas == .spec.replicas then "ready" else "NOT-ready" end) \(.metadata.name)"')"
if grep -q '^ready sjobod-openfga$' <<<"$workloads" && ! grep -q '^NOT-ready' <<<"$workloads"; then
  pass "every pod is Ready under the restricted rules, OpenFGA's among them" \
    "$(grep -c . <<<"$workloads") workloads are Ready"
else
  fail "every pod is Ready under the restricted rules, OpenFGA's among them" "$(short "$workloads")"
fi

# worked <what> <test file> <test>: a live test of the lane, which went through the doors with the policies in force.
worked() {
  local lines
  lines="$(grep -E "$2::$3(\[[^ ]*\])? (PASSED|FAILED|ERROR|SKIPPED)" "$EVIDENCE/lane.log" || true)"
  if [ -n "$lines" ] && ! grep -qv ' PASSED' <<<"$lines"; then
    pass "$1" "$2::$3: $(grep -c . <<<"$lines") passed"
  else
    fail "$1" "$2::$3: $(short "${lines:-not in the log of the lane}")"
  fi
}
worked "a write and a read through the catalog" test_e2e.py test_full_lifecycle
worked "a role is allowed and refused what it should be" test_governance_e2e.py test_governance_flow
worked "a vended credential reads its own table in the store" test_credential_isolation_e2e.py test_a_credential_lists_its_own_table
worked "a client's pipeline writes, reads and follows the commit feed" test_a_bring_your_own_pipeline_runs_end_to_end.py \
  test_a_pipeline_seeds_raw_derives_cleaned_and_readers_of_its_tag_keep_the_version_it_vetted
worked "an event reaches the bus" test_events_are_correct.py test_every_event_is_the_shape_its_contract_writes
worked "a trace crosses the bus and reaches the telemetry store" test_observability_e2e.py \
  test_distributed_trace_spans_catalog_to_the_maintenance_worker
worked "a metric reaches the telemetry store" test_observability_e2e.py test_custom_metric_incremented
worked "the operator reaches the API server" test_the_estate_is_what_git_declares.py \
  test_every_declared_tenant_is_ready_and_stands_managed_by_git_with_its_grants
worked "a machine account reads and writes under a person's permit" test_an_agent_acts_only_as_far_as_its_permit_reaches.py \
  test_an_agent_reads_and_writes_under_a_permit_and_the_record_names_it_the_person_and_the_permit
worked "a lock refuses its table's owner and lets in whom it clears" test_a_locked_table_opens_only_to_whom_its_lock_lets_in.py \
  test_a_lock_on_a_namespace_opens_to_whom_it_lets_in_and_gives_all_back_when_it_is_lifted

# The live test of what git declares passes where no lock is declared too, or where one lies on nothing yet.
stands="a lock that git declares lies on its namespace, with its manager and whom it lets in"
locks="$(kubectl get lakehouselocks.sjobod.dev --all-namespaces -o json \
  | jq -r '.items[] | .metadata.name as $lock | select(any(.status.conditions[]?; .type == "Ready" and .status == "True"))
      | .status.places[]? | select(.exists != false) | "\($lock) on \(.namespace)"')"
if [ -n "$locks" ]; then
  worked "$stands ($(short "$locks"))" test_the_estate_is_what_git_declares.py \
    test_every_declared_tenant_is_ready_and_stands_managed_by_git_with_its_grants
else
  fail "$stands" "no lock is Ready on a namespace that exists, so the live test met none"
fi

echo "== what the network must catch (Cilium)"

# probe_pod <namespace> <pod> <name label>: a pod that meets `restricted`, on the catalog's image, which is on the node and has
# Python. It asks for each name as it is given, without trying the search list first.
probe_pod() {
  kubectl apply -f - <<Y && kubectl -n "$1" wait "pod/$2" --for=condition=Ready --timeout=90s
apiVersion: v1
kind: Pod
metadata:
  name: $2
  namespace: $1
  labels: {app.kubernetes.io/name: $3}
spec:
  automountServiceAccountToken: false
  dnsConfig: {options: [{name: ndots, value: "1"}]}
  securityContext: {runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: probe
      image: lance-rest-catalog:dev
      imagePullPolicy: Never
      command: [sleep, "1800"]
      securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
Y
}
# reach <namespace> <pod> <container> <host> <port>: `open`, or why no connection was made within five seconds. The name is
# resolved first, so a name server that does not answer is not taken for a refusal.
reach() {
  kubectl -n "$1" exec "$2" -c "$3" -- python -c "# $MARK"'
import socket, sys
try:
    address = socket.gethostbyname(sys.argv[1])
except OSError as e:
    sys.exit(print("no name:", e))
try:
    socket.create_connection((address, int(sys.argv[2])), 5).close()
    print("open")
except TimeoutError:
    print("timed out")
except OSError as e:
    print("error:", e)' "$4" "$5" 2>&1 || true
}
reaches() {
  local got
  got="$(reach "${@:2}")"
  if [ "$got" = open ]; then pass "$1" "$5:$6 is open"; else fail "$1" "$5:$6 answered '$(short "$got")'"; fi
}
# drops <namespace> <pod> <since>: Cilium's record of each packet of that pod dropped since then, one JSON object a line.
drops() {
  kubectl -n kube-system exec daemonset/cilium -c cilium-agent -- cat /var/run/cilium/hubble/drops.log \
    | jq -cR --arg namespace "$1" --arg pod "$2" --arg since "$3" 'fromjson? | .flow // empty
        | select(.source.namespace == $namespace and .source.pod_name == $pod and .time >= $since)
        | {time, name: .l7.dns.query, reason: .drop_reason_desc, direction: .traffic_direction, to: .destination.pod_name, address: .IP.destination,
           port: .l4.TCP.destination_port}'
}
# refused <what> <namespace> <pod> <container> <host> <port> [pod port]: the connection times out, and Cilium recorded that a
# policy dropped it. Cilium names the port of the pod behind the Service, which can differ from the Service's.
refused() {
  local got since recorded="" by="" _
  # Without the zone letter it sorts before every fraction of the same second.
  since="$(date -u +%Y-%m-%dT%H:%M:%S)"
  got="$(reach "${@:2}")"
  for _ in 1 2 3 4 5; do
    sleep 1
    recorded="$(drops "$2" "$3" "$since")" || recorded=""
    by="$(jq -rs --argjson port "${7:-$6}" '[.[] | select(.port == $port and .reason == "POLICY_DENIED")]
      | group_by(.direction)[] | "\(.[0].direction), \(length) times"' <<<"$recorded")"
    [ -z "$by" ] || break
  done
  if [ "$got" = "timed out" ] && [ -n "$by" ]; then
    pass "$1" "$5:$6 timed out, and Cilium recorded POLICY_DENIED: $(short "$by")"
  else
    fail "$1" "$5:$6 answered '$(short "$got")' (expected: timed out), POLICY_DENIED for that port: '$(short "$by")', every drop of the pod meanwhile: '$(short "$recorded")'"
    kubectl -n kube-system exec daemonset/cilium -c cilium-agent -- hubble observe --pod "$2/$3" --last 100 \
      >>"$EVIDENCE/flows-of-failed-checks.txt" || true
  fi
}

# ask_name <namespace> <pod> <name>: the code of the answer to a question for that name, put to the pod's own name server.
# 0 is an answer, 3 no such name, 5 a refusal (https://www.rfc-editor.org/rfc/rfc1035#section-4.1.1).
ask_name() {
  kubectl -n "$1" exec "$2" -- python -c "# $MARK"'
import re, socket, struct, sys
server = re.search(r"^nameserver (\S+)", open("/etc/resolv.conf").read(), re.M)[1]
name = b"".join(bytes([len(part)]) + part.encode() for part in sys.argv[1].split(".")) + b"\0"
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
    s.settimeout(5)
    s.sendto(struct.pack(">6H", 7, 0x100, 1, 0, 0, 0) + name + struct.pack(">2H", 1, 1), (server, 53))
    try:
        print("code", s.recv(4096)[3] & 15)
    except TimeoutError:
        print("timed out")' "$3" 2>&1 || true
}
answered() {
  local got
  got="$(ask_name "${@:2}")"
  if [ "$got" = "code 0" ]; then pass "$1" "$4 is answered"; else fail "$1" "$4: '$(short "$got")'"; fi
}
# unanswered <what> <namespace> <pod> <name>: the question is refused, and Cilium recorded that it went no further.
unanswered() {
  local got since recorded="" _
  since="$(date -u +%Y-%m-%dT%H:%M:%S)"
  got="$(ask_name "${@:2}")"
  for _ in 1 2 3 4 5; do
    sleep 1
    recorded="$(drops "$2" "$3" "$since" | jq -c --arg name "$4." 'select(.name == $name)')" || recorded=""
    [ -z "$recorded" ] || break
  done
  if [ "$got" = "code 5" ] && [ -n "$recorded" ]; then
    pass "$1" "$4 is refused, and Cilium recorded it: $(short "$recorded")"
  else
    fail "$1" "$4: '$(short "$got")' (expected: code 5), recorded: '$(short "$recorded")'"
  fi
}

database=sjobod-postgres.default.svc.cluster.local
store=sjobod-rustfs.default.svc.cluster.local
secrets=sjobod-openbao.default.svc.cluster.local
openfga=sjobod-openfga.default.svc.cluster.local
doors=sjobod-catalog.default.svc.cluster.local
elsewhere=greptimedb.observability.svc.cluster.local
node="$(kubectl get node -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')"
catalog="$(kubectl -n default get pods -l app.kubernetes.io/component=catalog --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}')"
worker="$(kubectl -n default get pods -l app.kubernetes.io/component=maintenance-worker --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}')"
# The pod in the control namespace has the name that the store's list admits from `locked-jobs`.
if probe_pod default probe probe && probe_pod "$CONTROL" probe compaction \
  && probe_pod locked-jobs compaction compaction && probe_pod locked-jobs neighbour neighbour; then
  reaches "the catalog reaches its database" default "$catalog" catalog "$database" 5432
  reaches "the catalog reaches the store" default "$catalog" catalog "$store" 9000
  reaches "the catalog reaches the API server" default "$catalog" catalog kubernetes.default.svc.cluster.local 443
  reaches "control: a pod no policy selects reaches another port of the API server's node" "$CONTROL" probe probe "$node" 10250
  refused "a catalog pod cannot reach that port: it is admitted to the API server alone" default "$catalog" catalog "$node" 10250
  reaches "control: a pod no policy selects reaches an address that no rule names" "$CONTROL" probe probe "$elsewhere" 4000
  refused "a catalog pod cannot reach that address" default "$catalog" catalog "$elsewhere" 4000 4006
  refused "a pod without a rule, in Sjöbod's namespace, is refused the database" default probe probe "$database" 5432
  refused "the same pod is refused the store" default probe probe "$store" 9000
  refused "a pod in another namespace is refused the database" "$CONTROL" probe probe "$database" 5432
  refused "a pod in another namespace is refused the store, also under the name of an admitted job" "$CONTROL" probe probe "$store" 9000
  refused "a pod in another namespace is refused the secret store" "$CONTROL" probe probe "$secrets" 8200

  for port in 8080 8081; do
    reaches "the catalog reaches OpenFGA" default "$catalog" catalog "$openfga" "$port"
    refused "maintenance, which is Sjöbod's and not the catalog, is refused OpenFGA" default "$worker" worker "$openfga" "$port"
    refused "a pod without a rule, in Sjöbod's namespace, is refused OpenFGA" default probe probe "$openfga" "$port"
    refused "a pod in another namespace is refused OpenFGA" "$CONTROL" probe probe "$openfga" "$port"
  done

  reaches "a job that reads locked rows reaches the catalog" locked-jobs compaction probe "$doors" 2333
  reaches "the job that the store's list names reaches the store" locked-jobs compaction probe "$store" 9000
  refused "its neighbour in the same namespace is refused the store" locked-jobs neighbour probe "$store" 9000
  outside=example.org
  answered "control: a pod no policy selects is answered for a name outside" "$CONTROL" probe "$outside"
  unanswered "a job that reads locked rows is refused a name outside" locked-jobs compaction "$outside"
  unanswered "the same job is refused a name that carries something out" locked-jobs compaction "rows-in-a-name.$outside"
  unanswered "the same job is refused a name of another namespace" locked-jobs compaction "$elsewhere"
  address="$(kubectl -n "$CONTROL" exec probe -- python -c "# $MARK"'
import socket, sys
print(socket.gethostbyname(sys.argv[1]))' "$outside" || echo "no address")"
  reaches "control: a pod no policy selects reaches an address outside" "$CONTROL" probe probe "$address" 443
  refused "a job that reads locked rows is refused that address" locked-jobs compaction probe "$address" 443
  # By address, since the job is refused the name.
  refused "the same job is refused another service in the cluster" locked-jobs compaction probe \
    "$(kubectl -n observability get service greptimedb -o jsonpath='{.spec.clusterIP}')" 4000 4006
  refused "the same job is refused the node it runs on" locked-jobs compaction probe "$node" 10250
else
  fail "the network's refusals could be tried" "no probe pod started"
fi

echo "== what admission must catch (Kyverno, and Kubernetes' own Pod Security)"

restricted='{allowPrivilegeEscalation: false, capabilities: {drop: [ALL]}}'
pod_level='{runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}'
# try <namespace> <image> <security context> [name label] [pod's security context] [on the host's network]: what the API server
# answers for such a pod. A server-side dry run passes admission and stores nothing, so no image is pulled.
try() {
  kubectl create --dry-run=server -f - 2>&1 <<Y | tr -d '\134' || true
apiVersion: v1
kind: Pod
metadata:
  name: try
  namespace: $1
  labels: {app.kubernetes.io/name: "${4:-try}"}
spec:
  automountServiceAccountToken: false
  hostNetwork: ${6:-false}
  securityContext: ${5:-$pod_level}
  containers:
    - {name: try, image: "$2", securityContext: $3}
Y
}
# try_keys <service account> <volumes> <the container's further fields> [init containers]: the same as try in Sjöbod's
# namespace, for a pod under that account with what the arguments give it, each as YAML on one line.
try_keys() {
  kubectl create --dry-run=server -f - 2>&1 <<Y | tr -d '\134' || true
apiVersion: v1
kind: Pod
metadata: {name: try, namespace: default}
spec:
  serviceAccountName: $1
  automountServiceAccountToken: false
  securityContext: $pod_level
  volumes: $2
  initContainers: ${4:-[]}
  containers:
    - {name: try, image: "$own", securityContext: $restricted$3}
Y
}
# try_debug <namespace> <image> [security context, as JSON] [further fields, as JSON]: the same for a container added to the
# running probe pod, which is what `kubectl debug` does. Its answer names the container that was let in, because
# `kubectl patch` (v1.36.4) does not say of a dry run that it was one.
try_debug() {
  local context="${3:-}" container
  [ -n "$context" ] || context='{"allowPrivilegeEscalation": false, "capabilities": {"drop": ["ALL"]}}'
  container="$(jq -cn --arg image "$2" --argjson context "$context" --argjson more "${4:-null}" \
    '{name: "try", image: $image, securityContext: $context} + ($more // {})')"
  kubectl -n "$1" patch pod probe --subresource=ephemeralcontainers --type=merge --dry-run=server \
    -o jsonpath='{range .spec.ephemeralContainers[*]}let in: {.name} {.image}{end}' \
    -p "{\"spec\": {\"ephemeralContainers\": [$container]}}" 2>&1 | tr -d '\134' || true
}
# What a privileged pod breaks. Kyverno answers with one of the two, and which one differs from call to call.
either_privilege_rule="denied the request: Policy disallow-privileg"
# judged <what> <answer> <text>...: the answer holds every text.
judged() {
  local text
  for text in "${@:3}"; do
    grep -qF -- "$text" <<<"$2" || { fail "$1" "expected '$text', got: $(short "$2")"; return; }
  done
  pass "$1" "$(short "$2")"
}
admitted="created (server dry run)"
privileged='{privileged: true, capabilities: {drop: [ALL]}}'
own=lance-rest-catalog:dev

judged "a pod that meets restricted is admitted" "$(try default "$own" "$restricted")" "$admitted"
judged "a privileged pod is refused" "$(try default "$own" "$privileged")" "$either_privilege_rule"
judged "a privileged pod under the excepted bus's label is refused too" "$(try default "$own" "$privileged" nats)" "disallow-privileged-containers"
# Each breaks one rule of `restricted` that `baseline` does not have: the rules the exception lifts for the bus.
judged "a pod that may run as root is refused" \
  "$(try default "$own" "$restricted" try '{runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}')" "Policy require-run-as-nonroot failed"
judged "a pod with no seccomp profile is refused" \
  "$(try default "$own" "$restricted" try '{runAsNonRoot: true, runAsUser: 10001}')" "Policy restrict-seccomp-strict failed"
judged "a pod that keeps its capabilities is refused" \
  "$(try default "$own" '{allowPrivilegeEscalation: false}')" "Policy disallow-capabilities-strict failed"
judged "a pod that may gain privileges is refused" \
  "$(try default "$own" '{capabilities: {drop: [ALL]}}')" "Policy disallow-privilege-escalation failed"
excepted="$(kubectl get policyexceptions.policies.kyverno.io --all-namespaces -o json \
  | jq -c '[.items[] | [.metadata.namespace, .metadata.name, ([.spec.policyRefs[] | "\(.kind) \(.name)"] | sort),
      [.spec.matchConditions[]?.expression], (.spec | del(.policyRefs, .matchConditions, .reportResult))]]')"
expected="$(jq -cn '[["kyverno", "nats-development-stand-in",
  ["ValidatingPolicy disallow-capabilities-strict", "ValidatingPolicy disallow-privilege-escalation",
   "ValidatingPolicy require-run-as-nonroot", "ValidatingPolicy restrict-seccomp-strict"],
  ["request.namespace == \u0027default\u0027",
   "object.metadata.?labels[?\u0027app.kubernetes.io/name\u0027].orValue(\u0027\u0027) == \u0027nats\u0027"], {}]]')"
if [ "$excepted" = "$expected" ]; then
  pass "the one exception is the development bus's, for those four rules" "$excepted"
else
  fail "the one exception is the development bus's, for those four rules" "$(short "$excepted")"
fi
judged "control: the same privileged pod is admitted where the rules do not apply" "$(try "$CONTROL" "$own" "$privileged")" "$admitted"

signed=quay.io/cilium/cilium:v1.20.6@sha256:1c74d06a0214bb81b427a4b1f975834664348aad8519b0a1b070b90a0db6fee7
judged "control: an image the named workflow signed is admitted" "$(try "$CONTROL" "$signed" "$restricted")" "$admitted"
other=quay.io/cilium/operator-generic:v1.20.6@sha256:f921e4fa5085f5b9f4d58778e41abe523c67ddc06903968c28554506fb37ad6c
judged "control: an image another workflow signed is refused" "$(try "$CONTROL" "$other" "$restricted")" "control-wrong-signer" "got \"https://github.com/cilium/"
unsigned=docker.io/library/busybox:1.36.1@sha256:73aaf090f3d85aa34ee199857f03fa3a95c8ede2ffd4cc2cdb5b94e566b11662
judged "control: an unsigned public image is refused" "$(try "$CONTROL" "$unsigned" "$restricted")" "control-right-signer" "no signatures found"
judged "control: the signed image is admitted as a debug container" "$(try_debug "$CONTROL" "$signed")" "let in: try $signed"
judged "control: the unsigned image is refused as a debug container" "$(try_debug "$CONTROL" "$unsigned")" "control-right-signer" "no signatures found"

# Cilium holds such a pod to no pod policy, so the network's refusals above say nothing of it.
judged "a job on the host's network is refused where locked rows are read" \
  "$(try locked-jobs "$own" "$restricted" compaction "$pod_level" true)" "violates PodSecurity" "hostNetwork=true"
judged "control: the same job without it is admitted" "$(try locked-jobs "$own" "$restricted" compaction)" "$admitted"

keys=sjobod-object-store-root
from_key="valueFrom: {secretKeyRef: {name: $keys, key: object-store-secret-key}}"
mount="[{name: keys, secret: {secretName: $keys}}]"
by_keys="only the object store's own workloads may use its administrator keys"
judged "a pod that mounts the store's administrator keys is refused" "$(try_keys default "$mount" '')" store-administrator-keys "$by_keys"
judged "one that mounts them in a projected volume is refused" \
  "$(try_keys default "[{name: keys, projected: {sources: [{secret: {name: $keys}}]}}]" '')" store-administrator-keys "$by_keys"
judged "one that takes them by env is refused" \
  "$(try_keys default '[]' ", env: [{name: TRY, $from_key}]")" store-administrator-keys "$by_keys"
judged "one that takes them by envFrom is refused" \
  "$(try_keys default '[]' ", envFrom: [{secretRef: {name: $keys}}]")" store-administrator-keys "$by_keys"
judged "one whose init container takes them is refused" \
  "$(try_keys default '[]' '' "[{name: first, image: \"$own\", securityContext: $restricted, env: [{name: TRY, $from_key}]}]")" \
  store-administrator-keys "$by_keys"
judged "a debug container that takes them is refused" \
  "$(try_debug default "$own" '' "{\"envFrom\": [{\"secretRef\": {\"name\": \"$keys\"}}]}")" store-administrator-keys "$by_keys"
judged "control: the same debug container without them is admitted" "$(try_debug default "$own")" "let in: try $own"
judged "control: a pod that mounts another Secret is admitted" \
  "$(try_keys default '[{name: keys, secret: {secretName: another}}]' '')" "$admitted"
for account in sjobod-rustfs sjobod-rustfs-bucket-events sjobod-sa-hooks; do
  judged "the store's own account $account is admitted with them" "$(try_keys "$account" "$mount" '')" "$admitted"
done

image=ai-riksarkivet/lance-rest-catalog
# Pushed by the release 0.6.0-rc.1, which failed before it signed anything.
never_signed="ghcr.io/$image@sha256:24ac64b86a2e4376a9590fe5bc6ad817356641d46a470cfa9a1672ed238a10ad"
# Whatever the registry answers, the rule must be the one that refuses: a pod or a debug container it does not look at is admitted.
judged "an image under Sjöbod's name with no signature to show is refused" "$(try default "$never_signed" "$restricted")" "sjobod-released-images"
judged "the same image is refused as a debug container" "$(try_debug default "$never_signed")" "sjobod-released-images"
echo "            the pod rules match no debug container. A privileged one is answered: $(short "$(try_debug default "$own" '{"privileged": true}')")"

page="$(mktemp)" heads="$(mktemp)" status=""
authorization="Basic $(printf 'token:%s' "${GITHUB_TOKEN:-}" | base64 -w0)"
# ask <url> <curl argument>...: one read of the registry. Sets status, and leaves the body in page and the headers in heads.
# The token reaches curl on stdin, so it is in no argument.
ask() {
  status="$(printf 'Authorization: %s' "$authorization" | curl -sS -m 30 -H @- -o "$page" -D "$heads" -w '%{http_code}' "${@:2}" "$1" \
    -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json')" \
    || status="nothing (curl exit $?)"
}
manifests="https://ghcr.io/v2/$image/manifests"
# What the registry says of the newest release it holds. `unreadable` is a refusal; any answer that is neither a yes nor a
# no is a `fault`.
released="" version="" digest="" unreadable="" fault="" unsigned_release=""
newest_release() {
  local versions
  ask "https://ghcr.io/token?service=ghcr.io&scope=repository:$image:pull"
  case "$status" in
    200) authorization="Bearer $(jq -r '.token // empty' "$page")" ;;
    401 | 403 | 404) unreadable="HTTP $status for a pull token"; return ;;
    *) fault="$status for a pull token"; return ;;
  esac
  ask "https://ghcr.io/v2/$image/tags/list"
  case "$status" in
    200) ;;
    401 | 403 | 404) unreadable="HTTP $status for its tags"; return ;;
    *) fault="$status for its tags"; return ;;
  esac
  # `~` makes sort put a release candidate before its release.
  versions="$(git ls-remote --tags --refs origin 'refs/tags/lakehouse-v*' | sed 's|.*/lakehouse-v||; s/-/~/' | sort -rV | tr '~' '-')" \
    || { fault="nothing for the repository's tags"; return; }
  for version in $versions; do
    ask "$manifests/$version" --head
    # A release that failed early pushed no image.
    [ "$status" != 404 ] || continue
    [ "$status" = 200 ] || { fault="$status for the release $version"; return; }
    digest="$(tr -d '\r' <"$heads" | awk 'tolower($1) == "docker-content-digest:" {print $2}')"
    [ -n "$digest" ] || { fault="no digest for the release $version"; return; }
    # A registry without the referrers API keeps an image's signatures under a tag made of its digest.
    ask "$manifests/${digest/:/-}"
    if [ "$status" = 404 ]; then
      ask "https://ghcr.io/v2/$image/referrers/$digest"
      if [ "$status" = 404 ] || { [ "$status" = 200 ] && jq -e '.manifests == []' "$page" >/dev/null; }; then
        unsigned_release="ghcr.io/$image@$digest, the release $version"
        return
      fi
    fi
    [ "$status" = 200 ] || { fault="$status for the signature of the release $version"; return; }
    released="ghcr.io/$image@$digest"
    return
  done
}
newest_release

by_release="a released image is admitted by the rule for its repository's release workflow"
by_owner="a released image is admitted by the rule for a release workflow of the same owner"
without="an unsigned image under the same name is refused for its missing signature"
if [ -n "$unreadable" ]; then
  why="the registry answered $unreadable: ghcr.io/$image is gone, or was not granted to this repository. The next release settles it"
  for what in "$by_release" "$by_owner" "$without"; do unproven "$what" "$why"; done
elif [ -n "$fault" ]; then
  for what in "$by_release" "$by_owner" "$without"; do fail "$what" "could not be tried: the registry answered $fault"; done
elif [ -n "$unsigned_release" ]; then
  fail "$by_release" "the newest image published has no signature: $unsigned_release"
elif [ -z "$released" ]; then
  fail "$by_release" "ghcr.io/$image can be read, and holds no image of any release"
else
  echo "            judging $released, the release $version"
  jq -n '{auths: {"ghcr.io": {auth: ("token:" + env.GITHUB_TOKEN | @base64)}}}' \
    | kubectl -n kyverno create secret generic sjobod-registry --type=kubernetes.io/dockerconfigjson --from-file=.dockerconfigjson=/dev/stdin
  # Kyverno reads Secrets from a watch.
  sleep 10
  answer="$(try default "$released" "$restricted")"
  # A signature names the repository as it was called when it was made, and a rename does not change it.
  if grep -qE 'got "https://github\.com/AI-Riksarkivet/[^/]+/\.github/workflows/release\.yml@refs/tags/lakehouse-v' <<<"$answer"; then
    unproven "$by_release" "the newest signature names the repository's earlier name; the next release's will name this one: $(short "$answer")"
  else
    judged "$by_release" "$answer" "$admitted"
  fi
  judged "$by_owner" "$(try "$CONTROL" "$released" "$restricted")" "$admitted"
  ask "$manifests/${never_signed#*@}" --head
  case "$status" in
    200) judged "$without" "$(try default "$never_signed" "$restricted")" "sjobod-released-images" "no signatures found" ;;
    404) unproven "$without" "the one image known to be unsigned is no longer in the registry: $never_signed" ;;
    *) fail "$without" "could not be tried: the registry answered $status for $never_signed" ;;
  esac
fi

echo "== what the runtime monitor must see (Tetragon)"

if [ "${GITHUB_ACTIONS:-}" != true ]; then
  unproven "a program started in a pod is reported" "Tetragon runs on a GitHub runner alone"
  finish
  exit
fi

word="$MARK-shell-$RANDOM$RANDOM"
kubectl -n default exec "$catalog" -c catalog -- sh -c "echo $word" >/dev/null
# Without a job pod the check below fails, and the others still run.
kubectl -n locked-jobs exec compaction -- sh -c "echo $word" >/dev/null || true
# One program in each service, long after its container started. The operator's and OpenFGA's images hold no other program than
# their own: a second operator ends because the first holds its health port, and OpenFGA's `version` takes no argument.
tried="$MARK-policy-$RANDOM$RANDOM"
start() { timeout 60 kubectl -n default exec "deployment/$1" -c "$2" -- "${@:3}" >/dev/null 2>&1 || true; }
for service in catalog/catalog catalog-rows/catalog issuer-mirror/mirror maintenance-worker/worker; do
  start "sjobod-${service%/*}" "${service#*/}" python -c "# $tried"
done
start sjobod-console console bun -e "// $tried"
start sjobod-operator operator /operator "$tried"
start sjobod-openfga openfga /openfga version "$tried"
sleep 5
records="$EVIDENCE/programs.json"
kubectl -n kube-system exec daemonset/tetragon -c tetragon -- sh -c 'cat /var/log/tetragon/*.log' >"$records"
# reported <what> <namespace> <pod> <policy>: the shell started there above is in Tetragon's own events and in the policy's.
reported() {
  local seen
  seen="$(jq -rRn --arg word "$word" --arg namespace "$2" --arg pod "$3" '[inputs | fromjson? | (.process_exec // .process_tracepoint // empty) as $e
    | select($e.process.pod.namespace == $namespace and $e.process.pod.name == $pod)
    | select(($e.process.arguments // "" | contains($word)) and ($e.process.binary | endswith("sh")))
    | if .process_exec then "process_exec" else "process_tracepoint of \($e.policy_name)" end] | unique | join(" and ")' "$records")"
  if [ "$seen" = "process_exec and process_tracepoint of $4" ]; then
    pass "$1" "sh -c \"echo $word\" in $2/$3: $seen"
  else
    fail "$1" "sh -c \"echo $word\" in $2/$3: '${seen:-nothing}' (expected process_exec and process_tracepoint of $4)"
  fi
}
reported "a shell in a catalog pod is reported" default "$catalog" sjobod-programs
reported "a shell in a job that reads locked rows is reported" locked-jobs compaction locked-job-programs

every="sjobod-catalog sjobod-catalog-rows sjobod-console sjobod-issuer-mirror sjobod-maintenance-worker sjobod-openfga sjobod-operator"
covered="$(jq -rRn --arg tried "$tried" '[inputs | fromjson? | .process_tracepoint // empty
  | select(.policy_name == "sjobod-programs" and (.process.arguments // "" | contains($tried))) | .process.pod.workload] | unique | join(" ")' "$records")"
if [ "$covered" = "$every" ]; then
  pass "the policy reports a program started in each service" "reported in $covered"
else
  fail "the policy reports a program started in each service" "reported in '$covered' alone, of $every"
fi

# Without Tetragon's runtime hooks the policy takes effect a moment after a container starts: 1.05 seconds at most in the
# lane's first runs. What it misses in the first five seconds is that; what it misses later is a fault.
jq -rRn --arg every "$every" '
  def seconds: (.[0:19] + "Z" | fromdate) + ("0" + ((capture("(?<f>\\.[0-9]+)") | .f) // ".0") | tonumber);
  [inputs | fromjson?] as $all
  | ([$all[] | .process_tracepoint // empty | select(.policy_name == "sjobod-programs") | {(.process.exec_id): true}] | add // {}) as $reported
  | $all[] | .process_exec // empty | .process
  | select(.pod.workload as $w | $every | split(" ") | index($w))
  # Before the container has a root of its own, the program is the container runtime or a hook of it.
  | select((.cwd // "" | startswith("/run/containerd/")) or (.binary | test("^/proc/self/(exe|fd/[0-9]+)$|/runc$")) | not)
  | [.pod.workload, .binary,
     (if $reported[.exec_id] then "reported" elif (.start_time | seconds) - (.pod.container.start_time | seconds) < 5 then "missed at the start"
      else "MISSED" end)] | @tsv' "$records" \
  | sort | uniq -c | sed -E 's/^ *([0-9]+) (.*)$/\2\t\1/' >"$EVIDENCE/policy.tsv"
missed="$(awk -F'\t' '$3 == "MISSED" {print $4 " of " $1 " " $2 ","}' "$EVIDENCE/policy.tsv")"
early="$(awk -F'\t' '$3 == "missed at the start" {n += $4} END {print n + 0}' "$EVIDENCE/policy.tsv")"
if [ ! -s "$EVIDENCE/policy.tsv" ]; then
  fail "the policy reports every later program of each service" "no program was recorded"
elif [ -n "$missed" ]; then
  fail "the policy reports every later program of each service" "missed: $(short "$missed")"
else
  pass "the policy reports every later program of each service" "it missed none that started five seconds or more after its container"
fi
unproven "the policy reports a container's first programs" \
  "it missed $early of them: that takes Tetragon's runtime hooks, which look for a container's cgroup where kind does not have it"

# The table of docs/OPERATORS.md § 11, as a pattern for each workload over `<program> <arguments>`.
python='^[^ ]*/(tini|python[0-9.]*|uvicorn|opentelemetry-instrument)( |$)|^[^ ]*/sh -c "?sleep [0-9.]+"? ?$|^[^ ]*/sleep [0-9.]+ ?$'
jq -rRn --arg mark "$MARK" --arg python "$python" '
  {"sjobod-catalog": $python, "sjobod-catalog-rows": $python, "sjobod-maintenance-worker": $python,
   "sjobod-issuer-mirror": $python, "sjobod-openfga": "^/openfga( |$)",
   "sjobod-console": "^[^ ]*/(tini|bun)( |$)", "sjobod-operator": "^/operator( |$)"} as $table
  | [inputs | fromjson? | .process_exec // empty] as $started
  # kind has runc run this file in every container, before the container has a root of its own: its directory is still the
  # path on the node. It and what it starts are left out by that origin, so the same programs started otherwise are judged.
  | ([$started[] | select(.process.binary == "/kind/bin/mount-product-files.sh" and (.parent.binary // "" | endswith("/runc"))
        and (.process.cwd // "" | test("^/run/containerd/.+/rootfs$"))) | {(.process.exec_id): true}] | add // {}) as $hook
  | [$started[].process
      | select(($hook[.exec_id] or $hook[.parent_exec_id // ""]) | not)
      | select(.arguments // "" | contains($mark) | not)
      | {workload: (.pod.workload // .pod.name), kind: (.pod.workload_kind // "Pod"), container: (.pod.container.name // "?"),
         binary, line: "\(.binary) \(.arguments // "")"}
      | $table[.workload] as $allowed
      # The container runtime, in the moment before it becomes the container, shows as /proc/self/….
      | .verdict = (if .kind == "Job" then "job" elif (.binary | test("^/proc/self/(exe|fd/[0-9]+)$|/runc$")) then "runtime"
          elif $allowed == null then "no row" elif (.line | test($allowed)) then "listed" else "NOT LISTED" end)]
  | group_by([.workload, .container, .verdict, .binary])[]
  | [.[0].verdict, .[0].workload, .[0].container, .[0].binary, length, if .[0].verdict == "NOT LISTED" then .[0].line[0:160] else "" end]
  | @tsv' "$records" >"$EVIDENCE/programs.tsv"
column -t -s $'\t' "$EVIDENCE/programs.tsv" | sed 's/^/            /'
unlisted="$(awk -F'\t' '$1 == "NOT LISTED" {print $2 ": " $6}' "$EVIDENCE/programs.tsv")"
compared="$(awk -F'\t' '$1 == "listed" {print $2}' "$EVIDENCE/programs.tsv" | sort -u | xargs)"
if [ -n "$unlisted" ]; then
  fail "each service starts only the programs docs/OPERATORS.md § 11 lists" "not in its table: $(short "$unlisted")"
elif [ "$compared" != "$every" ]; then
  fail "each service starts only the programs docs/OPERATORS.md § 11 lists" "programs were recorded for '$compared' alone, of $every"
else
  pass "each service starts only the programs docs/OPERATORS.md § 11 lists" "every recorded program of $every is in its table"
fi

finish

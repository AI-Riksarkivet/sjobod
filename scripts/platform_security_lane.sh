#!/usr/bin/env bash
# Run Sjöbod on a throwaway kind cluster under Cilium, Kyverno and Tetragon, one stage at a time:
#
#   platform_security_lane.sh cluster | kyverno | tetragon | lane | checks | evidence
#
# .github/workflows/platform-security.yml runs the stages in that order, each under a time limit. Each writes its log to
# EVIDENCE, and `evidence` adds what the cluster can say of itself. deploy/platform-security/ holds the policies.
#
# Elsewhere every stage but `tetragon` runs too, and the checks then leave out what needs it. Set RUNNER_TEMP to a directory
# of your own, which gets the kubeconfig and the evidence, and CLUSTER to a name of your own, and delete that cluster after.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${RUNNER_TEMP:?a directory for the kubeconfig and the evidence}"

. scripts/tools.sh

FILES=deploy/platform-security
export CLUSTER="${CLUSTER:-platform-security}"
export KUBECONFIG="$RUNNER_TEMP/platform-security.kubeconfig"
# scripts/helm.sh refuses any other context.
export SJOBOD_EXPECT_CONTEXT="kind-$CLUSTER"
export EVIDENCE="$RUNNER_TEMP/platform-security"

# install <release> <namespace> <repository> <version> <helm argument>...
install() {
  bash scripts/helm.sh upgrade --install "$1" "$1" --namespace "$2" --create-namespace --repo "$3" --version "$4" "${@:5}"
}
rolled_out() { kubectl --namespace "$1" rollout status "$2" --timeout=300s; }

cluster() {
  # No wait: the node is Ready only once Cilium runs.
  kind create cluster --name "$CLUSTER" --config "$FILES/lane/kind-config.yaml" --wait 0s
  install cilium kube-system https://helm.cilium.io 1.20.6 -f "$FILES/lane/cilium.yaml"
  rolled_out kube-system daemonset/cilium
  kubectl wait node --all --for=condition=Ready --timeout=180s
  rolled_out kube-system deployment/coredns
  kubectl wait crd/ciliumnetworkpolicies.cilium.io --for=condition=Established --timeout=120s
  # Before Sjöbod is installed, since its pods call the API as they start.
  kubectl apply -f "$FILES/cilium-apiserver.yaml" -f "$FILES/lane/store-clients.yaml" -f "$FILES/lane/namespaces.yaml"
  kubectl apply -f "$FILES/locked-jobs-namespace.yaml" -f "$FILES/locked-jobs-network.yaml"
}

kyverno() {
  local charts=https://kyverno.github.io/kyverno kind
  install kyverno kyverno "$charts" 3.10.0 -f "$FILES/lane/kyverno.yaml" --wait --timeout 480s
  # A Ready pod answers at its Service's address only once kube-proxy has written the rule, a second or two later. The dry
  # run asks the webhook as the API server does.
  for _ in $(seq 30); do
    kubectl apply --dry-run=server -f "$FILES/lane/kyverno-exception-nats.yaml" >/dev/null 2>&1 && break
    sleep 2
  done
  kubectl apply -f "$FILES/lane/kyverno-exception-nats.yaml"
  install kyverno-policies kyverno "$charts" 3.10.0 -f "$FILES/kyverno-policies.yaml"
  kubectl apply -f "$FILES/kyverno-images.yaml" -f "$FILES/kyverno-store-keys.yaml" -f "$FILES/lane/kyverno-controls.yaml"
  for kind in validatingpolicies imagevalidatingpolicies; do
    kubectl wait "$kind.policies.kyverno.io" --all --for=jsonpath='{.status.conditionStatus.ready}'=true --timeout=180s
  done
}

tetragon() {
  # It loads programs into the kernel of the computer it runs on, and some kernels crash on that (cilium/tetragon#6347).
  [ "${GITHUB_ACTIONS:-}" = true ] || { echo "!! Tetragon runs on a GitHub runner alone: gh workflow run platform-security.yml" >&2; return 2; }
  uname -r
  install tetragon kube-system https://helm.cilium.io 1.8.0 -f "$FILES/lane/tetragon.yaml"
  rolled_out kube-system daemonset/tetragon
  rolled_out kube-system deployment/tetragon-operator
  kubectl wait crd/tracingpoliciesnamespaced.cilium.io --for=condition=Established --timeout=120s
  kubectl apply -f "$FILES/tetragon-programs.yaml" -f "$FILES/tetragon-locked-jobs.yaml"
}

# Every packet Cilium has dropped so far, in dropped.txt, and the connections a policy refused, counted.
dropped() {
  kubectl --namespace kube-system exec daemonset/cilium -c cilium-agent -- cat /var/run/cilium/hubble/drops.log \
    | jq -rR 'def side($ip): if .pod_name then "\(.namespace)/\(.pod_name)" else "\($ip) \(.labels // [] | join(","))" end;
      fromjson? | .flow // empty | (.l4.TCP // .l4.UDP // {}) as $l4
      | [.time, .drop_reason_desc, .traffic_direction, (.IP.source as $ip | .source // {} | side($ip)),
         (.IP.destination as $ip | .destination // {} | side($ip)), $l4.destination_port // ""] | @tsv' >"$EVIDENCE/dropped.txt"
  echo "refused by a policy so far (records, direction, from, to, port):"
  awk -F'\t' '$2 == "POLICY_DENIED" {print $3 "\t" $4 "\t" $5 "\t" $6}' "$EVIDENCE/dropped.txt" | sort | uniq -c | sort -rn
}

# The checks read the result of these from this stage's log.
TESTS="
tests/e2e-py/test_e2e.py
tests/e2e-py/test_governance_e2e.py
tests/e2e-py/test_credential_isolation_e2e.py
tests/e2e-py/test_a_bring_your_own_pipeline_runs_end_to_end.py
tests/e2e-py/test_events_are_correct.py
tests/e2e-py/test_observability_e2e.py
tests/e2e-py/test_the_estate_is_what_git_declares.py
tests/e2e-py/test_an_agent_acts_only_as_far_as_its_permit_reaches.py
tests/e2e-py/test_a_locked_table_opens_only_to_whom_its_lock_lets_in.py
"
lane() {
  local node status=0 values="$RUNNER_TEMP/sjobod-network.yaml"
  node="$(kubectl get node -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')"
  sed "s/API_SERVER_IP/$node/" "$FILES/sjobod-network.yaml" >"$values"
  # A cluster of this name exists, so the script makes none, and KEEP_STACK leaves it for the checks.
  KEEP_STACK=1 E2E_EXTRA_VALUES="$values $FILES/locked-jobs-store.yaml $FILES/lane/declares-locks.yaml" \
    E2E_OPERATOR_VALUES="$FILES/lane/operator.yaml" E2E_NAMESPACES='declared-one$confidential' E2E_LOCKS="$FILES/lane/lock.yaml" \
    E2E_TESTS="$(xargs <<<"$TESTS")" bash scripts/e2e_stack.sh || status=$?
  dropped || echo "!! the dropped connections could not be read"
  return "$status"
}

checks() { bash scripts/platform_security_checks.sh; }

# Run after a failure too, so a part that is missing is passed over.
evidence() {
  set +e
  kubectl get pods --all-namespaces -o wide
  kubectl get networkpolicies,ciliumnetworkpolicies,policyexceptions.policies.kyverno.io --all-namespaces
  kubectl get validatingpolicies.policies.kyverno.io,imagevalidatingpolicies.policies.kyverno.io
  kubectl get events --all-namespaces --sort-by=.lastTimestamp >"$EVIDENCE/events.txt"
  kubectl --namespace kyverno logs deployment/kyverno-admission-controller --all-containers --tail=5000 >"$EVIDENCE/kyverno.txt"
  kubectl --namespace kube-system logs daemonset/cilium -c cilium-agent --tail=5000 >"$EVIDENCE/cilium.txt"
  kubectl --namespace kube-system logs daemonset/tetragon -c tetragon --tail=5000 >"$EVIDENCE/tetragon.txt"
  kubectl --namespace kube-system exec daemonset/cilium -c cilium-agent -- cilium-dbg bpf metrics list >"$EVIDENCE/cilium-metrics.txt"
  dropped
  return 0
}

case "${1:-}" in
  cluster | kyverno | tetragon | lane | checks | evidence)
    mkdir -p "$EVIDENCE"
    "$1" 2>&1 | tee "$EVIDENCE/$1.log"
    ;;
  *) sed -n '2,7p' "$0"; exit 2 ;;
esac

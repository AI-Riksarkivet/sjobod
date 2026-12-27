#!/usr/bin/env bash
# Run helm against the cluster the caller means. Call it instead of helm: `upgrade --install` on the wrong cluster does
# not fail, it installs there.
#
# SJOBOD_EXPECT_CONTEXT is the context the caller means. A call that kubectl would send to another one is refused. Unset,
# nothing is checked.
set -euo pipefail

. "$(dirname "${BASH_SOURCE[0]}")/tools.sh"

# These need no cluster, and a host being set up has none yet.
case "${1:-}" in
  template|lint|repo|dependency|dep|show|version|env|create|package|search|pull|plugin|completion|help|"")
    exec helm "$@"
    ;;
esac

# Default to the k3s estate, unless the caller expects a context that kubeconfig does not hold: a kind lane expects
# `kind-<cluster>`, which kind writes to ~/.kube/config.
_k3s="$HOME/.kube/k3s.yaml"
if [[ -z "${KUBECONFIG:-}" && -r "$_k3s" ]]; then
  if [[ -z "${SJOBOD_EXPECT_CONTEXT:-}" ]] \
     || [[ "$(KUBECONFIG="$_k3s" kubectl config current-context 2>/dev/null || true)" == "${SJOBOD_EXPECT_CONTEXT}" ]]; then
    export KUBECONFIG="$_k3s"
  fi
fi

if [[ -n "${SJOBOD_EXPECT_CONTEXT:-}" ]]; then
  actual="$(kubectl config current-context 2>/dev/null || echo '<none>')"
  if [[ "$actual" != "$SJOBOD_EXPECT_CONTEXT" ]]; then
    echo "!! refusing to '$1' against context '$actual' — this caller declared SJOBOD_EXPECT_CONTEXT='$SJOBOD_EXPECT_CONTEXT'" >&2
    echo "   KUBECONFIG=${KUBECONFIG:-<unset, kubectl default>}" >&2
    if [[ -n "${KUBECONFIG:-}" && ! -r "${KUBECONFIG}" ]]; then
      echo "   (that kubeconfig is not readable, so NO context can resolve — this is a missing file, not a wrong cluster)" >&2
    fi
    exit 1
  fi
fi

# git declares the release, so an upgrade or a rollback sets every field the chart renders, also one that a person or a
# controller has set since. Without --force-conflicts, helm 4 stops at such a field.
case "$1" in
  upgrade|rollback) set -- "$1" --server-side=true --force-conflicts "${@:2}" ;;
esac
exec helm "$@"

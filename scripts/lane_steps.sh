# shellcheck shell=bash
# Sourced by scripts/upgrade_from_previous.sh and scripts/backup_restore.sh. Set WORK, a directory for its files, and
# RELEASE first. A script that calls `forward` must call `stop_forwards` when it exits.

# A log line that fails a lane: an error, in the services' format (`lakehouse.process.log_handler`) or uvicorn's, or at any
# level a report that a change was made and the record it owed was not.
HELD_ERROR=' (ERROR|CRITICAL) |^(ERROR|CRITICAL):| — (event_not_owed|provenance_not_recorded|event_owed_not_marked|rename_undoing_not_recorded|trash_refusal_not_recorded|maintenance_drift_counts_not_recorded)( |$)'

FORWARDS=()
stop_forwards() {
  for pid in "${FORWARDS[@]}"; do kill "$pid" 2>/dev/null || true; done
  FORWARDS=()
}

# forward <local port> <target>: kubectl port-forward to <target>'s 2333 on localhost:<port>, once it listens.
forward() {
  local log="$WORK/forward-$1.log"
  rm -f "$log"
  kubectl port-forward "$2" "$1:2333" >"$log" 2>&1 &
  FORWARDS+=("$!")
  for _ in $(seq 1 60); do
    grep -q '^Forwarding from' "$log" && return 0
    sleep 1
  done
  echo "!! kubectl port-forward to $2 never listened on localhost:$1:" >&2
  cat "$log" >&2
  return 1
}

# write_credentials: what the client reads from LANCE_E2E_CREDENTIALS, the Dex client's secret and the store's root key pair.
write_credentials() {
  local key
  mkdir -p "$LANCE_E2E_CREDENTIALS"
  chmod 0700 "$LANCE_E2E_CREDENTIALS"
  (umask 077 && kubectl get cm "$RELEASE-dex" -o jsonpath='{.data.config\.yaml}' | sed -n 's/^ *secret: *//p' | head -1 >"$LANCE_E2E_CREDENTIALS/dex-secret")
  [ -s "$LANCE_E2E_CREDENTIALS/dex-secret" ] || { echo "!! the Dex fixture declares no client secret" >&2; return 1; }
  for key in access-key secret-key; do
    (umask 077 && kubectl get secret "$RELEASE-object-store-root" -o jsonpath="{.data.object-store-$key}" | base64 -d >"$LANCE_E2E_CREDENTIALS/store-root-$key")
    [ -s "$LANCE_E2E_CREDENTIALS/store-root-$key" ] || { echo "!! the store fixture's Secret holds no root $key" >&2; return 1; }
  done
}

# pods_warned: what the release's pods logged at WARNING or above, at most the last 80 lines. A service answers a client
# only that something was unavailable, and logs what.
pods_warned() {
  echo "!! what the pods of $RELEASE warned of:" >&2
  kubectl logs -l "app.kubernetes.io/instance=$RELEASE" --all-containers --prefix --tail=-1 --max-log-requests=40 --ignore-errors 2>/dev/null \
    | grep -E ' (WARNING|ERROR|CRITICAL) |^\[[^]]*\] (WARNING|ERROR|CRITICAL):' | tail -n 80 >&2 || true
}

# since <seconds since the epoch>: seconds since then.
since() { echo $(($(date +%s) - $1)); }

# audit_line <selector> <RFC 3339 time> <file>: wait for an audit that began after <time>, and write the report a
# maintenance pod <selector> picks logged of it to <file>.
#
# It is the second one reported since <time>. The first may have begun before <time>, when what it reads was not up yet.
# The queue holds one audit at a time, so the second began after the first had ended.
audit_line() {
  local selector="$1" after="$2" file="$3" started
  started="$(date +%s)"
  while :; do
    kubectl logs -l "$selector" --since-time="$after" --tail=-1 --max-log-requests=8 >"$WORK/maintenance.log" 2>&1 || true
    # A line begins with its time, and kubectl prints one pod's log after another's.
    grep -E ' (reconcile_clean|reconcile_drift) total=' "$WORK/maintenance.log" | sort | sed -n 2p >"$file" || true
    if [ -s "$file" ]; then
      # A report names what it could not check, and only these lines say why.
      grep -E " source='[^']+' error=" "$WORK/maintenance.log" >&2 || true
      return 0
    fi
    [ "$(since "$started")" -lt 300 ] || { echo "!! no audit that began after $after reported by $selector in 300 s:" >&2; tail -40 "$WORK/maintenance.log" >&2; return 1; }
    sleep 5
  done
}

# held_errors <RFC 3339 time> <pod>...: fail when a pod logged a HELD_ERROR line since <time>. It prints each such line, and
# of the traceback after it the exceptions with their messages, which can quote a statement and a request's values.
held_errors() {
  local after="$1" pod found=0
  shift
  for pod in "$@"; do
    if ! kubectl logs "$pod" --all-containers --since-time="$after" --tail=-1 >"$WORK/held-$pod.log" 2>&1; then
      echo "!! $pod's log could not be read:" >&2; cat "$WORK/held-$pod.log" >&2; found=1; continue
    fi
    if grep -qE "$HELD_ERROR" "$WORK/held-$pod.log"; then
      echo "!! $pod logged an error:" >&2
      awk -v held="$HELD_ERROR" '
        $0 ~ held { print; following = 1; next }
        /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] / || /^(INFO|WARNING|DEBUG):/ { following = 0 }
        following && /^[^ \t[(]/ && !/^(Traceback|The above exception|During handling)/ { print "    " $0 }
      ' "$WORK/held-$pod.log" | head -80 >&2
      found=1
    fi
  done
  return "$found"
}

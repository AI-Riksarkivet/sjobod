"""Run every alert rule against a real GreptimeDB and check that it accepts the expression.

GreptimeDB refuses some PromQL that promtool accepts, and a refused rule never fires. `make alert-rules-check` tests what
the rules mean; this tests only that the engine takes them.

A function the engine lacks is refused on any store. A join is judged by the labels of the metrics it joins, so a store
that holds none of them lets a wrong one pass: `--write-samples` first writes one sample of every series the rules' cases
name (`rules_test.yml`), into an empty store only. One refusal stays unseen then, because every metric is there: `and` or
`unless` with a metric the store has never seen (the head of `rules.yml`).

Usage:
    uv run python scripts/alert_rules_drill.py                # finds the k3s ClusterIP
    SJOBOD_GREPTIME_URL=http://host:4000 uv run python scripts/alert_rules_drill.py --write-samples

Exits 0 when the store evaluates every rule, 1 when it refuses one or the samples, and 2 when no store is reachable.
"""

import argparse
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

# Lazy, because only `--write-samples` needs them and a plain `uv run` installs none of the workspace members' packages.
lazy from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
lazy from opentelemetry.sdk.metrics import MeterProvider
lazy from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader


REPO = Path(__file__).resolve().parents[1]
RULES = REPO / "deploy/alerting/rules.yml"
CASES = REPO / "deploy/alerting/rules_test.yml"


def resolve_datasource() -> str | None:
    """`SJOBOD_GREPTIME_URL`, else the observability fixture's ClusterIP on k3s, else None."""
    if url := os.environ.get("SJOBOD_GREPTIME_URL"):
        return url.rstrip("/")
    kubectl = shutil.which("kubectl")
    if not kubectl:
        return None
    # The default context may be another cluster.
    env = {**os.environ, "KUBECONFIG": os.environ.get("KUBECONFIG", str(Path.home() / ".kube/k3s.yaml"))}
    try:
        out = subprocess.run(  # noqa: S603 - argv is a literal; kubectl resolved via shutil.which
            [kubectl, "get", "svc", "greptimedb", "--namespace", "observability", "-o", "jsonpath={.spec.clusterIP}"],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            check=False,
        )
    except OSError, subprocess.SubprocessError:
        return None
    ip = out.stdout.strip()
    return f"http://{ip}:4000" if ip and out.returncode == 0 else None


def alert_rules() -> list[tuple[str, str]]:
    doc = yaml.safe_load(RULES.read_text())
    return [(rule["alert"], str(rule["expr"])) for group in doc["groups"] for rule in group.get("rules", []) if "alert" in rule]


def stored_metrics(base: str) -> set[str]:
    with urllib.request.urlopen(f"{base}/v1/prometheus/api/v1/label/__name__/values", timeout=20) as resp:  # noqa: S310 - the store the caller named
        return set(json.load(resp)["data"])


def write_samples(base: str) -> str:
    """Write one sample of every series the rules' cases name, and say what is wrong when the store does not hold them after.

    A store that holds metrics already is an estate's, where a sample could fire an alert: nothing is written to it.
    """
    if held := stored_metrics(base):
        return f"{base} holds {len(held)} metrics, and samples go into an empty store only"
    cases = yaml.safe_load(CASES.read_text())["tests"]
    series = [named["series"].partition("{") for case in cases for named in case["input_series"]]
    provider = MeterProvider(metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=f"{base}/v1/otlp/v1/metrics"))])
    meter = provider.get_meter("alert-rules-drill")
    for name, _, labels in series:
        meter.create_gauge(name).set(1, dict(re.findall(r'(\w+)="([^"]*)"', labels)))
    provider.shutdown()  # exports what was set
    missing = {name for name, _, _ in series} - stored_metrics(base)
    return f"{base} holds no sample of {sorted(missing)}" if missing else ""


def evaluate(base: str, expr: str) -> tuple[bool, str]:
    query = urllib.parse.urlencode({"query": expr})
    url = f"{base}/v1/prometheus/api/v1/query?{query}"
    if not url.startswith(("http://", "https://")):
        return False, f"refusing non-HTTP datasource {base!r}"
    try:
        with urllib.request.urlopen(url, timeout=20) as resp:  # noqa: S310 - scheme checked above
            body = json.load(resp)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode(errors="replace")[:200]
        except OSError, http.client.HTTPException:
            detail = ""
        return False, f"HTTP {exc.code} {detail}"
    except (OSError, http.client.HTTPException, ValueError) as exc:  # ValueError: a body that is not JSON
        return False, f"{type(exc).__name__}: {exc}"
    if body.get("status") != "success":
        return False, f"status={body.get('status')} {str(body)[:200]}"
    return True, ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write-samples", action="store_true", help="first fill an empty store with one sample of every series the rules' cases name")
    args = parser.parse_args()

    base = resolve_datasource()
    if not base:
        print("alert-rules-drill: no reachable GreptimeDB (set SJOBOD_GREPTIME_URL or start k3s) — SKIPPED")
        return 2

    rules = alert_rules()
    if not rules:
        print(f"alert-rules-drill: parsed ZERO rules out of {RULES} — the drill would pass vacuously")
        return 1

    if args.write_samples and (problem := write_samples(base)):
        print(f"alert-rules-drill: {problem}")
        return 1

    verdicts = [(name, evaluate(base, expr)) for name, expr in rules]
    failures = [(name, why) for name, (ok, why) in verdicts if not ok]
    print(f"alert-rules-drill: replayed {len(rules)} rules against {base}")
    if failures:
        print(f"  {len(failures)} rule(s) the production engine REFUSES — they can never fire:")
        for name, why in failures:
            print(f"    - {name}: {why}")
        return 1
    print("  all evaluable")
    return 0


if __name__ == "__main__":
    sys.exit(main())

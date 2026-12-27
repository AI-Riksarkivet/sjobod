"""`scripts/alert_rules_drill.py` asks the metrics store to run every alert rule, and fails when it refuses one."""

import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest


_ROOT = Path(__file__).resolve().parents[2]
_REFUSED = json.dumps({"status": "error", "error": 'No field named "sum(prom_rate(x))"'}).encode()
_EVALUATED = json.dumps({"status": "success", "data": {"resultType": "vector", "result": []}}).encode()


class _Store(ThreadingHTTPServer):
    """Refuses the first `refusing` queries and evaluates the rest."""

    refusing = 0
    answered = 0


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        store = self.server
        assert isinstance(store, _Store)
        refused = store.answered < store.refusing
        store.answered += 1
        body = _REFUSED if refused else _EVALUATED
        self.send_response(400 if refused else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the stdlib's parameter name
        return


@pytest.fixture
def store() -> Iterator[_Store]:
    server = _Store(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    thread.join(timeout=10)
    server.server_close()


@pytest.mark.parametrize(
    ("refusing", "exit_code"),
    [
        pytest.param(1, 1, id="one-rule-refused"),
        pytest.param(0, 0, id="every-rule-evaluated"),
    ],
)
def test_the_drill_fails_when_the_store_refuses_a_rule(store: _Store, refusing: int, exit_code: int) -> None:
    store.refusing = refusing
    host, port = store.server_address[:2]

    done = subprocess.run(
        [sys.executable, "scripts/alert_rules_drill.py"],
        cwd=_ROOT,
        env={"PATH": "/usr/bin:/bin", "SJOBOD_GREPTIME_URL": f"http://{host}:{port}"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    refused = [line for line in done.stdout.splitlines() if line.startswith("    - ")]
    assert (done.returncode, len(refused)) == (exit_code, refusing), done.stdout + done.stderr

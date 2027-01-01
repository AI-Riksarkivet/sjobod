"""A catalog that is given the address of the rows pods passes every row door's request on to them whole, and runs none itself.

The rows process here is a real one beside the test's own, on the same root, database and OpenFGA.
"""

import json
import logging
import os
import re
import socket
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from http.client import HTTPResponse
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import pyarrow as pa
import pytest
from opentelemetry.instrumentation.aiohttp_client import AioHttpClientInstrumentor

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream
from tests.ended_traces import ended_spans
from tests.governed_catalog import governed_app
from tests.integration.live_catalog import live_catalog
from tests.live_process import catalog_process
from tests.live_server import serve


_TABLE = "lance_catalog$db$t"
_ARROW = {"Content-Type": ARROW_STREAM_MEDIA_TYPE}
_ROWS = encode_arrow_stream(pa.table({"id": pa.array([1, 2], pa.int64())}))
_PERMIT = {"x-lance-permit": "00000000-0000-4000-8000-000000000009"}

type _Headers = dict[str, str] | list[tuple[str, str]]


#: The launcher and settings the chart starts a service with (`lance.otelEnv`), but every signal written to the process's
#: output and the attributes of both semantic conventions on each span.
_LAUNCHER = (str(Path(sys.executable).with_name("opentelemetry-instrument")),)
_TELEMETRY_TO_OUTPUT = {
    "OTEL_TRACES_EXPORTER": "console",
    "OTEL_METRICS_EXPORTER": "console",
    "OTEL_LOGS_EXPORTER": "console",
    "OTEL_PYTHON_DISABLED_INSTRUMENTATIONS": "fastapi,sqlalchemy,system_metrics",
    "OTEL_SEMCONV_STABILITY_OPT_IN": "http/dup",
}


@contextmanager
def _rows_process(log: Path, *, launcher: Sequence[str] = (), **env: str) -> Generator[str]:
    """A catalog process as the chart runs the rows pods, on the environment the test has set; yields its `host:port`."""
    with catalog_process(log, {**os.environ, "LANCE_BACKGROUND_WORK": "false", **env}, launcher=launcher) as (address, _):
        yield address


def _read_by_a_client(answer: httpx.Response) -> tuple[int, bytes, dict[str, str]]:
    """What a client reads of an answer, without what differs between any two: the time and the trace."""
    body = re.sub(rb'"(?:trace_id|traceId|instance)":"[^"]*"', b"", answer.content)
    return answer.status_code, body, {name: value for name, value in answer.headers.items() if name not in {"date", "traceparent", "x-trace-id"}}


def test_a_request_passed_on_is_answered_and_audited_as_by_the_rows_process(  # noqa: PLR0913 — fixtures
    openfga_store: Any, dex_issuer: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def signed_in(user: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {dex_issuer.mint(user, connector='local', audience='lance-catalog')}"}

    alice, stranger = signed_in("alice"), signed_in("stranger")
    openfga_store.write(("user:dex~alice", "writer", "warehouse:lance_catalog"))
    keyed = {**alice, **_ARROW, "Idempotency-Key": "0190b3c4-5d6e-7f80-9a1b-2c3d4e5f6071"}
    log = tmp_path / "rows.log"
    with governed_app(openfga_store, dex_issuer, tmp_path / "root", monkeypatch) as app, _rows_process(log) as rows:
        monkeypatch.setenv("LANCE_ROWS_ADDRESS", rows)
        from catalog.core.config import get_settings

        get_settings.cache_clear()
        with serve(app) as url, caplog.at_level(logging.INFO, logger="lance.audit"), httpx.Client(timeout=60) as client:

            def ask(at: str, door: str, headers: _Headers, **sent: Any) -> httpx.Response:
                return client.post(f"{at}/v1/table/{_TABLE}/{door}", headers=headers, **sent)

            made = client.post(f"{url}/v1/namespace/lance_catalog$db/create", json={}, headers=alice)
            assert made.status_code == 200, made.text
            created = ask(url, "create", {**alice, **_ARROW}, content=_ROWS)
            assert created.status_code == 200, created.text
            caplog.clear()
            # The insert is resent under its key, so that the rows process answers what it answered the first time.
            asked: list[tuple[str, _Headers, dict[str, Any]]] = [
                ("insert", keyed, {"content": _ROWS}),
                ("query", alice, {"json": {"k": 10, "vector": {}}}),
                ("query", stranger, {"json": {"k": 10, "vector": {}}}),
                ("query", {}, {"json": {"k": 10, "vector": {}}}),
                # httpx ends a URL at a `#`, so each request line is given as it is to be sent.
                ("index/i/stats", alice, {"json": {}, "extensions": {"target": f"/v1/table/{_TABLE}/index/i#/stats".encode()}}),
                ("count_rows", alice, {"json": {}, "extensions": {"target": f"/v1/table/{_TABLE}/count_rows?delimiter=$#.".encode()}}),
                # A header its `Connection` names would be lost on the way, and a permit with it.
                ("count_rows", {**alice, **_PERMIT, "Connection": "X-Lance-Permit"}, {"json": {}}),
                ("count_rows", {**alice, "Connection": "close, authorization"}, {"json": {}}),
                ("count_rows", [*alice.items(), *_PERMIT.items(), *_PERMIT.items()], {"json": {}}),
                ("count_rows", {**alice, "Connection": "Upgrade, HTTP2-Settings", "Upgrade": "h2c", "HTTP2-Settings": "AAMAAABk"}, {"json": {}}),
            ]
            passed_on = [_read_by_a_client(ask(url, door, headers, **sent)) for door, headers, sent in asked]
            before = log.read_text()
            direct = [_read_by_a_client(ask(f"http://{rows}", door, headers, **sent)) for door, headers, sent in asked]
            counted = ask(url, "count_rows", alice, json={}).text
            # aiohttp would send a value that is not UTF-8 as an empty one.
            unsendable = client.post(f"{url}/v1/table/{_TABLE}/count_rows", headers=[(b"x-note", b"\xff")], json={})

    assert (unsendable.status_code, unsendable.json()["code"], "x-note" in unsendable.json()["detail"]) == (400, 13, True)
    assert [status for status, _, _ in passed_on] == [200, 200, 403, 401, 404, 400, 400, 400, 400, 200]
    assert passed_on == direct
    assert counted == "4"
    audited = [line for line in before.splitlines() if "lance.audit" in line and "'insert'" in line]
    assert len(audited) == 1, before[-3000:]
    assert "dex~alice" in audited[0]
    assert [record.getMessage() for record in caplog.records if record.name == "lance.audit"] == []


def test_no_value_of_a_query_is_in_what_either_process_says_of_a_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The names stay, so that an operator sees which filter was sent."""
    root = {"LANCE_REST_IMPL": "dir", "LANCE_REST_ROOT": str(tmp_path / "root"), "LANCE_S3_ACCESS_KEY_ID": "test", "LANCE_S3_SECRET_ACCESS_KEY": "test"}
    open_doors = {"SJOBOD_OIDC_ENABLED": "false", "SJOBOD_FGA_ENABLED": "false"}
    log = tmp_path / "rows.log"
    people = encode_arrow_stream(pa.table({"id": pa.array([1, 2], pa.int64()), "name": ["Ada", "Bo"]}))
    merge = {"on": "id", "when_matched_update_all": "true"}
    filters = ["target.name = 'Margit Ek'", "target.id = CAST('Margit Ek' AS BIGINT)"]
    queries = [
        *(urlencode({**merge, "when_matched_update_all_filt": sql}) for sql in filters),
        urlencode({**merge, "unknown": "Margit&Ek=Margit"}) + "&Margit",
    ]
    AioHttpClientInstrumentor().instrument()
    try:
        with (
            _rows_process(log, launcher=_LAUNCHER, **root, **open_doors, **_TELEMETRY_TO_OUTPUT) as rows,
            live_catalog(tmp_path / "root", monkeypatch, LANCE_ROWS_ADDRESS=rows) as url,
            httpx.Client(base_url=url, timeout=60) as client,
            ended_spans() as front,
            caplog.at_level(logging.INFO),
        ):
            client.post("/v1/namespace/lance_catalog$db/create", json={}).raise_for_status()
            client.post(f"/v1/table/{_TABLE}/create", headers=_ARROW, content=people).raise_for_status()
            answers = [client.post(f"/v1/table/{_TABLE}/merge_insert?{query}", headers=_ARROW, content=people) for query in queries]
    finally:
        AioHttpClientInstrumentor().uninstrument()

    assert [answer.status_code for answer in answers] == [200, 400, 400], [answer.text for answer in answers]
    spans = [json.loads(span.to_json()) for span in front.get_finished_spans()]
    assert [span for span in spans if "Margit" in json.dumps(span)] == []
    assert [line for line in log.read_text().splitlines() if "Margit" in line] == []
    assert "Margit" not in str([vars(record) for record in caplog.records])
    relayed = [span["attributes"] for span in spans if span["kind"] == "SpanKind.CLIENT" and "merge_insert" in json.dumps(span)]
    kept = ["on=REDACTED&when_matched_update_all=REDACTED&" + end for end in ("when_matched_update_all_filt=REDACTED", "unknown=REDACTED&REDACTED")]
    assert ["".join(str(value).partition("?")[2] for value in attributes.values()) for attributes in relayed] == [kept[0], kept[0], kept[1]]
    assert [log.read_text().count(f'"url.query": "{query}"') for query in kept] == [2, 1]
    served = [
        (span["attributes"]["http.route"], span["attributes"]["http.status_code"]) for span in spans if span["name"] == "POST /v1/table/{id}/merge_insert"
    ]
    assert served == [("/v1/table/{id}/merge_insert", status) for status in (200, 400, 400)]


@pytest.mark.parametrize(
    ("expects", "sent"),
    [
        pytest.param(b"", 0, id="only-the-headers-sent"),
        pytest.param(b"", 65_536, id="part-of-the-body-sent"),
        pytest.param(b"expect: 100-continue\r\n", 0, id="waiting-to-be-told-to-send"),
    ],
)
def test_a_refusal_before_the_body_is_read_reaches_a_caller_still_sending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expects: bytes, sent: int) -> None:
    root = {"LANCE_REST_IMPL": "dir", "LANCE_REST_ROOT": str(tmp_path), "LANCE_S3_ACCESS_KEY_ID": "test", "LANCE_S3_SECRET_ACCESS_KEY": "test"}
    head = f"POST /v1/table/{_TABLE}/insert HTTP/1.1\r\nhost: x\r\ncontent-type: {ARROW_STREAM_MEDIA_TYPE}\r\ncontent-length: 33554432\r\n".encode()
    # Only the rows process holds a body to 1 MiB. Its process takes the settings of the test's own beside that.
    with (
        _rows_process(tmp_path / "rows.log", **root, SJOBOD_OIDC_ENABLED="false", SJOBOD_FGA_ENABLED="false", LANCE_MAX_BODY_BYTES="1048576") as rows,
        live_catalog(tmp_path, monkeypatch, LANCE_ROWS_ADDRESS=rows) as url,
        socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=2) as caller,
    ):
        caller.sendall(head + expects + b"\r\n" + b"x" * sent)
        answer = HTTPResponse(caller)
        try:
            answer.begin()
            answered = (answer.status, json.loads(answer.read())["status"])
        except TimeoutError:
            answered = None

    assert answered == (413, 413)

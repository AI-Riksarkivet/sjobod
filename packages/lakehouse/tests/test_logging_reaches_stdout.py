"""What a lakehouse process writes to stdout, and at which level.

The tests read the line the installed handler writes. A handler of their own on the root logger would receive the record
even if the setup had installed none.
"""

import io
import logging
import re
from collections.abc import Iterator, Sequence
from pathlib import Path

import lance
import pyarrow as pa
import pytest
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor

from lakehouse.governed.audit import AUDIT_LOGGER, configure_audit
from lakehouse.process.log_handler import said as told
from lakehouse.process.log_handler import setup_logging


#: The loggers these tests move: the root, the lakehouse's own packages, the audit trail's and a third-party library's.
_TOUCHED = ("", "catalog", "maintenance", "lakehouse", AUDIT_LOGGER, "botocore")
_TIMESTAMP = re.compile(r"^\d\S+ \S+ ")


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    """Puts the loggers back, pytest's own handlers on the root among them."""
    saved = {name: (list(logging.getLogger(name).handlers), logging.getLogger(name).level) for name in _TOUCHED}
    yield
    for name, (handlers, level) in saved.items():
        logging.getLogger(name).handlers, logging.getLogger(name).level = handlers, level


def _stdout_after(
    record: tuple[str, int],
    *,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception | None = None,
    fields: dict[str, object] | None = None,
    beside: Sequence[logging.Handler] = (),
) -> list[str]:
    """The lines `record` (logger name, level) writes after the setup, without timestamps and padding.

    `beside` are the handlers the root logger has before it.
    """
    stream = io.StringIO()
    monkeypatch.setattr("sys.stdout", stream)
    logging.getLogger().handlers = list(beside)

    setup_logging()

    name, level = record
    logging.getLogger(name).log(level, "canary", exc_info=error, extra=fields)
    for handler in logging.getLogger().handlers:
        handler.flush()
    return [" ".join(_TIMESTAMP.sub("", line).split()) for line in stream.getvalue().splitlines()]


def _caused_by(error: Exception, cause: Exception) -> Exception:
    error.__cause__ = cause
    return error


#: The line that stands between an error and its cause in a traceback.
_CAUSED = "The above exception was the direct cause of the following exception:"
_LANCE = "LanceError(IO): Cannot cast string 'O'Hara' to value of Int64, /rust/lance/src/scanner.rs:10:5"
_LANCE_SAID = "LanceError(IO): Cannot cast string 'REDACTED' to value of Int64, /rust/lance/src/scanner.rs:10:5"
_ASKED = "no answer, url='http://rows:8000/v1/t/query?filter=name+=+'O'Hara'"


#: A logger and the fields of its record.
type _Record = tuple[str, dict[str, object]]
_RELAYED: _Record = ("catalog.api.events_relay", {"source": "fga:tuples", "tries": 2})
#: Names that read as a path with a query and as a Lance error with a quote.
_AUDITED: _Record = (AUDIT_LOGGER, {"audit.resource": "table:a/b?c", "audit.table": "x.rs:1 'y'"})


@pytest.mark.parametrize(
    ("record", "error", "said"),
    [
        pytest.param(_AUDITED, None, [], id="an-audit-record-goes-out-as-written"),
        pytest.param(_RELAYED, ValueError("no route to 'host'"), ["ValueError: no route to 'host'"], id="an-error-of-ours-is-written-whole"),
        pytest.param(_RELAYED, OSError(_LANCE), [f"OSError: {_LANCE_SAID}"], id="a-lance-error-loses-what-it-quotes"),
        pytest.param(
            _RELAYED,
            OSError(r'Execution { message: "got \"O\'Hara\"", status: 429, location: Location { file: "/rust/io.rs", line: 9 } }'),
            ["OSError: Execution { message: REDACTED, status: 429, location: Location { file: REDACTED, line: 9 } }"],
            id="a-lance-error-written-as-its-structure",
        ),
        pytest.param(
            _RELAYED, pa.ArrowInvalid("Failed to parse string: 'O'Hara'"), ["pyarrow.lib.ArrowInvalid: Failed to parse string: 'REDACTED'"], id="an-arrow-error"
        ),
        pytest.param(
            _RELAYED,
            _caused_by(RuntimeError(f"the read failed: {_LANCE}"), OSError(_LANCE)),
            [f"OSError: {_LANCE_SAID}", "", _CAUSED, "", f"RuntimeError: the read failed: {_LANCE_SAID}"],
            id="an-error-and-its-cause",
        ),
        pytest.param(_RELAYED, ConnectionError(_ASKED), ["ConnectionError: no answer, url='http://rows:8000/v1/t/query?REDACTED"], id="a-url-loses-its-query"),
        pytest.param(
            _RELAYED,
            ExceptionGroup("two", [OSError(f"{_LANCE}\nmore"), ValueError("x")]),
            ["ExceptionGroup: two (2 sub-exceptions)", "ValueError: x", f"OSError: {_LANCE_SAID}", "more"],
            id="a-group-whose-member-has-two-lines",
        ),
    ],
)
def test_a_service_module_record_reaches_stdout_and_the_export_with_its_fields_before_its_exception_and_no_value_a_request_sent(
    record: _Record, error: Exception | None, said: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SJOBOD_LOG_LEVEL", raising=False)
    configure_audit(enabled=True)
    exported, provider = InMemoryLogRecordExporter(), LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exported))
    logger, fields = record

    lines = _stdout_after(
        (logger, logging.INFO),
        monkeypatch=monkeypatch,
        error=error,
        fields={**fields, "reason": error and told(error)},
        beside=[LoggingHandler(logger_provider=provider)],
    )

    written = " ".join(f"{name}={value!r}" for name, value in fields.items())
    assert lines[0].startswith(f"INFO {logger} [-] — canary {written} reason=")
    assert lines[1:] == said
    (sent,) = exported.get_finished_logs()
    attributes = dict(sent.log_record.attributes or {})
    assert fields.items() <= attributes.items()
    assert attributes.get("exception.type") == (error and type(error).__name__)
    assert [line.strip() for line in str(attributes.get("exception.stacktrace", "")).splitlines()] == said
    assert "Hara" not in f"{lines} {attributes}"


def test_an_error_pyarrow_raised_as_a_builtin_keeps_its_type_and_place_and_no_bare_number(monkeypatch: pytest.MonkeyPatch) -> None:
    held = pa.array([19800101123001], pa.int64()).cast(pa.time64("ns"))
    with pytest.raises(ValueError, match="Nanosecond") as raised:
        held.to_pylist()

    lines = _stdout_after(("catalog.api", logging.INFO), monkeypatch=monkeypatch, error=raised.value, fields={"reason": told(raised.value)})

    assert "19800101123001" not in " ".join(lines)
    assert lines[-1].startswith("ValueError: Nanosecond resolution temporal type REDACTED is not safely convertible")
    assert any(line.startswith('File "pyarrow/scalar.pxi", line ') for line in lines)


def test_a_failed_scan_is_written_with_the_tables_file_and_the_source_line_and_without_a_path_a_row_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tmp_path / "1980/01/01/ohara.tif"
    link.parent.mkdir(parents=True)
    link.write_bytes(b"page")
    rows = pa.table([lance.blob_array([link.as_uri()])], schema=pa.schema([lance.blob_field("scan")]))
    table = lance.write_dataset(rows, tmp_path / "1f0e/pages", data_storage_version="2.2", allow_external_blob_outside_bases=True)
    [data_file] = (tmp_path / "1f0e/pages/data").glob("*.lance")
    scan = table.scanner(blob_handling="all_binary")

    def logged() -> str:
        with pytest.raises(pa.ArrowInvalid) as raised:
            scan.to_table()
        return _stdout_after(("catalog.api", logging.INFO), monkeypatch=monkeypatch, error=raised.value)[-1]

    link.unlink()
    of_the_link = logged()
    data_file.write_bytes(b"cut short")
    of_a_short_file = logged()
    data_file.unlink()
    of_a_missing_file = logged()

    assert re.fullmatch(r"pyarrow\.lib\.ArrowInvalid: External error: Not found: REDACTED, /\S+/object_store\.rs:\d+:\d+", of_the_link)
    assert re.search(rf" for object '{str(data_file)[1:]}' of size REDACTED bytes, /rustc/\S+\.rs:\d+:\d+$", of_a_short_file)
    assert re.search(rf"Generic N/A error: Not found: {data_file}, /rustc/\S+\.rs:\d+:\d+, /rustc/\S+\.rs:\d+:\d+$", of_a_missing_file)


def test_a_value_inside_a_list_or_a_mapping_is_left_out_and_the_callers_own_stays_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    failed: list[object] = [(_LANCE, 2), {"why": OSError(_LANCE)}]
    said = [(_LANCE_SAID, 2), {"why": _LANCE_SAID}]

    [line] = _stdout_after(("catalog.api", logging.INFO), monkeypatch=monkeypatch, fields={"failed": failed})
    [handler] = logging.getLogger().handlers
    formatted = handler.filter(logging.LogRecord("catalog.api", logging.INFO, "", 0, "canary %(failed)s", ({"failed": failed},), None))

    assert line == f"INFO catalog.api [-] — canary failed={said!r}"
    assert isinstance(formatted, logging.LogRecord)
    assert formatted.getMessage() == f"canary {said!r}"
    assert failed[0] == (_LANCE, 2)


@pytest.mark.parametrize(
    ("setting", "record", "lines"),
    [
        pytest.param("WARNING", ("catalog.api", logging.INFO), [], id="warning-quiets-the-lakehouse-info"),
        pytest.param("WARNING", ("catalog.api", logging.WARNING), ["WARNING catalog.api [-] — canary"], id="warning-keeps-a-warning"),
        pytest.param("debug", ("lakehouse.storage", logging.DEBUG), ["DEBUG lakehouse.storage [-] — canary"], id="debug-opens-the-lakehouse-debug"),
        pytest.param("DEBUG", ("botocore.endpoint", logging.DEBUG), [], id="debug-leaves-a-library-at-info"),
    ],
)
def test_the_lakehouse_loggers_follow_the_level_whatever_an_import_left(
    setting: str, record: tuple[str, int], lines: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A library stays at INFO under `DEBUG`, because botocore's DEBUG writes each request's headers, a session token among
    them."""
    monkeypatch.setenv("SJOBOD_LOG_LEVEL", setting)
    for name in ("catalog", "maintenance", "lakehouse"):
        logging.getLogger(name).setLevel(logging.INFO)

    assert _stdout_after(record, monkeypatch=monkeypatch) == lines


def test_a_level_that_names_no_level_stops_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SJOBOD_LOG_LEVEL", "VERBOSE")

    with pytest.raises(ValueError, match=r"SJOBOD_LOG_LEVEL\n  Input should be 'DEBUG', 'INFO', 'WARNING', 'ERROR' or 'CRITICAL'"):
        setup_logging()


def test_setup_is_idempotent_so_repeated_app_builds_do_not_duplicate_lines() -> None:
    setup_logging()
    first = len(logging.getLogger().handlers)
    setup_logging()
    setup_logging()

    assert len(logging.getLogger().handlers) == first, "handlers accumulated — each log line would be emitted N times"

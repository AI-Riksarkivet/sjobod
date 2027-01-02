"""The process's logs: one level, from `SJOBOD_LOG_LEVEL`, and one handler that writes every record to stdout.

Call `setup_logging` before anything else in a process.
"""

import copy
import logging
import sys
from collections.abc import Mapping
from typing import Final, Literal, override

from opentelemetry.instrumentation.logging.handler import LoggingHandler
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from lakehouse.process.correlation import CorrelationFilter
from lakehouse.process.query_values import message_without_values, traceback_without_values, without_values


#: The audit trail's logger: one fixed name, so the platform can route and keep the trail apart from the operational logs.
AUDIT_LOGGER: Final = "lance.audit"
#: The packages whose loggers follow the level. Never add a client's.
_LAKEHOUSE_LOGGERS: Final = ("catalog", "maintenance", "lakehouse")
#: The loggers uvicorn (0.58.0) writes through handlers of its own: a line for each request, and a failure no handler took.
_LOGGERS_OF_UVICORN: Final = ("uvicorn.access", "uvicorn.error")
_HANDLER_NAME: Final = "sjobod-stdout"
#: The most characters of an id or an error one log line carries.
_MAX_LOGGED_CHARS: Final = 300
_FORMAT: Final = "%(asctime)s %(levelname)-7s %(name)s [%(trace_id)s] — %(message)s"

# The fields a record carries that its caller did not pass: the ones the standard library sets, read off a real record; the
# trace id's; the four `LoggingInstrumentor` adds; and uvicorn's coloured copy of the message.
_AMBIENT_RECORD_FIELDS: Final = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "asctime",
    "message",
    "trace_id",
    "otelTraceID",
    "otelSpanID",
    "otelServiceName",
    "otelTraceSampled",
    "color_message",
    "exception.type",
    "exception.message",
    "exception.stacktrace",
}


class _ValuesLeftOut(logging.Filter):
    """Hands on a copy of a record with no value of a query string and no text a Lance or Arrow error quotes.

    The failure a record carries becomes text here, because OpenTelemetry's handler reads the exception itself and not what
    a formatter makes of it. Only the handlers that write a record out have this filter; another reader keeps the failure.

    An audit record passes unchanged: it is evidence, and two names cleaned could read as one. Who writes one cleans the
    text of an error or an expression it holds.
    """

    @override
    def filter(self, record: logging.LogRecord) -> logging.LogRecord:
        if record.name == AUDIT_LOGGER:
            return record
        written = copy.copy(record)
        for name, value in vars(record).items():
            if name not in _AMBIENT_RECORD_FIELDS:
                setattr(written, name, _cleaned(value))
        written.msg = without_values(record.msg) if isinstance(record.msg, str) else record.msg
        # In their places, since uvicorn's access line is made of them one by one.
        if isinstance(record.args, tuple):
            written.args = tuple(_cleaned(each) for each in record.args)
        elif record.args is not None:
            written.args = {name: _cleaned(value) for name, value in record.args.items()}
        failure = record.exc_info[1] if record.exc_info else None
        if failure is not None:
            written.exc_info = None
            written.exc_text = traceback_without_values(failure)
            vars(written).update(
                {
                    "exception.type": type(failure).__name__,
                    "exception.message": message_without_values(failure),
                    "exception.stacktrace": written.exc_text,
                }
            )
        return written


def _cleaned(value: object) -> object:
    """`value` with each text and error in it cleaned, in a new list, tuple or mapping where it is one."""
    match value:
        case str():
            return without_values(value)
        case BaseException():
            return message_without_values(value)
        case Mapping():
            return {name: _cleaned(each) for name, each in value.items()}
        case list():
            return [_cleaned(each) for each in value]
        case tuple():
            return tuple(_cleaned(each) for each in value)
        case _:
            return value


_VALUES_LEFT_OUT: Final = _ValuesLeftOut()


def bounded(text: str) -> str:
    """`text` cut to the length one log line carries."""
    return text if len(text) <= _MAX_LOGGED_CHARS else f"{text[:_MAX_LOGGED_CHARS]}..."


def said(failure: BaseException) -> str:
    """`failure` for a log line, led by its type because a bare `TimeoutError()` has no text, and with no value it quotes."""
    return bounded(f"{type(failure).__name__}: {message_without_values(failure)}")


class LogSettings(BaseSettings):
    """The process's log level."""

    model_config = SettingsConfigDict(extra="ignore", frozen=True)

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(default="INFO", alias="SJOBOD_LOG_LEVEL")

    @field_validator("level", mode="before")
    @classmethod
    def _any_case(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value


class DiagnosticFormatter(logging.Formatter):
    """Write the fields a caller passed in `extra=` after the message, whole and as their `repr`.

    An exception's text may hold spaces and line breaks, which unquoted would read as another field or another record. Pass a
    secret's name in `extra=`, never its value.
    """

    @override
    def formatMessage(self, record: logging.LogRecord) -> str:
        line = super().formatMessage(record)
        diagnostics = " ".join(f"{name}={value!r}" for name, value in vars(record).items() if name not in _AMBIENT_RECORD_FIELDS)
        return f"{line} {diagnostics}" if diagnostics else line


def setup_logging() -> None:
    """Set the process's log level, attach the stdout handler to the root logger and clean what every handler writes out.

    Safe to call again.

    The root's own level never goes below INFO, so `DEBUG` opens only the lakehouse's loggers: a library's DEBUG may write a
    credential, as botocore's writes request headers. httpx writes a line per call at INFO, which each health read would
    repeat, so it never goes below WARNING.

    Raises:
        pydantic.ValidationError: `SJOBOD_LOG_LEVEL` names no level.
    """
    level = logging.getLevelNamesMapping()[LogSettings().level]
    for name in _LAKEHOUSE_LOGGERS:
        logging.getLogger(name).setLevel(level)
    logging.getLogger("httpx").setLevel(max(level, logging.WARNING))
    root = logging.getLogger()
    root.setLevel(max(level, logging.INFO))
    if not any(h.get_name() == _HANDLER_NAME for h in root.handlers):
        root.addHandler(_stdout_handler())
    for name in _LOGGERS_OF_UVICORN:
        logging.getLogger(name).addFilter(_VALUES_LEFT_OUT)
    for handler in root.handlers:
        if isinstance(handler, LoggingHandler):
            handler.addFilter(_VALUES_LEFT_OUT)


def _stdout_handler() -> logging.Handler:
    handler = logging.StreamHandler(sys.stdout)
    handler.set_name(_HANDLER_NAME)
    handler.addFilter(CorrelationFilter())
    handler.addFilter(_VALUES_LEFT_OUT)
    handler.setFormatter(DiagnosticFormatter(_FORMAT))
    return handler


__all__ = ["AUDIT_LOGGER", "DiagnosticFormatter", "LogSettings", "bounded", "said", "setup_logging"]

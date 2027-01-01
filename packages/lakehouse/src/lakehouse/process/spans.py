"""What a span of a lakehouse process says: how one of its own failed, and nothing of a value a request carried."""

from typing import Final, override
from weakref import WeakSet

from opentelemetry.sdk.trace import Span as SdkSpan
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.trace import Span, SpanKind, Status, StatusCode

from lakehouse.process.query_values import REDACTED, query_names, url_names


__all__ = ["keep_values_out", "mark_failed"]


#: The attributes that hold a URL, by the current HTTP semantic conventions and by the ones before them.
_URLS: Final = ("url.full", "http.url", "http.target")
#: What is kept of an exception an instrumentation records on a span. The log record of the failure holds its traceback.
_KEPT_OF_AN_EXCEPTION: Final = frozenset({"exception.type", "exception.escaped"})
_CLEANED: Final[WeakSet[TracerProvider]] = WeakSet()


def mark_failed(span: Span, error: type[BaseException]) -> None:
    """Fail `span` with the error's class alone: an error's text may quote a value, and a span leaves the process."""
    span.set_status(StatusCode.ERROR, error.__name__)
    span.set_attribute("error.type", error.__name__)


def keep_values_out(provider: TracerProvider) -> None:
    """Keep the values of a query string and the text of an error out of every span of `provider`; safe to call again.

    The instrumentations (0.67b2) leave out the parameters on a fixed list of their own, and urllib3's leaves out none.
    """
    if provider not in _CLEANED:
        _CLEANED.add(provider)
        provider.add_span_processor(_ValuesLeftOut())


class _ValuesLeftOut(SpanProcessor):
    """Cleans each span as it ends, before any processor exports it, so that no instrumentation has to be known here."""

    @override
    def _on_ending(self, span: SdkSpan) -> None:
        attributes = span.attributes or {}
        if isinstance(query := attributes.get("url.query"), str):
            span.set_attribute("url.query", query_names(query))
        for name in _URLS:
            if isinstance(url := attributes.get(name), str):
                span.set_attribute(name, _served_url(url) if span.kind is SpanKind.SERVER else url_names(url))
        for event in span.events:
            if event.name == "exception":
                kept = {name: value for name, value in (event.attributes or {}).items() if name in _KEPT_OF_AN_EXCEPTION}
                event._attributes = kept  # noqa: SLF001 — the SDK (1.46.2) offers no way to change a recorded event
        if description := span.status.description:
            # An instrumentation writes `<class>: <text>`. `set_status` keeps the first description of a failed span.
            span._status = Status(span.status.status_code, description.partition(":")[0])  # noqa: SLF001


def _served_url(url: str) -> str:
    """A server span's URL with its query replaced whole: it was decoded, so an `&` in it may stand inside a value."""
    address, mark, query = url.partition("?")
    return f"{address}?{REDACTED}" if mark and query else url

"""Calls an operation on the native `LanceNamespace` backend, each in a trace span of its own."""

from collections.abc import Iterator
from typing import Any

from lance_namespace import InvalidInputError, LanceNamespace, UnsupportedOperationError
from opentelemetry import trace

from catalog.core.lance_refusals import refuses_the_query
from lakehouse.problems.ns_errors import answers_as_fault, as_unsupported_if_stub
from lakehouse.process.spans import mark_failed


#: `DirectoryNamespace` takes these requests as a dict, and raises a `TypeError` on the model its other methods take.
_DICT_REQUEST_METHODS = frozenset({"describe_table_version", "create_table_version"})

#: The methods that raise a caller's mistake in a query as an `InternalError` or a bare `RuntimeError` (pylance 15.0.0),
#: which their doors answer as a 4xx.
_QUERY_METHODS = frozenset({"query_table", "explain_table_query_plan", "analyze_table_query_plan"})


def _as_dict(arg: object) -> object:
    """A pydantic model as a plain dict; anything else unchanged."""
    dump = getattr(arg, "model_dump", None)
    return dump() if callable(dump) else arg


def _numbers_past_32_bits(value: object, *, at: str = "") -> Iterator[str]:
    """Each whole number in `value`, a request or a part of one, that a signed 32-bit integer cannot hold, with its field."""
    held = _as_dict(value)
    if isinstance(held, dict):
        for name, inside in held.items():
            yield from _numbers_past_32_bits(inside, at=f"{at}.{name}" if at else str(name))
    elif isinstance(held, list):
        for item in held:
            yield from _numbers_past_32_bits(item, at=at)
    elif isinstance(held, int) and not -(2**31) <= held < 2**31:
        yield f"{at} = {held}"


tracer = trace.get_tracer(__name__)


def call(ns: LanceNamespace, method_name: str, *args: object) -> Any:  # noqa: ANN401 — the answer's model follows from the method's name
    """The backend's answer to `method_name`.

    Raises:
        UnsupportedOperationError: The backend lacks the method, or only stubs it (406).
        InvalidInputError: The request holds a number the backend's 32-bit fields cannot carry (400).
    """
    method = getattr(ns, method_name, None)
    if method is None:
        raise UnsupportedOperationError(f"Not supported: {method_name}")
    if method_name in _DICT_REQUEST_METHODS:
        args = tuple(_as_dict(a) for a in args)
    # Lance reaches the store from native code no Python instrumentation sees, so this span is the only trace of its time.
    # Its error's text may quote the caller's expression, so the span carries the class alone.
    with tracer.start_as_current_span(f"catalog.{method_name}", record_exception=False, set_status_on_exception=False) as span:
        span.set_attribute("lance.catalog.operation", method_name)
        try:
            return method(*args)
        except OverflowError as exc:
            # The backend does not say which of its fields it could not fill (pylance 15.0.0).
            past = ", ".join(found for arg in args for found in _numbers_past_32_bits(arg))
            raise InvalidInputError(f"Lance takes whole numbers from -2147483648 to 2147483647 here, and the request holds {past}") from exc
        except Exception as exc:
            translated = as_unsupported_if_stub(exc)
            if answers_as_fault(translated) and not (method_name in _QUERY_METHODS and refuses_the_query(translated)):
                mark_failed(span, type(translated))
            if translated is exc:
                raise
            raise translated from exc

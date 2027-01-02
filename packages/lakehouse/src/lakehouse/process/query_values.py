"""What telemetry keeps of a query string and of an error that quotes one: the names, never a value.

A value may be a person's: a door's filter holds a row's values, and another parameter a principal. An erasure reaches neither
a trace nor a log.
"""

import re
import traceback
from typing import Final


#: What stands for a value, as the OpenTelemetry instrumentations write the ones they leave out.
REDACTED: Final = "REDACTED"
_WORD: Final = re.compile(r"\S+")
#: The source line the Lance client ends each of its errors with. DataFusion's, which quote the expression, arrive in them.
_LANCE_SOURCE_LINE: Final = re.compile(r"\.rs:\d+")
#: The same line in an error written out as its Rust structure, and one text in such a structure, its own quotes escaped.
_LANCE_STRUCTURE_LINE: Final = re.compile(r'\.rs\\*", line: \d+')
_STRUCTURE_TEXT: Final = re.compile(r'"(?:[^"\\]|\\.)*"', re.DOTALL)
#: A number, a date or a time, but not the digits of a name such as `int64`.
_BARE_NUMBER: Final = re.compile(r"(?<!\w)\d(?:[\w.:+-]*\w)?")


def query_names(query: str) -> str:
    """`query` with each value replaced; a part with no `=` may be the rest of a value, so it is replaced whole."""
    parts = (part.partition("=") for part in query.split("&"))
    return "&".join(f"{name}={REDACTED}" if equals else REDACTED for name, equals, _ in parts)


def url_names(url: str) -> str:
    """`url` with each value of its query replaced."""
    address, mark, query = url.partition("?")
    return f"{address}?{query_names(query)}" if mark and query else url


def without_values(text: str) -> str:
    """`text` with the query of each URL or path in it replaced, and, in an error of Lance's, what it quotes."""
    if "?" in text:
        text = _WORD.sub(_without_its_query, text)
    if _LANCE_STRUCTURE_LINE.search(text):  # its parts outside the quotes say which status the store answered
        return _STRUCTURE_TEXT.sub(REDACTED, text)
    return _without_what_it_quotes(text) if _LANCE_SOURCE_LINE.search(text) else text


def failure_without_values(failure: BaseException) -> str:
    """`failure` as the last lines of its traceback say it, its notes included, cleaned as `without_values` cleans.

    An error pyarrow raised also loses what it quotes and its bare numbers: either may be a value of a row.
    """
    text = without_values("".join(traceback.format_exception_only(failure)).strip())
    return _BARE_NUMBER.sub(REDACTED, _without_what_it_quotes(text)) if _is_pyarrows(failure) else text


def message_without_values(failure: BaseException) -> str:
    """`failure_without_values` without the type that leads it; empty for an error with no text."""
    return failure_without_values(failure).partition(": ")[2]


def traceback_without_values(failure: BaseException) -> str:
    """The traceback of `failure` and of what caused it, each error cleaned as `failure_without_values` cleans."""
    told = {"".join(traceback.format_exception_only(each)).strip(): failure_without_values(each) for each in _printed_with(failure)}
    text = "".join(traceback.format_exception(failure)).rstrip()
    # The longest first, because an error's text often ends with its cause's.
    for raw in sorted((raw for raw, clean in told.items() if raw != clean), key=len, reverse=True):
        if raw not in text:  # a group indents each line of its members
            return "\n".join(told.values())
        text = text.replace(raw, told[raw])
    return text


def _is_pyarrows(failure: BaseException) -> bool:
    """Whether `failure` is of a class of pyarrow's, or was raised in its code, which raises builtin errors too."""
    modules, raised = [type(failure).__module__], failure.__traceback__
    while raised is not None and raised.tb_next is not None:
        raised = raised.tb_next
    if raised is not None:
        modules.append(str(raised.tb_frame.f_globals.get("__name__")))
    return any(module.partition(".")[0] == "pyarrow" for module in modules)


def _without_its_query(word: re.Match[str]) -> str:
    address, _, query = word[0].partition("?")
    return f"{address}?{REDACTED}" if query and "/" in address else word[0]


def _without_what_it_quotes(text: str) -> str:
    """`text` without what stands from its first quote to its last: a value may hold a quote, so no pair can be trusted."""
    first = min((at for quote in "'\"" if (at := text.find(quote)) >= 0), default=-1)
    if first < 0:
        return text
    last = max(text.rfind("'"), text.rfind('"'))
    return text[: first + 1] + REDACTED + (text[last:] if last > first else "")


def _printed_with(failure: BaseException) -> list[BaseException]:
    """`failure` and every error its traceback prints with it."""
    found: list[BaseException] = []
    waiting = [failure]
    while waiting:
        error = waiting.pop()
        if any(error is seen for seen in found):
            continue
        found.append(error)
        if error.__cause__ is not None:
            waiting.append(error.__cause__)
        elif error.__context__ is not None and not error.__suppress_context__:
            waiting.append(error.__context__)
        if isinstance(error, BaseExceptionGroup):
            waiting.extend(error.exceptions)
    return found

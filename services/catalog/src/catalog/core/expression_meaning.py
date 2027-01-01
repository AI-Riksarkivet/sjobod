"""Refuses a caller's SQL that Lance runs as something else than it says, without an error (pylance 15.0.0).

Such a filter deletes the wrong rows, or reports a person erased whose row is still there. The first Lance release that
holds the fixes is expected to be v17.0.0 (they are in v17.0.0-beta.6), and this module goes with the upgrade to it. Two
refusals stay, since that beta too leaves the words out: `_TYPE_ALONE` and `_ARGUMENTS_ALONE`.

Beside a decimal, a small float, a small integer or a time, Lance reads some literals wrong, in more spellings than can be
listed. So the type of the column decides: there only the shapes measured to be right are let through, `column = literal`
under AND, OR and NOT first among them. Beside a column of another type every literal passes.
What is still misread is listed in `docs/API.md`.
"""

import functools
import itertools
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from decimal import Decimal, localcontext
from typing import Final

import lance
import numpy as np
import pyarrow as pa
from lance_namespace import InvalidInputError

from catalog.core.arrow_fields import children, fields_within, storage_type
from catalog.core.expression_bounds import LAMBDA_CALLS, QUOTED_PREDICATE_CALLS, Token, lone_literal_or_column, read_tokens
from lakehouse.process.supervision import is_panic


__all__ = ["merge_schema", "misses_cast_values", "refuse_misread_expressions"]


_NOT_WHOLE: Final = (
    "is not one whole expression: Lance runs the part it can read and ignores the rest. Join conditions with AND or OR, and close each bracket and quote once"
)
_DISTINCT: Final = "holds IS DISTINCT FROM before an AND or OR, which Lance reads as part of the value compared with: put `a IS DISTINCT FROM b` in brackets"
_TWO_LISTS: Final = (
    "tests one column against two lists of values, with IN, = or !=, in a way Lance gets wrong for null: "
    "write one list of the values that stand in both, without NULL, or `IS NOT NULL` where none does"
)
_FLOAT_LIST: Final = (
    "tests a float32 field of a struct, or of a merge's target or source, against an IN list, which misses its rows: write `{0} = .. OR {0} = ..`"
)
_FINER_TIME: Final = (
    "compares a time with a literal finer than the column's unit, which Lance cuts off: write the literal in whole units, with > or < where it lay between two"
)
_FRACTION: Final = (
    "puts a fraction, or a text with digits, beside a decimal or float32 value in more than a plain comparison, where Lance reads it as another number: "
    "compare the column itself with the number, or write the number as `CAST('8.55' AS DECIMAL(10, 2))`"
)
_NULLIF: Final = "calls nullif(.., 0) on a float, which leaves -0.0 as it is in Lance: compare the column itself with 0"
_CAST: Final = "compares a cast to a narrower type, and Lance drops the cast: compare `trunc(..)`, or the column itself with a range"
_ZONE: Final = (
    "puts a date, a computed time or a text with digits beside a column whose time zone is not UTC, and Lance shifts it: "
    "compare the column itself with `TIMESTAMP '..'`, outside any function"
)
_ARITHMETIC: Final = "puts arithmetic between numbers beside a small integer column, which overflows in the column's type: write its result"
_JSON_OR: Final = "holds a JSON path filter with ||, which Lance gets wrong: write one call for each condition and join them with OR"
_TYPE_ALONE: Final = (
    "casts to a type with a length, a size, ARRAY or a FORMAT, which Lance leaves out: name the type without a length, ARRAY or a FORMAT "
    "(DOUBLE for FLOAT(53)), and cut or format the value with a function, such as `left(..)` or `date_part(..)`"
)
_ARGUMENTS_ALONE: Final = (
    "writes more in or after a call than Lance reads: give a function only its arguments, "
    "without DISTINCT, ORDER BY, OVER, WITHIN GROUP, IGNORE NULLS or a second pair of brackets"
)
_UNPLANNED: Final = "is an expression that Lance fails to plan and gives no reason for: check the arguments of each function and the type of each cast"
_JSON_LENGTH: Final = "takes the length of a JSON path that matches many values, which Lance does not count: name one array, such as `$.items`"


class _MisreadError(ValueError):
    """What Lance would misread, as the words that follow the field's name."""


def refuse_misread_expressions(schema: pa.Schema, *, predicates: Sequence[tuple[str, str | None]] = (), values: Sequence[tuple[str, str | None]] = ()) -> None:
    """Refuse a request's SQL when Lance would run it as something else than it says.

    Pass only expressions that `refuse_unbounded_expressions` has accepted. This reads no data, and an expression that
    Lance itself refuses may pass.

    Args:
        schema: The columns the expressions name: the table's, or `merge_schema`'s.
        predicates: Each filter with the name of its field, which a refusal quotes.
        values: Each expression whose answer is kept, where null and false differ, with the name of its field.

    Raises:
        InvalidInputError: Lance would misread an expression. The message quotes none of its values.
    """
    for expressions, keeps_null in ((predicates, False), (values, True)):
        reading = _Reading(schema, keeps_null=keeps_null)
        for field, sql in expressions:
            if sql is None:
                continue
            try:
                reading.judge(sql)
            except _MisreadError as error:
                raise InvalidInputError(f"{field} {error}") from None


def merge_schema(stored: pa.Schema, sent: pa.Schema) -> pa.Schema:
    """The columns a merge's conditions name: the stored rows' under `target`, the sent rows' under `source`, and the stored ones bare."""
    sides = [pa.field("target", pa.struct(list(stored))), pa.field("source", pa.struct(list(sent)))]
    return pa.schema([*(field for field in stored if field.name.casefold() not in {"target", "source"}), *sides])


def misses_cast_values(sql: str, old: pa.DataType, new: pa.DataType) -> bool:
    """Whether a filter can miss a row that it finds in a column of type `new`, when it is asked of a cast from `old` in its place.

    True unless the cast is known to hide nothing: Lance compares it in a type of its own choice, often the old one.
    """
    if not all(pa.types.is_integer(kind) or pa.types.is_floating(kind) or pa.types.is_decimal(kind) or _is_plain_text(kind) for kind in (old, new)):
        return True
    numbers = (number for token in _tokens_within(_grouped(read_tokens(sql))) for number in _numbers_of(token))
    return _narrows(old, new, tries=False) or _rounds(numbers, {old, new})


class _Group:
    """What stands between two brackets."""

    def __init__(self, call: str) -> None:
        #: The function whose arguments these are, `in` for a list that is not of literals, `[` for a subscript, else empty.
        self.call = call
        self.items: list[_Item] = []


type _Item = Token | _Group

_COMPARES: Final = frozenset({"=", "!=", "<>", "<", "<=", ">", ">="})
_COMPARISON_SIGN: Final = re.compile(r"==|[<>!]=|<>|[=<>]")
_QUOTED: Final = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"")
_NUMBER: Final = re.compile(r"(?<![\w.])(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
#: `['field']` after a column.
_SUBSCRIPT: Final = re.compile(r"\[\s*['\"]([^'\"`]*)['\"]\s*\]")
_FRACTION_OF_A_SECOND: Final = re.compile(r":\d\d\.(\d+)")
_DATE_LITERAL: Final = re.compile(r"\bdate\s*['\"]", re.IGNORECASE)
#: A function that makes or cuts a time, but for the two that answer a number.
_TIME_CALL: Final = re.compile(r"(?!(?:date_?part|to_unixtime)$).*(?:date|time|today)")
_JSON_FILTER: Final = re.compile(r"\?\s*\((.*)\)", re.DOTALL)
_ALL_OF_A_JSON_LIST: Final = re.compile(r"\[\s*\*\s*\]")
_JSON_TEXT: Final = re.compile(r'"(?:[^"\\]|\\.)*"')
_CASTS: Final = frozenset({"cast", "try_cast", "safe_cast", "arrow_cast", "arrow_try_cast"})
_TRIES: Final = _CASTS - {"cast", "arrow_cast"}
_DIGITS_OF: Final = {"s": 0, "ms": 3, "us": 6, "ns": 9}
#: The unit in which each function takes a whole number for a time.
_TIME_OF_A_NUMBER: Final = {
    "from_unixtime": "s",
    "to_timestamp": "s",
    "to_timestamp_seconds": "s",
    "to_timestamp_millis": "ms",
    "to_timestamp_micros": "us",
    "to_timestamp_nanos": "ns",
}
#: Lance reads a number in brackets after these types alone.
_PLAIN_TYPE: Final = re.compile(r"\w+(?:\s+unsigned)?|(?:decimal|timestamp|datetime)\s*\([-\d\s,]*\)", re.IGNORECASE)
#: Words that begin a clause of a call, after it.
_CALL_CLAUSES: Final = frozenset({"over", "within", "ignore", "respect"})
_BINARY: Final = {pa.float16(): np.float16, pa.float32(): np.float32}
#: Words that stand between the values of a comparison.
_BETWEEN_VALUES: Final = frozenset({"is", "not", "distinct", "from", "between", "and", "or", "in", "like", "ilike", "escape"})
#: Words before a bracket that call no function.
_NOT_A_CALL: Final = (_BETWEEN_VALUES - {"in"}) | {"for", "as", "then", "else", "when"}
#: The words before a text that make a literal of it.
_LITERAL_TYPES: Final = frozenset({"timestamp", "date", "time", "interval", "n", "r", "x", "b", "e"})


class _Tests:
    """How many values one column is tested for equality with, in a condition."""

    def __init__(self, *, found: int = 0, missing: int = 0, unplain: bool = False) -> None:
        #: The values of `=` and IN.
        self.found = found
        #: The values of `!=` and NOT IN.
        self.missing = missing
        #: Whether a list holds NULL or a column.
        self.unplain = unplain


#: The tests in a condition, by the columns of the value tested.
type _TestsOf = dict[frozenset[str], _Tests]


class _Reading:
    """Reads expressions over one set of columns."""

    def __init__(self, schema: pa.Schema, *, keeps_null: bool, element: str | None = None) -> None:
        self._schema = schema
        self._keeps_null = keeps_null
        #: The parameter of the lambda whose body this reads: Lance takes its fields for columns.
        self._element = element
        self._types: dict[str, frozenset[pa.DataType]] = {}
        #: The fields beneath each path, by their names in lower case: a request can name a thousand of three thousand columns.
        self._named: dict[tuple[str, ...], dict[str, list[pa.Field]]] = {}

    def judge(self, sql: str) -> None:
        """Raise `_MisreadError` if Lance would misread the expression."""
        whole = _grouped(read_tokens(sql))
        if len(_split(whole, "comma")) > 1 or _ends_early(sql):
            raise _MisreadError(_NOT_WHOLE)
        self.condition(whole, strict=self._keeps_null)

    def condition(self, items: Sequence[_Item], *, strict: bool, plainly: bool = True) -> _TestsOf:
        """Judge a condition or a value.

        Args:
            items: The words of it.
            strict: Null and false must stay apart in it.
            plainly: Only AND, OR, NOT and brackets stand around it.
        """
        words = [_word(item) for item in items]
        if "distinct" in words and not {"and", "or"}.isdisjoint(words[words.index("distinct") :]):
            raise _MisreadError(_DISTINCT)
        for word in ("or", "and"):
            if len(parts := _split(items, word)) > 1:
                return _joined(word, [self.condition(part, strict=strict, plainly=plainly) for part in parts], strict=strict)
        if words[:1] == ["not"]:
            tests = self.condition(items[1:], strict=True, plainly=plainly)
            return {value: _Tests(found=each.missing, missing=each.found, unplain=each.unplain) for value, each in tests.items()}
        if len(items) == 1 and isinstance(lone := items[0], _Group) and not lone.call:
            return self.condition(lone.items, strict=strict, plainly=plainly)
        if plainly:
            self._refuse_a_risk(items)
        if any(isinstance(item, _Group) and item.call and _word(after) in _CALL_CLAUSES for item, after in itertools.pairwise(items)):
            raise _MisreadError(_ARGUMENTS_ALONE)
        within = [tests for item in items if isinstance(item, _Group) for tests in self._arguments(item)]
        # A function can pass a test on or turn it round.
        turned = [{value: _Tests(found=each.found + each.missing, missing=each.found + each.missing) for value, each in tests.items()} for tests in within]
        return _summed([self._tested(items), *turned])

    def _arguments(self, group: _Group) -> Iterator[_TestsOf]:
        if group.call in {"nvl", "ifnull"}:
            raise _MisreadError(f"calls {group.call}, which Lance computes in a type that loses digits: write `coalesce(..)` with the same arguments")
        words = [_word(item) for item in group.items]
        if group.call and (words[:1] == ["distinct"] or ("order", "by") in itertools.pairwise(words)):
            raise _MisreadError(_ARGUMENTS_ALONE)
        arguments = _split(group.items, "comma")
        if group.call == "nullif" and len(arguments) == 2 and _may_be_zero(arguments[1]):
            tested, zero = (self._types_of(list(_tokens_within(argument))) for argument in arguments)
            if not zero and any(pa.types.is_floating(kind) for kind in tested):
                raise _MisreadError(_NULLIF)
        if group.call.startswith("json_"):
            _refuse_a_json_path(group.call, arguments)
        if group.call in QUOTED_PREDICATE_CALLS | LAMBDA_CALLS and len(arguments) == 2:
            self._judge_elements(group.call, arguments[0], arguments[1])
            arguments = arguments[:1]
        for argument in arguments:
            yield self.condition(argument, strict=True, plainly=False)

    def _judge_elements(self, call: str, listed: Sequence[_Item], condition: Sequence[_Item]) -> None:
        """Judge the condition a function asks of each element of a list, over the fields of an element."""
        kinds = (self._type(token) for token in _tokens_within(listed))
        element = next((beneath[0].type for kind in kinds if kind is not None and len(beneath := children(kind)) == 1), pa.null())
        first = condition[0] if condition else None
        if not isinstance(first, Token):
            return
        if call in QUOTED_PREDICATE_CALLS:
            if (quoted := lone_literal_or_column(first.text)) is not None and quoted.text is not None:
                _Reading(pa.schema(children(element)), keeps_null=False).judge(quoted.text)
        elif len(condition) > 2:
            _Reading(pa.schema([pa.field(first.text, element)]), keeps_null=False, element=first.text).condition(condition[2:], strict=False)

    def _type(self, token: Token) -> pa.DataType | None:
        """The type of the column a word names, or None where it names none."""
        field = None
        path: tuple[str, ...] = ()
        for name in _path(token):
            if (named := self._named.get(path)) is None:
                named = self._named[path] = {}
                for each in self._schema if field is None else children(field.type):
                    named.setdefault(each.name.casefold(), []).append(each)
            same = named.get(name.casefold(), [])
            field = next((each for each in same if each.name == name), same[0] if same else None)
            if field is None:
                return None
            path += (str(field.name),)
        return storage_type(field.type) if field is not None else None

    def _types_of(self, tokens: Iterable[Token]) -> set[pa.DataType]:
        """The type of each column that is named, and of every field beneath it."""
        for token in tokens:
            if token.text not in self._types:
                kind = self._type(token)
                within = [] if kind is None else [kind, *(storage_type(field.type) for field in fields_within(children(kind)))]
                self._types[token.text] = frozenset(within)
        return {kind for token in tokens for kind in self._types[token.text]}

    def _refuse_a_risk(self, items: Sequence[_Item]) -> None:
        """Refuse a comparison or a call that Lance is not known to read right."""
        tokens = list(_tokens_within(items))
        calls = list(_groups_within(items))
        casts = list(_casts_within(items))
        kinds = self._types_of(tokens) | {kind for _, kind, _ in casts if kind is not None} | set(self._times_made(calls))
        texts = [token for token in tokens if re.search(r"\d", " ".join(_texts_of(token)))]
        finest = max([_digits(texts), *(_digits_of_a_number(group) for group in calls), *(_digits_of_a_cast(kind, value) for _, kind, value in casts)])
        if any(pa.types.is_timestamp(kind) and finest > _DIGITS_OF[kind.unit] for kind in kinds):
            raise _MisreadError(_FINER_TIME)
        zoned = any(pa.types.is_timestamp(kind) and kind.tz not in {None, "UTC", "+00:00", "Etc/UTC", "Z"} for kind in kinds)
        inexact = any(pa.types.is_decimal(kind) or kind in _BINARY for kind in kinds)
        if (column := _compared_column(items)) is not None and (kind := self._type(column)) is not None and not pa.types.is_nested(kind):
            within = [name for name in _path(column) if name != self._element]
            if len(within) > 1 and kind in _BINARY and items[-1] is not column and _rounds(_numbers_of(items[-1]), {kind}) and _is_a_list(items[-1]):
                raise _MisreadError(_FLOAT_LIST.format("column.field" if len(column.text) > 200 else ".".join(_path(column))))
            if not (texts and (inexact or (zoned and _DATE_LITERAL.search(_spelled(items))))):
                return
        if zoned and (texts or "current_date" in map(_word, tokens) or _makes_a_time(kinds, calls, casts)):
            raise _MisreadError(_ZONE)
        if any(pa.types.is_integer(kind) and kind != pa.int64() for kind in kinds) and any(
            _computes_a_number(each) for each in (items, *(group.items for group in calls))
        ):
            raise _MisreadError(_ARITHMETIC)
        if (
            self._keeps_null
            and not any(_compares(token) for token in tokens)
            and not any(group.call.startswith(("nullif", "array_", "list_")) for group in calls)
        ):
            return
        exact = {id(value[0]) for _, kind, value in casts if kind is not None and pa.types.is_decimal(kind)}
        numbers = (number for token in tokens for number in _numbers_of(token))
        if (inexact and any(id(token) not in exact for token in texts)) or _rounds(numbers, kinds):
            raise _MisreadError(_FRACTION)
        for tries, new, value in casts:
            computed = len(value) > 1 or isinstance(value[0], _Group)
            for old in self._types_of(list(_tokens_within(value))) if new is not None else ():
                if _narrows(old, new, tries=tries) or (computed and pa.types.is_decimal(old) and pa.types.is_decimal(new)):
                    raise _MisreadError(_CAST)

    def _times_made(self, calls: Iterable[_Group]) -> Iterator[pa.DataType]:
        """The type of each time that a call makes of a column."""
        for group in calls:
            # `to_timestamp` answers nanoseconds, whatever it is given.
            if group.call in _TIME_OF_A_NUMBER and group.call != "to_timestamp" and self._types_of(list(_tokens_within(group.items))):
                has_a_zone = group.call == "from_unixtime" and len(_split(group.items, "comma")) > 1
                yield pa.timestamp(_TIME_OF_A_NUMBER[group.call], tz="named" if has_a_zone else None)

    def _tested(self, items: Sequence[_Item]) -> _TestsOf:
        """The test of a column for equality that these words are, if they are one."""
        operands, signs = _operands(items)
        negated = signs[:1] == ["not"]
        columns = [frozenset(".".join(_path(token)).casefold() for token in _tokens_within(operand) if self._types_of([token])) for operand in operands]
        if len(operands) != 2 or not any(columns):
            return {}
        listed, unplain = 2, False
        match signs[negated:]:
            case ["in"]:
                unplain = bool(columns[1]) or any(
                    _word(token) == "null" or re.search(r"\bnull\b", _QUOTED.sub("", token.text), re.IGNORECASE) for token in _tokens_within(operands[1])
                )
            case ["=" | "!=" | "<>" as sign] if not all(columns):
                tested, other = operands if columns[0] else reversed(operands)
                lone = self._type(tested[0]) if len(tested) == 1 and isinstance(tested[0], Token) else None
                # Lance makes a list of a float's `= 0`, of 0.0 and -0.0.
                listed = 2 if (lone is None or pa.types.is_floating(lone)) and _may_be_zero(other) else 1
                negated = sign != "="
            # Lance makes `=` of a LIKE without a wildcard.
            case ["like" | "ilike"] if not any(re.search(r"[%_]", token.text) for token in _tokens_within(operands[1])):
                listed = 1
            case _:
                return {}
        return {columns[0] or columns[1]: _Tests(found=0 if negated else listed, missing=listed if negated else 0, unplain=unplain)}


def _summed(conditions: Sequence[Mapping[frozenset[str], _Tests]]) -> _TestsOf:
    total: _TestsOf = {}
    for tests in conditions:
        for value, each in tests.items():
            held = total.setdefault(value, _Tests())
            held.found, held.missing, held.unplain = held.found + each.found, held.missing + each.missing, held.unplain or each.unplain
    return total


def _joined(word: str, conditions: Sequence[_TestsOf], *, strict: bool) -> _TestsOf:
    """The tests in conditions joined by AND or OR.

    Lance makes one list of two on one value, and `false` or `true` of an empty one, also where the value is null. That
    changes no answer where a filter only finds: an AND of lists that finds no row for `false` finds none for null.
    """
    total = _summed(conditions)
    for value, all_of_it in total.items():
        on_it = [tests[value] for tests in conditions if value in tests]
        # AND leaves what two lists of `=` share, and OR what two lists of `!=` do.
        shared = sum((tests.missing if word == "or" else tests.found) > 1 for tests in on_it)
        others = all_of_it.found if word == "or" else all_of_it.missing
        two = shared > 1 and (strict or word == "or")
        both = shared > 0 and others > 1 and len(on_it) > 1 and strict
        if two or both or (all_of_it.unplain and len(on_it) > 1 and all_of_it.found + all_of_it.missing > 3):
            raise _MisreadError(_TWO_LISTS)
    return total


def _grouped(tokens: Sequence[Token]) -> list[_Item]:
    """The words of an expression as a tree of brackets, each column and literal one word of it however it is written."""
    whole = _Group("")
    open_groups = [whole]
    before = ""
    for token in tokens:
        items = open_groups[-1].items
        last = items[-1] if items else None
        if token.text == "(" and before == "close":
            raise _MisreadError(_ARGUMENTS_ALONE)
        before = token.kind
        if token.kind == "open":
            open_groups.append(_Group("[" if token.text == "[" else _call(last)))
            items.append(open_groups[-1])
        elif token.kind == "close":
            if len(open_groups) == 1:
                raise _MisreadError(_NOT_WHOLE)
            group = open_groups.pop()
            if not group.call and len(group.items) == 1 and isinstance(group.items[0], Token):
                open_groups[-1].items[-1] = group.items[0]
            elif group.call == "get_field" and (field := _field_got(group)) is not None:
                open_groups[-1].items[-2:] = [field]
        elif token.kind == "listed" and (field := _SUBSCRIPT.fullmatch(token.text)) and isinstance(last, Token) and _path(last) and _call(last) != "array":
            items[-1] = Token(kind="name", text=f"{last.text}.`{field[1]}`", start=last.start)
        elif token.kind == "symbol" and (sign := _COMPARISON_SIGN.match(token.text)):
            items.append(Token(kind="symbol", text="=" if sign[0] == "==" else sign[0], start=token.start))
            if rest := token.text[sign.end() :]:  # `x >-1`
                items.append(Token(kind="symbol", text=rest, start=token.start + sign.end()))
        elif token.kind == "number" and isinstance(last, Token) and last.text == "." and last.start + 1 == token.start:
            items[-1] = Token(kind="number", text=f".{token.text}", start=last.start)
        else:
            items.append(token)
    return whole.items


def _field_got(group: _Group) -> Token | None:
    """The column that `get_field(column, 'field', ..)` answers, as a word."""
    base, *names = _split(group.items, "comma")
    if len(base) != 1 or not isinstance(base[0], Token) or not _path(base[0]):
        return None
    text = base[0].text
    for name in names:
        quoted = lone_literal_or_column(name[0].text) if len(name) == 1 and isinstance(name[0], Token) else None
        if quoted is None or quoted.text is None or "`" in quoted.text:
            return None
        text += f".`{quoted.text}`"
    return Token(kind="name", text=text, start=base[0].start)


def _call(before: _Item | None) -> str:
    if not isinstance(before, Token) or before.kind != "name" or _word(before) in _NOT_A_CALL:
        return ""
    return before.text.strip("`").casefold()


def _word(item: _Item) -> str:
    """An unquoted word in lower case, or an empty text."""
    return item.text.casefold() if isinstance(item, Token) and item.kind == "name" and not item.text.startswith("`") else ""


def _path(token: Token) -> list[str]:
    lone = lone_literal_or_column(token.text) if token.kind == "name" else None
    return lone.column.split(".") if lone is not None and lone.column else []


def _split(items: Sequence[_Item], by: str) -> list[list[_Item]]:
    """The items between the words `by`, or between the commas; an AND that belongs to a BETWEEN splits nothing."""
    parts: list[list[_Item]] = [[]]
    owed = 0
    for item in items:
        word = "comma" if isinstance(item, Token) and item.kind == "comma" else _word(item)
        owed += word == "between"
        if word == by and not (by == "and" and owed):
            parts.append([])
            continue
        if word == "and" and owed:
            owed -= 1
        parts[-1].append(item)
    return parts


def _operands(items: Sequence[_Item]) -> tuple[list[list[_Item]], list[str]]:
    """The values that stand in a comparison, and the signs and words between them."""
    operands: list[list[_Item]] = [[]]
    signs: list[str] = []
    for item in items:
        if isinstance(item, Token) and item.kind == "among":
            signs.append("in")
            operands.append([item])
        elif isinstance(item, Token) and (item.text in _COMPARES or item.kind == "comma" or _word(item) in _BETWEEN_VALUES):
            signs.append(item.text.casefold())
            operands.append([])
        else:
            operands[-1].append(item)
    return [operand for operand in operands if operand], signs


def _compared_column(items: Sequence[_Item]) -> Token | None:
    """The column of `column = literal`, or of the same with another sign, IN or BETWEEN; None for anything else."""
    operands, signs = _operands(items)
    lone = [operand[0] for operand in operands if len(operand) == 1 and isinstance(operand[0], Token) and operand[0].kind == "name"]
    if len(lone) != 1 or not all(_is_a_literal(operand) for operand in operands if operand != lone):
        return None
    if len(signs) == 1 and signs[0] in _COMPARES:
        return lone[0]
    return lone[0] if items[0] is lone[0] and signs[signs[:1] == ["not"] :] in (["in"], ["between", "and"]) else None


def _is_a_literal(operand: Sequence[_Item]) -> bool:
    *before, last = operand
    if not isinstance(last, Token) or last.kind not in {"number", "text", "among"}:
        return False
    signed = last.kind == "number" and all(isinstance(item, Token) and item.text in {"-", "+"} for item in before)
    return signed or not before or (last.kind == "text" and len(before) == 1 and _word(before[0]) in _LITERAL_TYPES)


def _may_be_zero(operand: Sequence[_Item]) -> bool:
    last = operand[-1]
    if not isinstance(last, Token) or not _is_a_literal(operand):
        return True
    number = _NUMBER.fullmatch(last.text.strip("'\" +-"))
    return number is not None and float(number[0]) == 0


def _is_a_list(item: _Item) -> bool:
    return isinstance(item, Token) and item.kind == "among"


def _compares(token: Token) -> bool:
    return token.text in _COMPARES or token.kind == "among" or _word(token) in {"in", "between", "distinct"}


def _computes_a_number(items: Sequence[_Item]) -> bool:
    """Whether one of the values is a sum, or another result, of numbers alone."""
    for operand in _operands(items)[0]:
        kinds = [token.kind for token in _tokens_within(operand)]
        if kinds.count("number") > 1 and {"number", "symbol"}.issuperset(kinds):
            return True
    return False


def _own(group: _Group) -> list[_Item]:
    """What a call reads in the columns around it: not the type a cast names, nor the condition asked of each element of a list."""
    if group.call in _CASTS:
        return next((group.items[:at] for at, item in enumerate(group.items) if _word(item) == "as"), _split(group.items, "comma")[0])
    return _split(group.items, "comma")[0] if group.call in QUOTED_PREDICATE_CALLS | LAMBDA_CALLS else group.items


def _tokens_within(items: Sequence[_Item]) -> Iterator[Token]:
    """Every word at any depth, but for the names of functions and the words that make a literal of a text."""
    for at, item in enumerate(items):
        if isinstance(item, _Group):
            yield from _tokens_within(_own(item))
            continue
        after = items[at + 1] if at + 1 < len(items) else None
        calls = isinstance(after, _Group) and after.call not in {"", "[", "in"}
        types_a_text = isinstance(after, Token) and after.kind == "text" and _word(item) in _LITERAL_TYPES
        if not (calls or types_a_text):
            yield item


def _groups_within(items: Sequence[_Item]) -> Iterator[_Group]:
    for item in items:
        if isinstance(item, _Group):
            yield item
            yield from _groups_within(_own(item))


def _casts_within(items: Sequence[_Item]) -> Iterator[tuple[bool, pa.DataType | None, Sequence[_Item]]]:
    """Each cast at any depth: whether it makes null of what does not fit, the type it names, and what it is given."""
    value: _Item | None = None
    for item in items:
        if isinstance(item, Token) and item.kind == "cast" and value is not None:
            yield False, _type_cast_to(item.text[2:]), [value]
        elif isinstance(item, Token) and item.kind == "text" and isinstance(value, _Group) and value.call:  # `decimal(8, 3) '1.5'`
            yield False, _type_cast_to(f"{value.call}({_spelled(value.items)})"), [item]
        else:
            value = item
        if not isinstance(item, _Group):
            continue
        given = _own(item)
        if item.call in _CASTS and given:
            named = _spelled(item.items[len(given) + 1 :])
            yield item.call in _TRIES, _type_named(f"arrow_cast(_, {named})") if item.call.startswith("arrow") else _type_cast_to(named), given
        yield from _casts_within(given)


def _type_cast_to(named: str) -> pa.DataType | None:
    """The type SQL names in a cast, or None where Lance knows no such type."""
    kind = _type_named(f"CAST(_ AS {named})")
    if kind is not None and _PLAIN_TYPE.fullmatch(named.strip()) is None:
        raise _MisreadError(_TYPE_ALONE)
    return kind


def _spelled(items: Sequence[_Item]) -> str:
    return " ".join(item.text if isinstance(item, Token) else f"({_spelled(item.items)})" for item in items)


def _numbers_of(item: _Item) -> list[str]:
    if isinstance(item, Token) and item.kind in {"number", "among", "listed"}:
        return [number[0] for number in _NUMBER.finditer(_QUOTED.sub("''", item.text))]
    return []


def _texts_of(token: Token) -> list[str]:
    return [text[0] for text in _QUOTED.finditer(token.text)] if token.kind in {"text", "among", "listed"} else []


def _makes_a_time(kinds: Iterable[pa.DataType], calls: Iterable[_Group], casts: Iterable[tuple[bool, pa.DataType | None, Sequence[_Item]]]) -> bool:
    """Whether a date stands here, or a time that a function or a cast makes: Lance reads each in UTC or in the zone beside it, by how it was made."""
    made = [kind for _, kind, _ in casts if kind is not None]
    return any(map(pa.types.is_date, kinds)) or any(map(pa.types.is_temporal, made)) or any(_TIME_CALL.match(group.call) for group in calls)


def _digits(texts: Iterable[Token]) -> int:
    """How many digits the finest of these texts has after its seconds, which is 0 for one that is no time."""
    return max((len(digits.rstrip("0")) for token in texts for text in _texts_of(token) for digits in _FRACTION_OF_A_SECOND.findall(text)), default=0)


def _digits_of_a_number(group: _Group) -> int:
    numbers = [number for item in group.items for number in _numbers_of(item)] if group.call in _TIME_OF_A_NUMBER else []
    return max((9 if "." in number else _DIGITS_OF[_TIME_OF_A_NUMBER[group.call]] for number in numbers), default=0)


def _digits_of_a_cast(kind: pa.DataType | None, value: Sequence[_Item]) -> int:
    return _DIGITS_OF[kind.unit] if kind is not None and pa.types.is_timestamp(kind) and any(_numbers_of(item) for item in value) else 0


def _rounds(numbers: Iterable[str], kinds: Iterable[pa.DataType]) -> bool:
    """Whether a number, which Lance reads as a double, is another one than it says beside a decimal, or than a small float holds."""
    small = {_BINARY[kind] for kind in kinds if kind in _BINARY}
    decimal = any(pa.types.is_decimal(kind) for kind in kinds)
    # An exponent of twenty digits makes no Decimal, and is then not the number it says.
    with np.errstate(over="ignore"), localcontext() as quiet:
        quiet.clear_traps()
        return any((decimal and Decimal(number) != Decimal(float(number))) or any(float(read(number)) != float(number) for read in small) for number in numbers)


def _is_plain_text(kind: pa.DataType) -> bool:
    return bool(pa.types.is_string(kind) or pa.types.is_large_string(kind) or pa.types.is_boolean(kind))


def _narrows(old: pa.DataType, new: pa.DataType, *, tries: bool) -> bool:
    """Whether a comparison goes wrong when a cast from `old` to `new` is dropped.

    A cast of a decimal rounds or cuts it. One that `tries` makes null of an integer that does not fit, where another
    fails the request.
    """
    if pa.types.is_decimal(old):
        return bool(pa.types.is_integer(new) or (pa.types.is_decimal(new) and new.scale < old.scale))
    if not (tries and pa.types.is_integer(old)):
        return False
    low, high = _range(old)
    if pa.types.is_integer(new):
        least, most = _range(new)
        return low < least or high > most
    return bool(pa.types.is_decimal(new) and 10 ** (new.precision - new.scale) <= max(high, -low))


def _range(kind: pa.DataType) -> tuple[int, int]:
    bits = int(kind.bit_width)
    return (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if pa.types.is_signed_integer(kind) else (0, (1 << bits) - 1)


def _refuse_a_json_path(call: str, arguments: Sequence[Sequence[_Item]]) -> None:
    for argument in arguments[1:]:
        if len(argument) != 1 or not isinstance(text := argument[0], Token) or text.kind != "text":
            continue
        quoted = lone_literal_or_column(text.text)
        path = _JSON_TEXT.sub('""', (quoted.text if quoted is not None else None) or "")
        if (condition := _JSON_FILTER.search(path)) is not None and "||" in condition[1]:
            raise _MisreadError(_JSON_OR)
        if call == "json_array_length" and _ALL_OF_A_JSON_LIST.search(path):
            raise _MisreadError(_JSON_LENGTH)


@functools.cache
def _planner() -> lance.LanceDataset:
    """An empty table in memory, of which Lance plans an expression without reading anything."""
    return lance.LanceDataset.commit("memory://meaning", lance.LanceOperation.Overwrite(pa.schema([pa.field("_", pa.int64())]), []))


def _ends_early(sql: str) -> bool:
    """Whether the text is not one whole expression: it leaves a quote open, or Lance's parser stops before its end.

    Lance reads the same text in brackets only when it is whole.

    Raises:
        _MisreadError: Lance panics on the text.
    """
    try:
        _ = _planner().scanner(columns={"x": f"({sql})"}).projected_schema
    except (ValueError, OSError) as error:
        return any(stopped in str(error) for stopped in ("Error parsing statement", "Error tokenizing statement"))
    except BaseException as error:
        if not is_panic(error):
            raise
        raise _MisreadError(_UNPLANNED) from None
    return False


@functools.lru_cache(maxsize=1024)
def _type_named(cast: str) -> pa.DataType | None:
    """The type a cast of the column `_` makes, or None where Lance knows no such type."""
    try:
        return storage_type(_planner().scanner(columns={"x": cast}).projected_schema.field("x").type)
    except ValueError, OSError:
        return None

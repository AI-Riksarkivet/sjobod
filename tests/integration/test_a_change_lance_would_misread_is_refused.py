"""A merge or a column change that Lance answers with success and wrong or unreadable rows is refused, and its neighbours land."""

from typing import TYPE_CHECKING, Any

import lance
import pyarrow as pa
import pytest

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream


if TYPE_CHECKING:
    from fastapi.testclient import TestClient


_TABLE = "/v1/table/lance_catalog$db$t"
_INT, _SMALL, _TEXT = pa.int64(), pa.int32(), pa.string()
_XY = pa.struct([("x", _INT), ("y", _TEXT)])
_X = pa.struct([("x", _INT)])
_REQUIRED = pa.struct([pa.field("p", _INT, nullable=False), ("q", _INT)])


def _table(**columns: tuple[pa.DataType, list[Any]]) -> pa.Table:
    return pa.table({name: pa.array(values, kind) for name, (kind, values) in columns.items()})


def _keyed(kind: pa.DataType, *values: object) -> pa.Table:
    return _table(id=(_INT, list(range(1, len(values) + 1))), s=(kind, list(values)))


def _hiding(value: int) -> pa.Table:
    """Two rows whose second `s` is null over the child values `x = value` and `y = 'n'`."""
    children = [pa.array([1, value], _INT), pa.array(["n", "n"], _TEXT)]
    return pa.table({"id": pa.array([1, 2], _INT), "s": pa.StructArray.from_arrays(children, fields=list(_XY), mask=pa.array([False, True]))})


def _created(client: TestClient, rows: pa.Table) -> str:
    """Create the table with `rows` and return where it lies."""
    assert client.post("/v1/namespace/lance_catalog$db/create", json={}).status_code == 200
    made = client.post(f"{_TABLE}/create", content=encode_arrow_stream(rows), headers={"Content-Type": ARROW_STREAM_MEDIA_TYPE})
    assert made.status_code == 200, made.text
    return client.post(f"{_TABLE}/describe", json={}).json()["table_uri"]


_UPSERT = "when_matched_update_all=true&when_not_matched_insert_all=true"
_META = pa.struct([("id", _INT)])
_MAP = pa.map_(_TEXT, _XY)


@pytest.mark.parametrize(
    ("stored", "sent", "query", "refusal", "after"),
    [
        pytest.param(
            _table(id=(_INT, [1, 2]), meta=(_META, [{"id": 20}, {"id": 10}])),
            _table(id=(_INT, [1]), meta=(_META, [{"id": 10}])),
            f"on=meta.ID&{_UPSERT}",
            "merge_insert cannot match on 'meta.ID' while the table has a column 'id'",
            None,
            id="a-nested-key-beside-a-column-of-its-last-name-in-another-case",
        ),
        pytest.param(
            _table(id=(_INT, [1]), doc=(pa.json_(), ['{"a":1}'])),
            _table(id=(_INT, [2]), doc=(pa.json_(), ['{"a":1}'])),
            f"on=doc&{_UPSERT}",
            "merge_insert cannot match on 'doc', which holds JSON",
            None,
            id="a-json-key",
        ),
        pytest.param(
            _keyed(pa.struct([("in", _XY), ("z", _INT)]), {"in": {"x": 1, "y": "a"}, "z": 1}),
            _keyed(pa.struct([("in", _X), ("z", _INT)]), {"in": {"x": 2}, "z": 2}, None),
            f"on=id&{_UPSERT}",
            "merge_insert cannot store 's.in' from rows that leave out some of its fields while one of them has it null",
            None,
            id="a-struct-sent-in-part-beneath-a-null-one",
        ),
        pytest.param(
            _keyed(_REQUIRED, {"p": 1, "q": 1}),
            _keyed(pa.struct([("q", _INT)]), {"q": 5}),
            f"on=id&{_UPSERT}",
            "merge_insert cannot store 's' from rows that leave out its required field 'p'",
            None,
            id="a-required-field-left-out",
        ),
        pytest.param(
            _keyed(_MAP, [("k", {"x": 1, "y": "a"})]),
            _keyed(pa.map_(_TEXT, _X), [("k", {"x": 2})]),
            f"on=id&{_UPSERT}",
            "merge_insert cannot store 's' from maps that leave out some fields of a struct in them",
            None,
            id="a-maps-value-sent-in-part",
        ),
        pytest.param(
            _keyed(_XY, {"x": 0, "y": "a"}, {"x": 0, "y": "b"}),
            _hiding(1),
            "on=id&when_matched_update_all_filt=source.s.x%20%3D%201",
            None,
            [{"id": 1, "s": {"x": 1, "y": "n"}}, {"id": 2, "s": {"x": 0, "y": "b"}}],
            id="a-filter-reads-a-null-struct-as-null",
        ),
        pytest.param(
            _keyed(_XY, {"x": 1, "y": "a"}, None),
            _keyed(_X, {"x": 5}, {"x": 6}, {"x": None}),
            f"on=id&{_UPSERT}",
            None,
            [{"id": 1, "s": {"x": 5, "y": "a"}}, {"id": 2, "s": {"x": 6, "y": None}}, {"id": 3, "s": {"x": None, "y": None}}],
            id="a-struct-sent-in-part-and-never-null",
        ),
    ],
)
def test_a_merge_lands_as_sent_or_is_refused_whole(
    real_ns_client: TestClient, stored: pa.Table, sent: pa.Table, query: str, refusal: str | None, after: list[dict[str, Any]] | None
) -> None:
    uri = _created(real_ns_client, stored)

    answer = real_ns_client.post(f"{_TABLE}/merge_insert?{query}", content=encode_arrow_stream(sent), headers={"Content-Type": ARROW_STREAM_MEDIA_TYPE})

    if refusal is None:
        assert answer.status_code == 200, answer.text
    else:
        assert (answer.status_code, answer.json().get("code")) == (400, 13), answer.text
        assert answer.json()["detail"].startswith(refusal), answer.text
    held = lance.dataset(uri)
    assert sorted(held.to_table().to_pylist(), key=lambda row: str(row["id"])) == (after or stored.to_pylist())
    assert held.version == (2 if refusal is None else 1)


_AB = pa.struct([("a", _SMALL), ("b", _SMALL)])
_AS_INT64 = {"type": "int64"}


def _alter(*alterations: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    return "alter_columns", {"alterations": list(alterations)}


def _add(name: str, expression: str) -> tuple[str, dict[str, Any]]:
    return "add_columns", {"new_columns": [{"name": name, "expression": expression}]}


def _drop(*columns: str) -> tuple[str, dict[str, Any]]:
    return "drop_columns", {"columns": list(columns)}


@pytest.mark.parametrize(
    ("stored", "indexed", "change", "refusal", "after"),
    [
        pytest.param(
            _keyed(_AB, {"a": 1, "b": 10}),
            None,
            _alter({"path": "s.a", "rename": "b", "data_type": _AS_INT64}, {"path": "s.b", "rename": "a", "data_type": _AS_INT64}),
            "alter_columns cannot give fields of 's' a type while it renames them to each other's names",
            None,
            id="two-typed-fields-that-swap-names",
        ),
        pytest.param(
            _keyed(_AB, {"a": 1, "b": 10}),
            None,
            _alter({"path": "s.a", "rename": "b", "data_type": _AS_INT64}, {"path": "s.b", "rename": "c", "data_type": _AS_INT64}),
            None,
            [{"id": 1, "s": {"b": 1, "c": 10}}],
            id="a-typed-field-that-takes-a-name-given-up",
        ),
        pytest.param(
            _keyed(_REQUIRED, {"p": 1, "q": 1}, None),
            None,
            _add("s", "named_struct('n', id)"),
            "add_columns cannot add to 's', whose rows Lance could then not read",
            None,
            id="a-field-added-to-a-null-struct-with-a-required-one",
        ),
        pytest.param(
            _keyed(_REQUIRED, {"p": 1, "q": 1}),
            None,
            _add("s", "named_struct('n', id)"),
            None,
            [{"id": 1, "s": {"p": 1, "q": 1, "n": 1}}],
            id="a-field-added-to-a-struct-with-a-required-one",
        ),
        pytest.param(
            _table(id=(_INT, [1]), doc=(pa.json_(), ['{"a":1}'])),
            None,
            _add("copy", "`Doc`"),
            "add_columns cannot make 'copy' a copy of a JSON column",
            None,
            id="a-copy-of-a-json-column",
        ),
        pytest.param(
            _table(**{"id": (_INT, [1]), "a`b": (_INT, [2])}),
            None,
            _drop("`a``b`"),
            "drop_columns cannot drop '`a``b`'",
            None,
            id="a-name-with-a-backtick",
        ),
        pytest.param(
            _keyed(_MAP, [("k", {"x": 1, "y": "a"})]),
            None,
            _drop("s.entries.value"),
            "drop_columns cannot take the key or the value out of a map",
            None,
            id="a-maps-value",
        ),
        pytest.param(
            _keyed(_MAP, [("k", {"x": 1, "y": "a"})]),
            None,
            _drop("s.entries.value.x"),
            None,
            [{"id": 1, "s": [("k", {"y": "a"})]}],
            id="a-field-of-a-maps-value",
        ),
        pytest.param(
            pa.table({"id": [1], "v": ["x"]}, schema=pa.schema([pa.field("id", _INT), pa.field("v", _TEXT, nullable=False)])),
            ("v", "FM"),
            _alter({"path": "v", "nullable": True}),
            "alter_columns leaves the index 'v_idx' on 'v', which may hold null",
            None,
            id="an-fm-index-on-a-column-made-nullable",
        ),
        pytest.param(
            _keyed(_AB, {"a": 1, "b": 10}),
            ("s.a", "BITMAP"),
            _alter({"path": "s", "rename": "Null"}),
            "alter_columns leaves the index 's.a_idx' on 'Null.a', which lies in a column named null",
            None,
            id="an-index-beneath-a-column-renamed-to-null",
        ),
        pytest.param(
            _keyed(_REQUIRED, {"p": 1, "q": 1}, None),
            None,
            _add("S", "id + 1"),
            None,
            [{"id": 1, "s": {"p": 1, "q": 1}, "S": 2}, {"id": 2, "s": None, "S": 3}],
            id="a-column-whose-name-differs-in-case-alone",
        ),
        pytest.param(
            _keyed(_AB, {"a": 1, "b": 10}),
            None,
            _alter({"path": "s.`a`", "rename": "b", "data_type": _AS_INT64}, {"path": "s.b", "rename": "a", "data_type": _AS_INT64}),
            "alter_columns cannot give fields of 's' a type while it renames them to each other's names",
            None,
            id="two-typed-fields-that-swap-names-one-in-backticks",
        ),
        pytest.param(
            _keyed(_AB, {"a": 1, "b": 10}),
            None,
            _alter({"path": "s.a", "rename": "B", "data_type": _AS_INT64}, {"path": "s.b", "rename": "A", "data_type": _AS_INT64}),
            None,
            [{"id": 1, "s": {"B": 1, "A": 10}}],
            id="two-typed-fields-that-swap-names-in-another-case",
        ),
    ],
)
def test_a_column_change_leaves_a_table_that_reads_right_or_is_refused(
    real_ns_client: TestClient,
    stored: pa.Table,
    indexed: tuple[str, Any] | None,
    change: tuple[str, dict[str, Any]],
    refusal: str | None,
    after: list[dict[str, Any]] | None,
) -> None:
    uri = _created(real_ns_client, stored)
    if indexed is not None:
        lance.dataset(uri).create_scalar_index(*indexed)
    before = lance.dataset(uri).version
    door, body = change

    answer = real_ns_client.post(f"{_TABLE}/{door}", json=body)

    if refusal is None:
        assert answer.status_code == 200, answer.text
    else:
        assert (answer.status_code, answer.json().get("code")) == (400, 13), answer.text
        assert answer.json()["detail"].startswith(refusal), answer.text
    held = lance.dataset(uri)
    assert held.version == before + (refusal is None)
    # Lance reads no top-level column with a backtick in its name, and names no two that differ in case alone (pylance 15.0.0).
    readable = [name for name in held.schema.names if "`" not in name]
    rows = held.to_table(columns=readable if len(readable) < len(held.schema.names) else None).to_pylist()
    assert rows == (after or stored.select(readable).to_pylist())

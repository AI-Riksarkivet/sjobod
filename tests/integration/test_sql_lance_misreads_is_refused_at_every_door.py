"""SQL that Lance reads as something else is refused before it runs, and the spelling the refusal names is run as written."""

import io
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

import httpx2
import lance
import pyarrow as pa
import pytest
from fastapi.testclient import TestClient

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream


_TABLE = "lance_catalog$db$t"
_ARROW = {"content-type": ARROW_STREAM_MEDIA_TYPE}
_NEW_YORK = pa.timestamp("us", "America/New_York")

_NUMBERS = pa.table({"id": [0, 1, 2], "x": pa.array([1, 9, None], pa.int64()), "u": pa.array([1, 200, 3], pa.uint8())})
_CONSENT = pa.table({"id": [0, 1, 2, 3], "name": ["alice", "alice", "bob", "eve"], "consent": [True, False, True, None]})
_PRICES = pa.table({"id": [0, 1, 2], "price": pa.array([Decimal("8.55"), Decimal("5.40"), Decimal("5.00")], pa.decimal128(10, 2)), "qty": [1, 1, 1]})
_PLACES = pa.table({"id": [0, 1], "at": pa.array([{"lat": 0.1}, {"lat": 2.0}], pa.struct([("lat", pa.float32())]))})
_TIMES = pa.table(
    {
        "id": [0, 1, 2],
        "ts": pa.array([datetime(2024, 1, 1, hour) for hour in (11, 12, 13)], pa.timestamp("s")),
        "ny": pa.array([datetime(2024, 1, 1, 12, tzinfo=UTC), datetime(2024, 1, 1, 17, tzinfo=UTC), None], _NEW_YORK),
    }
)
_ITEM = pa.struct([("n", pa.int64()), ("price", pa.decimal128(10, 2))])
_TWO_ITEMS = [[{"n": 1, "price": Decimal("8.55")}], [{"n": 5, "price": None}]]
_ITEMS = pa.table(
    {
        "id": [0, 1],
        "items": pa.array(_TWO_ITEMS, pa.large_list(_ITEM)),
        "box": pa.array([{"items": items} for items in _TWO_ITEMS], pa.struct([("items", pa.list_(_ITEM))])),
    }
)
_SIGNED_ZERO = pa.table({"id": [0, 1], "f": [-0.0, 1.5]})
_NOTES = pa.table({"id": [0, 1], "note": pa.array(['{"tags": [1, 2]}', '{"tags": [3]}'], pa.json_())})


@pytest.fixture
def create(real_ns_client: TestClient) -> Callable[[pa.Table], str]:
    """Creates the table at `_TABLE` and answers its location."""

    def _create(table: pa.Table) -> str:
        assert real_ns_client.post("/v1/namespace/lance_catalog$db/create", json={}).status_code == 200
        created = real_ns_client.post(f"/v1/table/{_TABLE}/create", content=encode_arrow_stream(table), headers=_ARROW)
        assert created.status_code == 200, created.text
        return str(created.json()["location"])

    return _create


def _ids(uri: str) -> list[int]:
    return sorted(lance.dataset(uri).to_table()["id"].to_pylist())


@pytest.mark.parametrize(
    ("table", "misread", "hint", "right", "found"),
    [
        pytest.param(_NUMBERS, ["id > 0 x > 30"], "one whole expression", "id > 0 AND x > 5", [1], id="text-after-the-expression"),
        pytest.param(_NUMBERS, ["x > 2) OR (id > 1"], "one whole expression", "(x > 2) OR (id > 1)", [1, 2], id="a-bracket-that-closes-too-early"),
        pytest.param(
            _CONSENT,
            ["consent IS DISTINCT FROM true AND name = 'alice'"],
            "in brackets",
            "(consent IS DISTINCT FROM true) AND name = 'alice'",
            [1],
            id="distinct",
        ),
        pytest.param(
            _NUMBERS,
            [
                "x NOT IN (1, 2) OR x NOT IN (3, 4)",
                "NOT ((x = 1 OR x = 2) AND (x = 3 OR x = 4))",
                "NOT (x = 1 OR x = 2) OR NOT (x = 3 OR x = 4)",
                "(x != 1 AND x != 2 AND x != 5 AND x != 6) OR (x != 3 AND x != 4 AND x != 7 AND x != 8)",
                "x * 1.0 NOT IN (5, 6) OR x * 1.0 != 0",
            ],
            "IS NOT NULL",
            "x IS NOT NULL",
            [0, 1],
            id="two-lists",
        ),
        pytest.param(
            _PLACES,
            ["get_field(at, 'lat') NOT IN (5, 6) OR at.lat NOT IN (7, 8)"],
            "IS NOT NULL",
            "get_field(at, 'lat') IS NOT NULL",
            [0, 1],
            id="two-lists-on-a-field-named-in-two-ways",
        ),
        pytest.param(
            _SIGNED_ZERO, ["nullif(f, 0) IS NOT NULL", "nullif(f, 0.0) IS NOT NULL"], "column itself", "f != 0", [1], id="nullif-of-a-zero-with-a-sign"
        ),
        pytest.param(
            _TIMES,
            [
                "CAST(ts AS STRING FORMAT 'HH24') = '12'",
                "TRY_CAST(ts AS STRING FORMAT 'HH24') = '12'",
                "CAST(ts AS STRING(2)) = '12'",
                "ts::STRING(2) = '12'",
                "CAST(ts AS STRING ARRAY) IS NOT NULL",
            ],
            "without a length, ARRAY or a FORMAT",
            "date_part('hour', CAST(ts AS TIMESTAMP(3))) = 12",
            [1],
            id="a-cast-with-more-than-a-type",
        ),
        pytest.param(
            _NUMBERS,
            [
                "abs(x)(id) = 1",
                "abs(DISTINCT x) = 1",
                "abs(x) OVER (PARTITION BY id) = 1",
                "coalesce(x, id ORDER BY id) = 1",
                "coalesce(x, id) IGNORE NULLS = 1",
                "abs(x) WITHIN GROUP (ORDER BY id) = 1",
            ],
            "only its arguments",
            "abs(x) = 1",
            [0],
            id="a-call-with-more-than-its-arguments",
        ),
        pytest.param(
            _PRICES,
            ["price = get_field()", "CAST(price AS DECIMAL(8, -3)) = 1000", "nullif(price, ) 'n", "coalesce(price = 1e99999999999999999999, false)"],
            "",
            "price = 8.55",
            [0],
            id="a-mistake-lance-gives-no-reason-for",
        ),
        pytest.param(
            _NOTES,
            ["json_exists(note, '$.tags[*] ? (@ == 1 || @ == 2)')"],
            "one call for each",
            "json_exists(note, '$.tags[*] ? (@ == 1)') OR json_exists(note, '$.tags[*] ? (@ == 2)')",
            [0],
            id="or-inside-a-json-path",
        ),
        pytest.param(
            _NOTES,
            ["json_array_length(note, '$.tags[*]') = 2", "json_array_length(note, '$.tags[ * ]') = 2"],
            "name one array",
            "json_array_length(note, '$.tags') = 2",
            [0],
            id="length-of-many-json-values",
        ),
        pytest.param(
            _NUMBERS,
            [
                "to_timestamp_seconds(x) >= TIMESTAMP '1970-01-01 00:00:08.5'",
                "from_unixtime(x) >= TIMESTAMP '1970-01-01 00:00:08.5'",
            ],
            "finer",
            "to_timestamp_seconds(x) > TIMESTAMP '1970-01-01 00:00:08'",
            [1],
            id="a-time-made-of-a-number",
        ),
        pytest.param(
            _PLACES,
            ["at.lat NOT IN (5, 6) OR at.lat != 0", "NOT (at.lat = -0.0 AND at.lat != 0)"],
            "IS NOT NULL",
            "at.lat NOT IN (5, 6) OR at.lat != 1",
            [0, 1],
            id="a-zero-which-a-float-has-two-of",
        ),
        pytest.param(
            _PLACES,
            ["at.lat IN (0.1, 7)", "(at.lat) IN (0.1, 7)", "at['lat'] IN (0.1, 7)"],
            "at.lat = ",
            "at.lat = 0.1 OR at.lat = 7",
            [0],
            id="a-list-on-a-nested-float32",
        ),
        pytest.param(
            _PLACES,
            ["(at.lat = 0.1) = true", "coalesce(at.lat = 0.1, false)"],
            "the column itself",
            "(at.lat) = 0.1",
            [0],
            id="a-fraction-beside-a-float32",
        ),
        pytest.param(
            _TIMES,
            ["ts >= TIMESTAMP '2024-01-01 12:00:00.5'", "TIMESTAMP '2024-01-01 12:00:00.5' == ts", "ts >= to_timestamp_millis(1704110400500)"],
            "finer",
            "ts > TIMESTAMP '2024-01-01 12:00:00'",
            [2],
            id="a-time-finer-than-its-column",
        ),
        pytest.param(_NUMBERS, ["ifnull(x, 0) = 0", "`nvl`(x, 0) = 0"], "coalesce", "coalesce(x, 0) = 0", [2], id="ifnull"),
        pytest.param(
            _PRICES,
            [
                "price * qty = 8.55",
                "coalesce(price = 8.55, false)",
                "coalesce(price < 8.55, false)",
                "nullif(price, 8.55) IS NULL",
                "price = CAST('8.55' AS DOUBLE)",
                "price = DOUBLE '8.55'",
                "price = '8.55'::DOUBLE",
            ],
            "AS DECIMAL",
            "price * qty = CAST('8.55' AS DECIMAL(10, 2))",
            [0],
            id="a-computed-decimal",
        ),
        pytest.param(_PRICES, ["price - 5 < .4"], "the column itself", "price == 8.55", [0], id="a-fraction-with-no-digit-before-the-point"),
        pytest.param(_PRICES, ["CAST(price AS INT) = 5", "5 == CAST(price AS INT)"], "trunc", "trunc(price) = 5", [1, 2], id="a-narrowing-cast"),
        pytest.param(_NUMBERS, ["NOT (TRY_CAST(u AS TINYINT) = 1)"], "drops the cast", "NOT (u = 1)", [1, 2], id="a-cast-that-makes-null"),
        pytest.param(
            _TIMES,
            [
                "coalesce(ny = TIMESTAMP '2024-01-01T12:00:00Z', false)",
                "coalesce(ny = TIMESTAMP '2024-01-01 12:00:00 UTC', false)",
                "coalesce(ny = TIMESTAMP '2024-01-01 12:00:00 Europe/London', false)",
                "ny < DATE '2024-01-02'",
                "ny IN (DATE '2024-01-01')",
                "ny >= make_date(2024, 1, 1)",
                "ny = to_timestamp_seconds(1704110400)",
                "CAST(ny AS DATE) = DATE '2024-01-01'",
            ],
            "column itself",
            "ny = TIMESTAMP '2024-01-01T12:00:00Z'",
            [0],
            id="a-time-beside-a-column-of-another-zone",
        ),
        pytest.param(_NUMBERS, ["u < 200 + 100", "(u) < 200 + 100", "u == 0 - 1"], "its result", "u < 300", [0, 1, 2], id="arithmetic-beside-a-small-integer"),
        pytest.param(
            _ITEMS,
            ["any_element(items, 'n > 0 n > 3')"],
            "one whole expression",
            "any_element(items, 'n > 3')",
            [1],
            id="inside-a-quoted-predicate",
        ),
        pytest.param(
            _ITEMS,
            [
                "any_element(items, 'price * 1 = 8.55')",
                "array_any_match(items, e -> e.price * 1 = 8.55)",
                "any_element(get_field(box, 'items'), 'price * 1 = 8.55')",
            ],
            "AS DECIMAL",
            "array_any_match(items, e -> e.price = 8.55)",
            [0],
            id="of-the-elements-of-a-large-list",
        ),
    ],
)
def test_a_misread_filter_is_refused_and_the_right_spelling_finds_its_rows(
    real_ns_client: TestClient, create: Callable[[pa.Table], str], table: pa.Table, misread: list[str], hint: str, right: str, found: list[int]
) -> None:
    uri = create(table)

    def ask(predicate: str) -> list[httpx2.Response]:
        query = {"k": 100, "vector": {}, "filter": predicate, "columns": {"column_names": ["id"]}}
        return [
            real_ns_client.post(f"/v1/table/{_TABLE}/count_rows", json={"predicate": predicate}),
            real_ns_client.post(f"/v1/table/{_TABLE}/query", json=query),
            real_ns_client.post(f"/v1/table/{_TABLE}/explain_plan", json={"query": query}),
            real_ns_client.post(f"/v1/table/{_TABLE}/delete", json={"predicate": predicate}),
        ]

    answers = [(spelling, answer) for spelling in misread for answer in ask(spelling)]
    assert [(spelling, answer.text) for spelling, answer in answers if (answer.status_code, hint in answer.text) != (400, True)] == []
    assert {answer.json()["code"] for _, answer in answers} == {13}
    assert _ids(uri) == table["id"].to_pylist()

    counted, queried, _, deleted = ask(right)
    assert counted.text == str(len(found))
    assert pa.ipc.open_file(io.BytesIO(queried.content)).read_all()["id"].to_pylist() == found
    assert deleted.status_code == 200, deleted.text
    assert _ids(uri) == [id_ for id_ in table["id"].to_pylist() if id_ not in found]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        pytest.param({"updates": [["x", "x + 1 x * 100"]]}, "updates", id="a-value"),
        pytest.param({"updates": [["ny", "coalesce(ny, TIMESTAMP '2024-01-01 12:00:00 UTC')"]]}, "updates", id="a-time-in-a-named-zone"),
        pytest.param({"predicate": "x NOT IN (1, 2) OR x NOT IN (3, 4)", "updates": [["x", "0"]]}, "predicate", id="the-predicate"),
    ],
)
def test_an_update_with_misread_sql_changes_no_row(real_ns_client: TestClient, create: Callable[[pa.Table], str], body: dict[str, object], field: str) -> None:
    held = _NUMBERS.append_column("ny", _TIMES["ny"])
    uri = create(held)
    answer = real_ns_client.post(f"/v1/table/{_TABLE}/update", json=body)
    assert (answer.status_code, answer.json()["detail"].split(" ")[0]) == (400, field), answer.text
    assert lance.dataset(uri).to_table().sort_by("id") == held


@pytest.mark.parametrize(
    ("params", "field"),
    [
        pytest.param(
            {"when_matched_update_all": "true", "when_matched_update_all_filt": "source.f IN (0.1, 7)"}, "when_matched_update_all_filt", id="of-the-source"
        ),
        pytest.param(
            {"when_matched_update_all": "true", "when_matched_update_all_filt": "target.x IN (1, 2) AND target.x IN (source.x, 2)"},
            "when_matched_update_all_filt",
            id="of-the-target",
        ),
        pytest.param(
            {"when_not_matched_insert_all": "true", "when_not_matched_by_source_delete_filt": "x NOT IN (1, 2) OR x NOT IN (3, 4)"},
            "when_not_matched_by_source_delete_filt",
            id="of-the-rows-to-delete",
        ),
    ],
)
def test_a_merge_with_a_misread_condition_changes_no_row(
    real_ns_client: TestClient, create: Callable[[pa.Table], str], params: dict[str, str], field: str
) -> None:
    held = pa.table({"id": [0, 1], "x": pa.array([1, None], pa.int64()), "f": pa.array([0.1, 2.0], pa.float32())})
    uri = create(held)
    answer = real_ns_client.post(
        f"/v1/table/{_TABLE}/merge_insert", params={"on": "id", **params}, content=encode_arrow_stream(held.slice(0, 1)), headers=_ARROW
    )
    assert (answer.status_code, answer.json()["detail"].split(" ")[0]) == (400, field), answer.text
    assert lance.dataset(uri).to_table().sort_by("id") == held


def test_a_new_column_of_misread_sql_is_not_added(real_ns_client: TestClient, create: Callable[[pa.Table], str]) -> None:
    uri = create(_NUMBERS)
    answer = real_ns_client.post(f"/v1/table/{_TABLE}/add_columns", json={"new_columns": [{"name": "y", "expression": "x + 1 x * 100"}]})
    assert (answer.status_code, answer.json()["detail"].split(" ")[0]) == (400, "new_columns"), answer.text
    assert lance.dataset(uri).schema.names == ["id", "x", "u"]

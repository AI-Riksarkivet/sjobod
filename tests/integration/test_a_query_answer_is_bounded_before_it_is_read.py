"""A query asking for more rows than the catalog can hold in memory is refused before any row is read.

Lance builds the whole answer in memory first, and the spec sets no upper limit on `k`, where 0 means every row. The
limit follows from the width of a row, so a few wide rows are enough to reach it.
"""

import lance
import pyarrow as pa
import pytest
from fastapi.testclient import TestClient

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream


_ARROW = {"content-type": ARROW_STREAM_MEDIA_TYPE}
_DIM = 1024
_TOO_LARGE = 2**31


def _wide_table(rows: int) -> bytes:
    """Each row's vector repeats its id, so a search from 0 finds the rows in the order of their ids. `many` holds two
    vectors a row, and `txt` the same words in each."""
    values = pa.array([float(row) for row in range(rows) for _ in range(_DIM)], pa.float32())
    many = pa.array([[[float(row)] * 2] * 2 for row in range(rows)], pa.list_(pa.list_(pa.float32(), 2)))
    ids = pa.array(range(rows), pa.int64())
    table = pa.table({"id": ids, "vec": pa.FixedSizeListArray.from_arrays(values, _DIM), "many": many, "txt": ["alpha beta"] * rows})
    return encode_arrow_stream(table)


@pytest.fixture
def client(real_ns_client: TestClient) -> TestClient:
    """The catalog holding `lance_catalog$wide$t`, 8 rows of a vector column. A server fault is answered 500, as a caller
    would see it, and not raised."""
    assert real_ns_client.post("/v1/namespace/lance_catalog$wide/create", json={}).status_code == 200
    created = real_ns_client.post("/v1/table/lance_catalog$wide$t/create", content=_wide_table(8), headers=_ARROW)
    assert created.status_code == 200, created.text
    return TestClient(real_ns_client.app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    ("door", "body"),
    [
        pytest.param("query", {"k": 0, "vector": {}}, id="query-k0-every-row"),
        pytest.param("query", {"k": _TOO_LARGE, "vector": {}}, id="query-k-past-32-bits"),
        pytest.param("query", {"k": 1, "offset": _TOO_LARGE, "vector": {}}, id="query-offset-past-32-bits"),
        pytest.param("query", {"k": 1, "nprobes": _TOO_LARGE, "vector": {}}, id="query-nprobes-past-32-bits"),
        pytest.param("explain_plan", {"query": {"k": _TOO_LARGE, "vector": {}}}, id="explain-k-past-32-bits"),
        pytest.param("analyze_plan", {"k": 0, "vector": {}}, id="analyze-k0-every-row"),
    ],
)
def test_a_number_no_query_can_carry_is_refused_as_invalid_input(client: TestClient, door: str, body: dict[str, object]) -> None:
    response = client.post(f"/v1/table/lance_catalog$wide$t/{door}", json=body)

    problem = response.json() if response.headers["content-type"].startswith("application/problem+json") else {}
    assert (response.status_code, problem.get("code")) == (400, 13), response.text[:300]


@pytest.mark.parametrize(
    ("query", "searches", "skipped"),
    [
        pytest.param({"vector": {}, "offset": 100}, 1, 0, id="a-read-does-not-hold-what-it-skips"),
        pytest.param({"vector": {"single_vector": [0.0] * _DIM}, "vector_column": "vec", "offset": 100}, 1, 100, id="a-search-finds-what-it-skips"),
        pytest.param({"vector": {"multi_vector": [[0.0] * _DIM] * 3}, "vector_column": "vec"}, 3, 0, id="each-vector-of-a-batch-finds-its-own-rows"),
        pytest.param({"vector": {"multi_vector": [[0.0] * 2] * 3}, "vector_column": "many"}, 1, 0, id="the-vectors-of-a-multivector-search-share-theirs"),
    ],
)
def test_a_query_refused_for_its_size_is_told_how_many_rows_fit(client: TestClient, query: dict[str, object], searches: int, skipped: int) -> None:
    """The number is a member of its own, so that a client can ask again without reading the sentence."""

    def asked(k: int, query: dict[str, object]) -> dict[str, object]:
        answer = client.post("/v1/table/lance_catalog$wide$t/query", json={"k": k, "columns": {"column_names": ["id", "vec"]}, **query})
        return {"status": answer.status_code} | (answer.json() if answer.status_code != 200 else {})

    one_answer_holds = int(str(asked(100_000, {"vector": {}})["rows_that_fit"]))
    refused = asked(100_000, query)
    fits = one_answer_holds // searches - skipped

    assert (refused["status"], refused.get("code"), refused.get("rows_that_fit")) == (400, 13, fits), refused
    assert [asked(k, query)["status"] for k in (fits, fits + 1)] == [200, 400]


def _in_columns(columns: int) -> dict[str, object]:
    return {"string_query": {"query": "alpha", "columns": ["txt"] * columns}}


def _for_words(terms: str, *, fuzziness: int = 0) -> dict[str, object]:
    return {"structured_query": {"query": {"match": {"terms": terms, "column": "txt", "fuzziness": fuzziness}}}}


def _for_all_of(texts: int) -> dict[str, object]:
    every = [{"match": {"terms": "alpha", "column": "txt"}}] * texts
    return {"structured_query": {"query": {"boolean": {"must": every, "should": [], "must_not": []}}}}


@pytest.mark.parametrize(
    ("fits", "too_much"),
    [
        pytest.param(_in_columns(32), _in_columns(33), id="columns"),
        pytest.param(_for_all_of(32), _for_all_of(33), id="conditions"),
        pytest.param(_for_words("alpha " * 100), _for_words("alpha " * 200), id="words"),
        pytest.param(_for_words("alpah " * 5, fuzziness=2), _for_words("alpah " * 20, fuzziness=2), id="misspelled-words"),
    ],
)
def test_a_text_query_that_could_exhaust_the_process_is_refused_before_lance_runs_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, fits: dict[str, object], too_much: dict[str, object]
) -> None:
    monkeypatch.setattr("catalog.core.text_query_bounds.request_budget_bytes", lambda: 100 << 20)

    found, refused = (client.post("/v1/table/lance_catalog$wide$t/query", json={"k": 3, "vector": {}, "full_text_query": text}) for text in (fits, too_much))

    assert (found.status_code, refused.status_code) == (200, 400), (found.text[:300], refused.text[:300])
    assert refused.json()["code"] == 13
    assert pa.ipc.open_file(found.content).read_all().num_rows == 3


def test_texts_that_must_all_match_are_joined_only_over_rows_an_index_covers(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Past the rows that fit in memory, the caller is told to index the column."""
    monkeypatch.setattr("catalog.core.text_query_bounds.request_budget_bytes", lambda: 2 << 20)
    rows = pa.table({"id": pa.array(range(5_000), pa.int64()), "txt": ["alpha beta"] * 5_000})
    assert client.post("/v1/table/lance_catalog$wide$many/create", content=encode_arrow_stream(rows), headers=_ARROW).status_code == 200
    every = [{"match": {"terms": word, "column": "txt"}} for word in "ab"] * 8
    query = {"boolean": {"must": every, "should": [], "must_not": []}}

    def asked() -> tuple[int, str]:
        answer = client.post("/v1/table/lance_catalog$wide$many/query", json={"k": 3, "vector": {}, "full_text_query": {"structured_query": {"query": query}}})
        return answer.status_code, answer.json()["detail"] if answer.status_code != 200 else ""

    without = asked()
    location = client.post("/v1/table/lance_catalog$wide$many/describe", json={}).json()["location"]
    lance.dataset(location).create_scalar_index("txt", "INVERTED")

    assert (without[0], "index the column" in without[1], asked()) == (400, True, (200, "")), without


_SEARCH = {"k": 3, "vector": {"single_vector": [0.0] * _DIM}, "vector_column": "vec", "columns": {"column_names": ["id"]}}


@pytest.mark.parametrize(
    ("asked", "pages"),
    [
        pytest.param({}, [[0, 1, 2], [3, 4, 5], [6, 7]], id="no-filter"),
        pytest.param({"filter": "id % 4 != 1", "prefilter": True}, [[0, 2, 3], [4, 6, 7], []], id="filtered-before-the-search"),
        pytest.param({"ef": 6, "refine_factor": 2}, [[0, 1, 2], [3, 4, 5], [6, 7]], id="an-ef-of-one-refined-page"),
    ],
)
def test_the_pages_of_a_vector_search_follow_each_other(client: TestClient, asked: dict[str, object], pages: list[list[int]]) -> None:
    """The index is of the kind that reads `ef`, and refuses one below the rows it is to find."""
    location = client.post("/v1/table/lance_catalog$wide$t/describe", json={}).json()["location"]
    lance.dataset(location).create_index("vec", "IVF_HNSW_SQ", num_partitions=1)

    answers = [client.post("/v1/table/lance_catalog$wide$t/query", json={**_SEARCH, "offset": offset, **asked}) for offset in (0, 3, 6)]

    assert [answer.status_code for answer in answers] == [200] * 3, [answer.text[:300] for answer in answers]
    assert [pa.ipc.open_file(answer.content).read_all()["id"].to_pylist() for answer in answers] == pages


@pytest.mark.parametrize(
    ("columns", "answer"),
    [
        pytest.param({"column_names": ["id", "_distance"]}, {"id": [0, 1, 2], "_distance": [0.0, 1024.0, 4096.0]}, id="by-name"),
        pytest.param(
            {"column_aliases": {"n": "id", "near": "1 - _distance"}},
            {"n": [0, 1, 2], "near": [1.0, -1023.0, -4095.0], "_distance": [0.0, 1024.0, 4096.0]},
            id="in-an-expression",
        ),
    ],
)
def test_a_search_answers_the_distance_among_the_columns_asked_for(client: TestClient, columns: dict[str, object], answer: dict[str, list[float]]) -> None:
    """Lance adds the column to the answer of a vector search, so the size limit finds none of that name in the table."""
    asked = {**_SEARCH, "columns": columns}

    found, analyzed = (client.post(f"/v1/table/lance_catalog$wide$t/{door}", json=asked) for door in ("query", "analyze_plan"))

    assert (found.status_code, analyzed.status_code) == (200, 200), (found.text[:300], analyzed.text[:300])
    assert pa.ipc.open_file(found.content).read_all().to_pydict() == answer


def test_a_vector_search_that_would_lose_rows_between_its_pages_is_refused(client: TestClient) -> None:
    """Without `prefilter` Lance filters the rows it found, and then skips the offset among those left."""
    refused = client.post("/v1/table/lance_catalog$wide$t/query", json={**_SEARCH, "offset": 3, "filter": "id % 4 != 1"})

    assert (refused.status_code, refused.json()["code"]) == (400, 13), refused.text
    assert "send `prefilter: true`" in refused.json()["detail"]

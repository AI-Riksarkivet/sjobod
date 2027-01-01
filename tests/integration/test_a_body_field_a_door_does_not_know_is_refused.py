"""A door refuses a body field it does not define, and changes nothing.

The spec's generated models drop one, so an update with a misspelt `predicate` would change every row, and a delete with
a misspelt `branch` would delete from main.
"""

from typing import Any, get_args

import lance
import pyarrow as pa
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from lance_namespace import InvalidInputError
from pydantic import BaseModel

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream
from services.catalog.tests.router_walk import PARAM, mounted


_TABLE = "lance_catalog$g1$t"


def _refused(client: TestClient, method: str, path: str, body: dict[str, Any]) -> tuple[int, object, list[str]]:
    """The status and code of the answer, and the fields its errors name."""
    answer = client.request(method, path, json=body)
    problem = answer.json() if answer.content else {}
    problem = problem if isinstance(problem, dict) else {}
    return answer.status_code, problem.get("code"), [error["field"] for error in problem.get("errors", [])]


def _takes_a_model(route: APIRoute) -> bool:
    kind = route.body_field.field_info.annotation if route.body_field else None
    return any(isinstance(part, type) and issubclass(part, BaseModel) for part in (kind, *get_args(kind)))


def _filled(path: str) -> str:
    """`path` with an id in it that its door can read."""
    named = _TABLE if "/table/" in path else "lance_catalog$g1" if "/namespace/" in path else "x"
    return PARAM.sub(lambda param: named if param[1] == "id" else "x", path)


def test_every_door_that_reads_a_model_refuses_a_field_the_model_lacks(real_ns_client: TestClient) -> None:
    doors = {
        f"{method} {path}": _refused(real_ns_client, method, _filled(path), {"no_such_field": True})
        for path, route in mounted()
        if _takes_a_model(route)
        for method in route.methods or ()
    }

    assert len(doors) > 50, "the walk found too few doors to mean anything"
    silent = {door: answer for door, answer in doors.items() if answer[:2] != (400, InvalidInputError.code) or "body.no_such_field" not in answer[2]}
    assert silent == {}


@pytest.mark.parametrize(
    ("door", "body", "field"),
    [
        pytest.param("update", {"updates": [["v", "'z'"]], "predcate": "id = 1"}, "body.predcate", id="a-misspelt-predicate"),
        pytest.param("alter_columns", {"alterations": [{"path": "v", "rename": "w", "nulable": True}]}, "body.alterations.0.nulable", id="inside-a-list"),
        # The map of metadata may be the body itself, so this door has no model.
        pytest.param("schema_metadata/update", {"metadata": {"k": "v"}, "brnach": "dev"}, "body.brnach", id="beside-the-metadata"),
        pytest.param("schema_metadata/update", {"metadata": {"k": "v"}, "branch": 7}, "body.branch", id="a-branch-that-is-not-text"),
    ],
)
def test_a_request_with_an_unknown_field_changes_nothing(real_ns_client: TestClient, door: str, body: dict[str, Any], field: str) -> None:
    client = real_ns_client
    assert client.post("/v1/namespace/lance_catalog$g1/create", json={}).status_code == 200
    rows = pa.table({"id": pa.array([1, 2], pa.int64()), "v": ["a", "b"]})
    assert client.post(f"/v1/table/{_TABLE}/create", content=encode_arrow_stream(rows), headers={"content-type": ARROW_STREAM_MEDIA_TYPE}).status_code == 200
    location = client.post(f"/v1/table/{_TABLE}/describe", json={}).json()["table_uri"]
    version = lance.dataset(location).version

    refused = _refused(client, "POST", f"/v1/table/{_TABLE}/{door}", body)

    assert (refused, lance.dataset(location).version) == ((400, InvalidInputError.code, [field]), version)

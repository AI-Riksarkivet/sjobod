"""A table is deregistered while a write to it is served. The write commits nothing, and its refusal names the table."""

from collections.abc import Callable
from typing import Any

import lance
import pytest

from catalog.services import table_claims
from tests.governed_catalog import ARROW_STREAM_MEDIA_TYPE, ROWS, GovernedCatalog


TABLE = "lance_catalog$db$t"


@pytest.fixture(autouse=True)
def _files_its_commits(monkeypatch: pytest.MonkeyPatch) -> None:
    """As the chart runs it: a door records that it is about to commit, so that a lost announcement is found."""
    monkeypatch.setenv("LANCE_COMMIT_RECONCILE_PERIOD_SECONDS", "86400")


@pytest.mark.parametrize(
    ("door", "body"),
    [
        pytest.param("insert", {"content": ROWS, "headers": {"Content-Type": ARROW_STREAM_MEDIA_TYPE}}, id="an-append-lance-commits"),
        pytest.param("update", {"json": {"updates": [["id", "id + 1"]]}}, id="an-update-the-catalog-commits"),
    ],
)
def test_a_write_to_a_table_that_ended_meanwhile_names_it(
    governed_catalog: GovernedCatalog, monkeypatch: pytest.MonkeyPatch, door: str, body: dict[str, Any]
) -> None:
    """The caller knows the name it sent, and not the uuid the catalog keeps the table under."""
    assert governed_catalog.create_in_the_estate("alice", "db").status_code == 200
    governed_catalog.create_table("alice", TABLE)
    location = governed_catalog.ok(f"/v1/table/{TABLE}/describe", "alice", json={})["location"]
    file_pending: Callable[[table_claims.DoorTable], None] = table_claims.DoorTable.file_pending_commit
    ended: list[str] = []

    def _once_it_ended(table: table_claims.DoorTable) -> None:
        if not ended:
            ended.append(TABLE)
            governed_catalog.ok(f"/v1/table/{TABLE}/deregister", "alice", json={})
        file_pending(table)

    monkeypatch.setattr(table_claims.DoorTable, "file_pending_commit", _once_it_ended)

    governed_catalog.act_as("alice")
    refused = governed_catalog.client.post(f"/v1/table/{TABLE}/{door}", **body)

    assert (refused.status_code, refused.json()["detail"], lance.dataset(location).version) == (
        409,
        f"table {TABLE} ended while this request was being served; describe it and retry",
        1,
    )

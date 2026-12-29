"""Maintenance leaves a table alone when the catalog answers that it holds no such table.

A table may be dropped into the trash while its pass runs, and a cleanup then would destroy the history that an undrop
restores. The catalog's own app answers here.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import lance
import psycopg
import pyarrow as pa
import pytest
import respx
from fastapi.testclient import TestClient
from psycopg import sql
from tests.exported_points import Exported
from tests.postgres_server import ROLES, PostgresDatabase
from tests.vend_answers import vended

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream
from lakehouse.database import SCHEMA, Database
from lakehouse.records.maintenance_due import DueRecord
from maintenance.core import metrics
from maintenance.core.config import MaintenanceSettings
from maintenance.services import table_pass
from maintenance.services.expiry import DatasetResult
from maintenance.services.plan import DatasetPlan
from maintenance.services.table_pass import TableTask, run_table_pass
from tests import seeding


CATALOG = "http://catalog.test"
TABLE_ID = "lance_catalog$acme-bronze$events"
RENAMED_ID = "lance_catalog$acme-bronze$renamed"
#: Keep only the newest version, so a cleanup that runs is visible as a version count.
CLEANUP_EVERYTHING = DatasetPlan(older_than=timedelta(0), retain_versions=1)


pytestmark = pytest.mark.usefixtures("catalog_calls_carry_no_identity")


def _execute(catalog: TestClient, maintain_one: Callable[..., DatasetResult], uri: str, **named: str) -> tuple[DatasetResult, list[tuple[int, object]]]:
    """One dataset's pass, and what the catalog answered to each request for a credential.

    `named` may carry the `table_id` the dataset had when its pass was planned.
    """
    answers: list[tuple[int, object]] = []

    def _forward(request: httpx.Request) -> httpx.Response:
        answered = catalog.post(request.url.raw_path.decode(), content=request.content, headers={"content-type": "application/json"})
        answers.append((answered.status_code, answered.json().get("code")))
        return httpx.Response(answered.status_code, content=answered.content, headers={"content-type": answered.headers["content-type"]})

    settings = MaintenanceSettings.model_validate({"s3_bucket": "lake", "catalog_url": CATALOG, "min_versions_to_expire": 1})
    with respx.mock() as router:
        router.post(url__startswith=f"{CATALOG}/management/v1/table/").mock(side_effect=_forward)
        result = maintain_one(uri, settings, plan=CLEANUP_EVERYTHING, **named)
    return result, answers


def _assert_left_alone(result: Any, uri: str, refused_added: list[tuple[int, dict[str, Any] | None]]) -> None:
    assert (result.error, result.refused_by) == (None, "table_not_governed"), (result.error, result.error_type, result.refused_by)
    assert result.refused, f"the refusal carries no reason: {result.refused!r}"
    assert refused_added == [(1, {"lance.maintenance.refused_by": "table_not_governed"})], f"the refusal did not reach the refused counter: {refused_added}"
    assert len(lance.dataset(uri).versions()) == 6, "a table the catalog does not govern had its versions cleaned up"


def test_a_dataset_named_as_a_table_the_catalog_does_not_hold_is_left_alone(
    *, catalog: TestClient, tmp_path: Path, maintain_one: Callable[..., DatasetResult], refused_added: list[tuple[int, dict[str, Any] | None]]
) -> None:
    uri = str(tmp_path / "loose" / "ghost.lance")
    for i in range(6):
        lance.write_dataset(pa.table({"id": pa.array(range(i * 10, (i + 1) * 10), pa.int64())}), uri, mode="create" if i == 0 else "append")

    result, answers = _execute(catalog=catalog, maintain_one=maintain_one, uri=uri, table_id="lance_catalog$acme-bronze$ghost")

    # pylance answers TableNotFound for a table in an unknown namespace only when the root holds a `__manifest`.
    assert answers == [(404, 4)], f"the door did not answer TableNotFound: {answers}"
    _assert_left_alone(result, uri, refused_added)


#: What happens to the table, given the catalog's app, its database's address and the table's uuid.
type Happening = Callable[[TestClient, str, str], None]


def _nothing(_catalog: TestClient, _database_url: str, _uuid: str) -> None:
    """The table stands as its pass read it."""


def _asked(door: str, body: dict[str, str]) -> Happening:
    """Somebody asks the catalog for `door` on the table."""

    def _ask(catalog: TestClient, _database_url: str, _uuid: str) -> None:
        answered = catalog.post(f"/v1/table/{TABLE_ID}/{door}", json=body)
        assert answered.status_code == 200, answered.text

    return _ask


def _owes_a_rename(_catalog: TestClient, database_url: str, uuid: str) -> None:
    seeding.owe_table_step(database_url, uuid, step="rename", by=str(uuid4()))


def _rows_unreadable(_catalog: TestClient, database_url: str, _uuid: str) -> None:
    with psycopg.connect(database_url, autocommit=True) as owner:
        owner.execute(sql.SQL("REVOKE SELECT ON {} FROM {}").format(sql.Identifier(SCHEMA, "governed_objects"), sql.Identifier(ROLES.maintenance)))


@pytest.fixture
def exported(monkeypatch: pytest.MonkeyPatch) -> Exported:
    """What the worker exports of the counts that the alerts on a table's pass read."""
    exported = Exported()
    for instrument, name in (("_tables_parked", "parked"), ("_failed", "failed")):
        monkeypatch.setattr(metrics, instrument, exported.meter.create_counter(name))
    return exported


@pytest.mark.parametrize(
    ("before", "at_the_door", "door", "refused_by", "told", "then"),
    [
        pytest.param(_nothing, _nothing, "credentials", "vend_denied", "maintenance_vend_denied", (None, [TABLE_ID]), id="stands"),
        pytest.param(_nothing, _rows_unreadable, "credentials", "vend_denied", "maintenance_vend_denied", None, id="its-row-cannot-be-read"),
        pytest.param(_nothing, _asked("drop", {}), "credentials", "table_not_governed", None, ("trashed", []), id="dropped"),
        pytest.param(_nothing, _asked("rename", {"new_table_name": "renamed"}), "credentials", "table_not_governed", None, (None, [RENAMED_ID]), id="renamed"),
        pytest.param(_nothing, _asked("deregister", {}), "credentials", "table_not_governed", None, ("gone", []), id="deregistered"),
        pytest.param(_owes_a_rename, _nothing, "credentials", "vend_denied", None, (None, [TABLE_ID]), id="a-rename-is-under-way"),
        pytest.param(_nothing, _asked("drop", {}), "maintenance/disarm", "table_not_governed", None, ("trashed", []), id="dropped-after-its-vend"),
    ],
)
def test_a_refused_table_is_parked_only_while_it_stands_as_its_pass_read_it(  # noqa: PLR0913 — the fixtures and the case
    *,
    catalog: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    exported: Exported,
    maintenance_database: Database,
    catalog_database: PostgresDatabase,
    before: Happening,
    at_the_door: Happening,
    door: str,
    refused_by: str,
    told: str | None,
    then: tuple[str | None, list[str]] | None,
) -> None:
    """An alert tells an operator to give maintenance its grant on a parked table. Nobody has to act on a table that was
    dropped or renamed while its pass ran: the next pass finds it in the trash, gone or under its new name.

    `told` is the warning about a parked table, and `then` how the next pass ends and which tables it asks for.
    """
    assert catalog.post("/v1/namespace/lance_catalog$acme-bronze/create", json={}).status_code == 200
    rows = encode_arrow_stream(pa.table({"id": pa.array(range(10), pa.int64())}))
    created = catalog.post(f"/v1/table/{TABLE_ID}/create", content=rows, headers={"content-type": ARROW_STREAM_MEDIA_TYPE})
    assert created.status_code == 200, created.text
    uri = str(catalog.post(f"/v1/table/{TABLE_ID}/describe", json={}).json()["location"])
    for i in range(1, 6):
        lance.write_dataset(pa.table({"id": pa.array(range(i * 10, (i + 1) * 10), pa.int64())}), uri, mode="append")
    if door != "credentials":
        lance.dataset(uri).update_config({"lance.auto_cleanup.interval": "1000", "lance.auto_cleanup.older_than": "7d"})
    versions = [version["version"] for version in lance.dataset(uri).versions()]
    row = seeding.table_at(catalog_database.url, uri)
    assert row is not None, "the create left no row for the table"
    seeding.put_due(catalog_database.url, DueRecord(table=TABLE_ID, uuid=row.uuid, location=uri, version=1, evaluated_at=datetime.now(UTC)))
    before(catalog, catalog_database.url, row.uuid)
    asked: list[str] = []

    def _answer(request: httpx.Request, table: str, at: str) -> httpx.Response:
        if at != door:
            return httpx.Response(200, json=vended({"aws_access_key_id": "test", "aws_secret_access_key": "test"}, location=uri))
        asked.append(table)
        if len(asked) == 1:
            at_the_door(catalog, catalog_database.url, row.uuid)
        if refused_by == "vend_denied":
            return httpx.Response(403, json={"code": 15, "detail": f"permission denied: can_maintain on table:{table}"})
        answered = catalog.post(request.url.raw_path.decode(), content=request.content, headers={"content-type": "application/json"})
        return httpx.Response(answered.status_code, content=answered.content, headers={"content-type": answered.headers["content-type"]})

    settings = MaintenanceSettings.model_validate({"s3_bucket": "lake", "catalog_url": CATALOG, "min_versions_to_expire": 1})
    monkeypatch.setattr(MaintenanceSettings, "catalog_root", str(tmp_path / "catalog"))
    monkeypatch.setattr(table_pass, "resolve_plan", lambda *_a, **_k: CLEANUP_EVERYTHING.model_copy())
    task, now = TableTask(uuid=row.uuid, location=uri), datetime.now(UTC)
    caplog.set_level("INFO", logger=table_pass.__name__)
    with respx.mock() as router:
        router.post(url__regex=rf"^{CATALOG}/management/v1/table/(?P<table>[^/]+)/(?P<at>credentials|maintenance/disarm)").mock(side_effect=_answer)
        passed = run_table_pass(task, settings, database=maintenance_database, now=now)
        lines = [(line.levelname, line.getMessage(), line.__dict__["table_id"]) for line in caplog.records if "reason" in line.__dict__]
        parked, failed = exported.points("parked"), exported.points("failed")
        asked_first = len(asked)
        after = run_table_pass(task, settings, database=maintenance_database) if then is not None else None

    assert [(result.refused_by, result.error) for result in passed.results] == [(refused_by, None)]
    assert lines == [("WARNING", told, TABLE_ID) if told else ("INFO", "maintenance_table_changed_mid_pass", TABLE_ID)]
    assert (parked, failed) == ([({"lance.maintenance.refused_by": refused_by}, 1)] if told else [], [])
    assert passed.next_due == now + timedelta(seconds=settings.retry_seconds)
    assert [version["version"] for version in lance.dataset(uri).versions()] == versions, "a refused table lost versions"
    if after is not None:
        assert (after.ended, asked[asked_first:]) == then
        assert after.ended is None or seeding.read_due(catalog_database.url, row.uuid) is None, "a table that is gone was left on the due list"

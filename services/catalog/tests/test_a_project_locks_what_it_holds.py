"""A project's locks: who manages them, where they lie, whom they let in, and what a stopped request leaves.

`root` administers the estate, `ann` the project, and `maud` manages its locks. `owen` owns the table and `rita` reads it.
"""

import asyncio
import logging
import math
import threading
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from contextvars import Context
from datetime import UTC, datetime, timedelta
from functools import partial
from itertools import count
from typing import Any

import boto3
import httpx
import lance
import psycopg
import pyarrow as pa
import pytest
import router_walk
from fastapi.concurrency import run_in_threadpool
from fastapi.testclient import TestClient
from lance_namespace import ConcurrentModificationError, LanceNamespace, ServiceUnavailableError
from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientCheckRequest
from openfga_sdk.exceptions import ApiException
from openfga_sdk.models.consistency_preference import ConsistencyPreference
from sqlalchemy import text
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.api import lock_repair, lock_steps, owed_steps
from catalog.api.authz import link_repair, object_grants
from catalog.api.dependencies import Resolver, get_vendor
from catalog.api.security import authenticate
from catalog.api.ticks import Tick
from catalog.api.timers import LOCK_REPAIR_TIMER, catalog_timers
from catalog.api.v1.endpoints import access_admin, labels, namespaces, projects
from catalog.core.config import get_settings
from catalog.services import locks, namespace_subtrees, row_locks, source_edges, trashing
from catalog.services.request_lease import LEASE
from catalog.services.tables import rename, retirement
from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE
from lakehouse.governed import fga_ids, fga_writes
from lakehouse.governed.audit import AUDIT_LOGGER
from lakehouse.governed.machine_identity import ServicePrincipal
from lakehouse.governed.principal import Principal
from lakehouse.storage.credential import StoreCredentialUnavailableError
from tests import seeding
from tests.app_state import app_of
from tests.catalog_sessions import end_open_transactions, until_waiting_on_a_lock
from tests.control_emitter_double import ControlEmitterDouble
from tests.database_statements import statements_naming
from tests.exported_points import Exported
from tests.governed_catalog import CATALOG_ACCOUNT, ROWS, GovernedCatalog
from tests.postgres_server import PostgresDatabase
from tests.vendor_double import RecordingVendor


PROJECT = "project:acme"
LOCKS = "/management/v1/projects/acme"
MANAGERS = f"{LOCKS}/lock-managers"
SALES, ORDERS = "wh-acme$sales", "wh-acme$sales$orders"
_ARROW = {"Content-Type": ARROW_STREAM_MEDIA_TYPE}

type Administered = tuple[GovernedCatalog, ControlEmitterDouble]


@pytest.fixture
def estate(administered: Administered, caplog: pytest.LogCaptureFixture) -> Administered:
    catalog, told = administered
    catalog.ok("/management/v1/projects", "root", json={"id": "acme"})
    catalog.serve_warehouse({"id": "wh-acme", "project": "acme", "delete_profile": {"mode": "soft", "grace_days": 7}})
    catalog.store.write((PROJECT, "project", "warehouse:wh-acme"), (catalog.person("ann"), "admin", PROJECT))
    catalog.ok(f"/v1/namespace/{SALES}/create", "root", json={})
    catalog.create_table("root", ORDERS)
    for person, rung in (("owen", "owner"), ("rita", "reader")):
        catalog.ok(f"/management/v1/table/{ORDERS}/access/grant", "root", json={"user": f"dex~{person}", "relation": rung})
    told.events.clear()
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    return administered


def _send(catalog: GovernedCatalog, user: str, method: str, path: str, body: dict[str, Any] | None = None) -> Any:  # noqa: ANN401 — an httpx Response
    return catalog.client.request(method, path, json=body, headers=catalog.bearer(user))


def _refused(answer: Any) -> tuple[int, int | None]:  # noqa: ANN401 — an httpx Response
    return answer.status_code, answer.json().get("code")


def _managers(answer: Any) -> list[str]:  # noqa: ANN401 — an httpx Response
    assert answer.status_code == 200, answer.text
    return [manager["principal"] for manager in answer.json()["managers"]]


def test_the_last_manager_of_a_placed_lock_stays_unless_they_leave_the_estate(
    estate: Administered, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog, told = estate
    maud, mina = {"principal": "dex~maud"}, {"principal": "dex~mina"}
    manages = (catalog.person("maud"), "lock_manager", PROJECT)

    assert _refused(_send(catalog, "ann", "PUT", MANAGERS, maud)) == (403, 15), "a project's admin appoints no lock manager"
    for _ in ("appointed", "asked again"):
        assert _managers(_send(catalog, "root", "PUT", MANAGERS, maud)) == ["dex~maud"]
    assert manages in catalog.store.tuples()
    assert _managers(_send(catalog, "root", "DELETE", MANAGERS, maud)) == [], "a project whose locks lie nowhere needs no manager"
    assert manages not in catalog.store.tuples()
    assert [(e.action, e.object_id, e.extra["relation"], e.extra["subject"], e.actor) for e in told.events] == [
        (action, PROJECT, "lock_manager", "user:dex~maud", "user:dex~root") for action in ("grant_added", "grant_revoked")
    ]

    holders = f"{_locked(catalog)}/holders"
    assert _refused(_send(catalog, "root", "PUT", holders, {"role": "cleared", "principal": "dex~root"})) == (403, 15), "only a lock manager clears"
    assert _send(catalog, "maud", "PUT", holders, mina | {"role": "cleared"}).status_code == 200
    assert _refused(_send(catalog, "root", "DELETE", MANAGERS, maud)) == (409, 14), "one the lock lets in does not manage it"
    with monkeypatch.context() as patched:
        patched.setattr(lock_steps.fga_writes, "write_tuples", _stops)
        assert _refused(_send(catalog, "root", "PUT", MANAGERS, mina)) == (503, 17)
    assert _refused(_send(catalog, "root", "DELETE", MANAGERS, maud)) == (409, 14), "one OpenFGA does not know of manages nothing yet"
    with monkeypatch.context() as patched:
        patched.setattr(lock_steps, "_is_told", _stops)
        assert _refused(_send(catalog, "root", "PUT", MANAGERS, mina)) == (503, 17)
    assert _managers(_send(catalog, "root", "PUT", MANAGERS, mina)) == ["dex~maud", "dex~mina"]
    assert _managers(_send(catalog, "root", "DELETE", MANAGERS, mina)) == ["dex~maud"]

    left = _send(catalog, "root", "DELETE", "/management/v1/access/principals/dex~maud")
    assert (left.status_code, left.json()["projects_without_lock_manager"]) == (200, ["acme"])
    assert manages not in catalog.store.tuples()
    assert _managers(_send(catalog, "root", "GET", MANAGERS)) == []
    [recorded] = [r.__dict__ for r in caplog.records if r.__dict__.get("audit.action") == "principal_delete"]
    assert recorded["audit.projects_without_lock_manager"] == "acme"
    again = _send(catalog, "root", "DELETE", "/management/v1/access/principals/dex~maud")
    assert (again.status_code, again.json()["projects_without_lock_manager"]) == (200, ["acme"]), "a repeat answers what is still to do"
    assert _refused(_send(catalog, "root", "PUT", MANAGERS, maud)) == (409, 14), "one who left is given nothing again"

    catalog.store.write((catalog.person("gitops"), "operator", "estate:sjobod"))
    assert _refused(_send(catalog, "gitops", "PUT", MANAGERS, mina)) == (403, 15), "who declares the tenants declares no lock by it"
    catalog.store.write((catalog.person("gitops"), "lock_operator", "estate:sjobod"))
    assert _managers(_send(catalog, "gitops", "PUT", MANAGERS, mina)) == ["dex~mina"]
    alarms = [(r.__dict__["user"], r.__dict__["by"]) for r in caplog.records if r.message == "lock_manager_appointed_by_hand"]
    assert alarms == [(f"user:dex~{name}", "dex~root") for name in ("maud", "maud", "mina", "mina")], (
        "each time by hand, the one that stopped too, and not git's"
    )


def _define(catalog: GovernedCatalog, user: str, *, locked: bool = True, **body: Any) -> Any:  # noqa: ANN401 — an httpx Response
    asked = {"name": "pii", "scope": ["table", "namespace"], "kind": "marker", "locked": locked} | body
    return _send(catalog, user, "POST", f"{LOCKS}/labels/define", asked)


def _locked_by_maud(catalog: GovernedCatalog) -> str:
    """Appoint `maud` and define the lock `pii`, and answer it as OpenFGA names it."""
    assert _managers(_send(catalog, "root", "PUT", MANAGERS, {"principal": "dex~maud"})) == ["dex~maud"]
    defined = _define(catalog, "maud")
    assert (defined.status_code, defined.json().get("locked")) == (200, True), defined.text
    return f"lock:{defined.json()['uuid']}"


def test_a_tables_owner_cannot_take_a_lock_off(estate: Administered, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog, told = estate
    lock = _locked_by_maud(catalog)
    switched_on = {(PROJECT, "project", lock), ("user:*", "everyone", lock)}
    assert switched_on <= catalog.store.tuples()
    assert (told.events[-1].action, told.events[-1].extra) == ("label_defined", {"project": "acme", "name": "pii", "locked": True})

    label = f"/management/v1/table/{ORDERS}/labels"
    assert _refused(_send(catalog, "owen", "POST", f"{label}/set", {"name": "pii"})) == (400, 13)
    assert _refused(_send(catalog, "owen", "POST", f"{label}/remove", {"name": "pii"})) == (400, 13)
    assert [one["name"] for one in catalog.ok(f"{label}/describe", "owen", json={})["available"]] == [], "a lock is no label to attach"

    assert _refused(_define(catalog, "ann", description="mine")) == (403, 15), "a project's admin is no lock manager"
    assert _refused(_define(catalog, "ann", locked=False)) == (403, 15)
    assert _refused(_send(catalog, "ann", "POST", f"{LOCKS}/labels/pii/delete")) == (403, 15)
    assert _refused(_define(catalog, "maud", name="team", locked=False)) == (403, 15), "a lock manager is no admin of the project"
    assert _refused(_define(catalog, "maud", locked=False)) == (400, 13), "a lock never becomes a label"
    assert _refused(_define(catalog, "maud", name="bare", scope=["table"])) == (400, 13)
    assert _define(catalog, "ann", name="team", locked=False).status_code == 200
    assert _refused(_define(catalog, "maud", name="team")) == (400, 13), "a label never becomes a lock"
    for user, relation, obj in (
        (catalog.person("owen"), "cleared", lock),
        (catalog.person("owen"), "lock_manager", PROJECT),
        (lock, "lock", f"table:{catalog.uuid('table', ORDERS, 'root')}"),
    ):
        written = _send(catalog, "root", "POST", "/management/v1/access/tuples", {"user": user, "relation": relation, "object": obj})
        assert _refused(written) == (403, 15), relation

    renamed = _define(catalog, "maud", name="personal", renamed_from="pii")
    assert (renamed.status_code, f"lock:{renamed.json()['uuid']}") == (200, lock)
    assert [one["name"] for one in _send(catalog, "maud", "GET", f"{LOCKS}/labels").json()] == ["personal", "team"]
    assert _send(catalog, "maud", "PUT", f"{LOCKS}/locks/personal/holders", {"role": "cleared", "principal": "dex~rita"}).status_code == 200
    told.events.clear()
    admits = labels._definer
    deleted: list[int] = []

    async def _deleted_once_admitted(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's arguments
        admitted = await admits(*args, **kwargs)
        if not deleted:
            deleted.append(0)
            deleted[0] = (await run_in_threadpool(_send, catalog, "maud", "POST", f"{LOCKS}/labels/personal/delete")).status_code
        return admitted

    with monkeypatch.context() as patched:
        patched.setattr(labels, "_definer", _deleted_once_admitted)
        assert _refused(_define(catalog, "maud", name="personal", locked=False)) == (400, 13), "a lock manager makes no label, whatever became of the lock"
    assert deleted == [200]
    assert [one["name"] for one in _send(catalog, "ann", "GET", f"{LOCKS}/labels").json()] == ["team"]
    assert not switched_on & catalog.store.tuples()
    assert [(e.action, e.object_id, e.extra.get("subject")) for e in told.events] == [
        ("grant_revoked", lock, "user:dex~rita"),
        ("label_deleted", lock.replace("lock:", "label:"), None),
    ]


def _lies(catalog: GovernedCatalog) -> list[tuple[str, str, str]]:
    described = catalog.ok(f"/management/v1/table/{ORDERS}/labels/describe", "owen", json={})
    return [(lock["name"], lock["lies"], lock["state"]) for lock in described["locks"]]


def _reads(catalog: GovernedCatalog, user: str, table: str = ORDERS) -> bool:
    return _send(catalog, user, "POST", f"/v1/table/{table}/count_rows", {}).status_code == 200


def _tick(estate: Administered) -> owed_steps.OwedStepsTick:
    catalog, told = estate
    assert catalog.client.portal is not None
    return catalog.client.portal.call(owed_steps.tick, Tick(app_of(catalog.client), get_settings(), control=told))


def _a_minute_passes(database: PostgresDatabase) -> None:
    with psycopg.connect(database.url) as connection:
        for table in ("lock_places", "lock_holders"):
            connection.execute(f"UPDATE sjobod.{table} SET changed_at = changed_at - interval '1 minute'")


async def _stops(*_: object, **__: object) -> None:
    raise ServiceUnavailableError("the request stopped here")


async def _reads_nothing(*_: object, **__: object) -> AsyncGenerator[None]:
    await _stops()
    yield


@pytest.mark.parametrize("stopped_at", [pytest.param("write_tuples", id="before-openfga"), pytest.param("owe_control", id="after-openfga")])
@pytest.mark.parametrize("place", [pytest.param({"kind": "namespace", "id": SALES}, id="namespace"), pytest.param({"kind": "table", "id": ORDERS}, id="table")])
def test_a_place_or_a_lift_that_stopped_is_finished_within_a_minute(
    estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, place: dict[str, str], stopped_at: str
) -> None:
    catalog, told = estate
    places = f"{LOCKS}/locks/pii/places"
    lock = _locked_by_maud(catalog)
    lies = "own" if place["kind"] == "table" else "above"
    edge = (lock, "lock", f"{place['kind']}:{catalog.uuid(place['kind'], place['id'], 'root')}")
    stops = {"write_tuples": (lock_steps.fga_writes, ("write_tuples", "delete_tuples")), "owe_control": (lock_steps, ("owe_control",))}
    module, names = stops[stopped_at]

    assert _refused(_send(catalog, "ann", "PUT", places, place)) == (403, 15)
    assert _reads(catalog, "rita")
    for beneath in ("wh-acme$open", f"{SALES}$eu", f"{SALES}$eu$north"):
        catalog.ok(f"/v1/namespace/{beneath}/create", "root", json={})
    with monkeypatch.context() as patched:
        for name in names:
            patched.setattr(module, name, _stops)
        assert _refused(_send(catalog, "maud", "PUT", places, place)) == (503, 17)
    assert _lies(catalog) == [("pii", lies, "locking")]
    _a_minute_passes(catalog_database)
    assert _tick(estate).settled == 1
    assert edge in catalog.store.tuples()
    assert (_lies(catalog), _reads(catalog, "rita")) == ([("pii", lies, "locked")], False)
    assert _send(catalog, "maud", "PUT", places, place).status_code == 200, "a place that stands is answered again"
    lying = {
        namespace: [lock["lies"] for lock in catalog.ok(f"/management/v1/namespace/{namespace}/labels/describe", "root", json={})["locks"]]
        for namespace in ("wh-acme$open", f"{SALES}$eu$north")
    }
    assert lying == {"wh-acme$open": [], f"{SALES}$eu$north": ["above"] if place["kind"] == "namespace" else []}

    assert _refused(_send(catalog, "maud", "POST", f"{LOCKS}/labels/pii/delete")) == (409, 3)
    held = _send(catalog, "root", "DELETE", "/management/v1/warehouses/wh-acme?cascade=true")
    assert (_refused(held), held.json()["holds"]) == ((409, 3), ["pii"])
    assert _refused(_send(catalog, "ann", "DELETE", places, place)) == (403, 15)

    with monkeypatch.context() as patched:
        for name in names:
            patched.setattr(module, name, _stops)
        assert _refused(_send(catalog, "maud", "DELETE", places, place)) == (503, 17)
    assert _refused(_send(catalog, "maud", "PUT", places, place)) == (409, 14), "it is being lifted"
    _a_minute_passes(catalog_database)
    assert _tick(estate).settled == 1
    assert edge not in catalog.store.tuples()
    assert (_lies(catalog), _reads(catalog, "rita")) == ([], True)
    moved = [(e.action, e.object_id, e.extra["name"], e.extra["place"]) for e in told.events if e.action.startswith("lock_")]
    assert moved == [(action, lock.replace("lock:", "label:"), "pii", place["id"]) for action in ("lock_placed", "lock_lifted")]


def test_git_removes_only_what_it_declares_and_nobody_else_changes_that(estate: Administered) -> None:
    catalog, _ = estate
    catalog.store.write((catalog.person("gitops"), "lock_operator", "estate:sjobod"))
    sales, rita, maud = {"kind": "namespace", "id": SALES}, {"role": "cleared", "principal": "dex~rita"}, {"principal": "dex~maud"}
    assert _define(catalog, "gitops", name="early").status_code == 200
    assert _refused(_send(catalog, "gitops", "PUT", f"{LOCKS}/locks/early/places", sales)) == (409, 14), "nobody could lift it"

    door = _locked(catalog)
    assert _send(catalog, "maud", "PUT", f"{door}/holders", rita).status_code == 200
    kept = [(f"{door}/holders", rita, "maud"), (f"{door}/places", sales, "maud"), (MANAGERS, maud, "root")]

    def _marks() -> list[str | None]:
        lock = _send(catalog, "maud", "GET", door).json()
        managers = _send(catalog, "root", "GET", MANAGERS).json()["managers"]
        defined = [one for one in _send(catalog, "ann", "GET", f"{LOCKS}/labels").json() if one["name"] == "pii"]
        return [one.get("managed_by") for one in (*lock["cleared"], *lock["places"], *managers, *defined)]

    for path, body, _hand in kept:
        assert _send(catalog, "gitops", "DELETE", path, body).status_code == 200
    assert _marks() == [None] * 4, "git leaves what a hand made"
    for path, body, _hand in kept:
        assert _send(catalog, "gitops", "PUT", path, body).status_code == 200
    assert _define(catalog, "gitops").status_code == 200
    assert _marks() == ["git"] * 4
    assert _repair(estate) == {}, "what git declares raises no alarm"

    for path, body, hand in kept:
        assert [_refused(_send(catalog, hand, method, path, body)) for method in ("PUT", "DELETE")] == [(403, 15)] * 2, path
    assert _refused(_define(catalog, "maud", description="mine")) == (403, 15)
    assert _refused(_send(catalog, "maud", "POST", f"{LOCKS}/labels/pii/delete")) == (403, 15)
    for path, body, _hand in kept:
        assert _send(catalog, "gitops", "DELETE", path, body).status_code == 200
    assert _send(catalog, "gitops", "POST", f"{LOCKS}/labels/pii/delete").status_code == 200
    assert _managers(_send(catalog, "root", "GET", MANAGERS)) == []


def test_a_release_hands_a_lock_of_gits_to_the_lock_managers_and_unlocks_nothing(
    estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    catalog, _ = estate
    catalog.store.write((catalog.person("gitops"), "lock_operator", "estate:sjobod"), (catalog.person("tenants"), "operator", "estate:sjobod"))
    door, sales, table = f"{LOCKS}/locks/pii", {"kind": "namespace", "id": SALES}, {"kind": "table", "id": ORDERS}
    maud, mina, nora = ({"principal": f"dex~{name}"} for name in ("maud", "mina", "nora"))
    rita, erin = ({"role": "cleared", "principal": f"dex~{name}"} for name in ("rita", "erin"))
    assert _define(catalog, "gitops").is_success
    for path, body in ((MANAGERS, maud), (MANAGERS, mina), (f"{door}/places", sales), (f"{door}/holders", rita)):
        assert _send(catalog, "gitops", "PUT", path, body).is_success, path
    with monkeypatch.context() as patched:
        patched.setattr(lock_steps.fga_writes, "write_tuples", _stops)
        for path, body in ((MANAGERS, nora), (f"{door}/places", table), (f"{door}/holders", erin)):
            assert _send(catalog, "gitops", "PUT", path, body).status_code == 503, path
        patched.setattr(lock_steps.fga_writes, "delete_tuples", _stops)
        assert _send(catalog, "gitops", "DELETE", f"{door}/holders", rita).status_code == 503

    def release(user: str, *managers: str, lock: str = "pii") -> Any:  # noqa: ANN401 — an httpx Response
        return _send(catalog, user, "POST", f"{LOCKS}/locks/{lock}/release", {"managers": [f"dex~{name}" for name in managers]})

    def marks() -> dict[str, str | None]:
        lock, managers = _send(catalog, "maud", "GET", door).json(), _send(catalog, "root", "GET", MANAGERS).json()["managers"]
        rows = {one.get("principal") or one["id"]: one.get("managed_by") for one in (*lock["places"], *lock["cleared"], *managers)}
        return rows | {"pii": lock["definition"].get("managed_by")}

    held = catalog.store.tuples()
    assert [_refused(release(user, "maud")) for user in ("maud", "root", "ann", "tenants")] == [(403, 15)] * 4
    assert _refused(release("gitops", "maud", lock="none")) == (404, 1)
    assert _refused(release("gitops", "maud", "nora")) == (409, 14), "her appointment would be told as one by hand"
    assert set(marks().values()) == {"git"}, "a refused release changes nothing"
    for _ in ("released", "sent again"):
        assert release("gitops", "maud", "nobody").status_code == 200
    assert marks() == dict.fromkeys((SALES, ORDERS, "dex~rita", "dex~erin", "dex~maud", "pii")) | {"dex~mina": "git", "dex~nora": "git"}
    assert catalog.store.tuples() == held
    told = [(r.__dict__["audit.resource"], r.__dict__.get("audit.grantee")) for r in caplog.records if r.__dict__.get("audit.change") == "release"]
    lock = f"lock:{_send(catalog, 'maud', 'GET', door).json()['definition']['uuid']}"
    assert told == [(lock, None), (PROJECT, "dex~maud"), (lock, None)]

    _a_minute_passes(catalog_database)
    assert _tick(estate).settled == 4, "what was under way is finished"
    assert not [r for r in caplog.records if r.message == "lock_manager_appointed_by_hand"], "git appointed them all"
    for path, body in ((f"{door}/places", sales), (f"{door}/places", table), (f"{door}/holders", erin)):
        assert _send(catalog, "maud", "DELETE", path, body).status_code == 200, path
    assert marks() == {"dex~maud": None, "pii": None, "dex~mina": "git", "dex~nora": "git"}
    assert _send(catalog, "maud", "POST", f"{LOCKS}/labels/pii/delete").status_code == 200
    assert _managers(_send(catalog, "root", "DELETE", MANAGERS, maud)) == ["dex~mina", "dex~nora"]


def _clear_root(catalog: GovernedCatalog, door: str) -> None:
    """Let `root` past the lock, who otherwise could neither drop nor restore what it lies on."""
    assert _send(catalog, "maud", "PUT", f"{door}/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200


@pytest.mark.parametrize(("change", "left"), [pytest.param("PUT", "locked", id="place"), pytest.param("DELETE", None, id="lift")])
def test_an_undrop_in_the_middle_of_a_step_leaves_the_namespace_as_the_step_says(
    estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, change: str, left: str | None
) -> None:
    catalog, _ = estate
    lock = _locked_by_maud(catalog)
    door, sales = f"{LOCKS}/locks/pii", {"kind": "namespace", "id": SALES}
    edge = (lock, "lock", f"namespace:{catalog.uuid('namespace', SALES, 'root')}")
    _clear_root(catalog, door)
    if change == "DELETE":
        assert _send(catalog, "maud", "PUT", f"{door}/places", sales).status_code == 200
    with monkeypatch.context() as patched:
        for name in ("write_tuples", "delete_tuples"):
            patched.setattr(lock_steps.fga_writes, name, _stops)
        assert _refused(_send(catalog, "maud", change, f"{door}/places", sales)) == (503, 17)
    catalog.ok(f"/v1/namespace/{SALES}/drop", "root", json={"behavior": "Cascade"})
    _a_minute_passes(catalog_database)

    reads = Resolver.namespace_uuid_now
    undropped: list[bool] = []

    async def _undropped_once_read(resolver: Resolver, segments: list[str]) -> str | None:
        answered = await reads(resolver, segments)
        if not undropped:
            undropped.append(True)
            await run_in_threadpool(catalog.ok, f"/management/v1/namespace/{SALES}/undrop", "root")
        return answered

    monkeypatch.setattr(Resolver, "namespace_uuid_now", _undropped_once_read)
    assert (_tick(estate).settled, undropped) == (1, [True])

    assert [place["state"] for place in _send(catalog, "maud", "GET", door).json()["places"]] == ([left] if left else [])
    assert ((edge in catalog.store.tuples()), _reads(catalog, "rita")) == ((True, False) if left else (False, True))


def test_a_lock_is_lifted_by_the_name_it_shows_when_the_table_or_the_bucket_is_gone(
    estate: Administered, catalog_database: PostgresDatabase, moto_url: str
) -> None:
    catalog, _ = estate
    door = _locked(catalog)
    _clear_root(catalog, door)
    places, orders, sales = f"{door}/places", {"kind": "table", "id": ORDERS}, {"kind": "namespace", "id": SALES}

    def _shows(answer: Any) -> list[tuple[str, bool]]:  # noqa: ANN401 — an httpx Response
        assert answer.status_code == 200, answer.text
        return [(place["id"], place["trashed"]) for place in answer.json()["places"]]

    def _placed_on_orders() -> tuple[str, str, str]:
        assert _send(catalog, "maud", "PUT", places, orders).status_code == 200
        [lock] = {obj for _, relation, obj in catalog.store.tuples() if relation == "everyone"}
        return (lock, "lock", f"table:{catalog.uuid('table', ORDERS, 'root')}")

    dropped = set()
    for _ in range(2):
        dropped.add(_placed_on_orders())
        catalog.ok(f"/v1/table/{ORDERS}/drop", "root")
        catalog.create_table("root", ORDERS)
    standing = _placed_on_orders()
    in_the_trash = [(ORDERS, True)] * 2
    assert sorted(_shows(_send(catalog, "maud", "GET", door))) == [(SALES, False), (ORDERS, False), *in_the_trash]

    for _ in range(2):
        lifted = _send(catalog, "maud", "DELETE", places, orders)
        assert sorted(_shows(lifted)) == [(SALES, False), *in_the_trash], "a repeat after a lost answer reaches no other table"
    assert {*dropped, standing} & catalog.store.tuples() == dropped
    assert _refused(_send(catalog, "maud", "DELETE", places, sales | {"trashed": True})) == (400, 13)

    store = boto3.client("s3", endpoint_url=moto_url, region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test")
    warehouse = seeding.read_warehouse(catalog_database.url, "wh-acme")
    assert warehouse is not None
    for held in store.list_objects_v2(Bucket=warehouse.bucket).get("Contents", []):
        store.delete_object(Bucket=warehouse.bucket, Key=held["Key"])
    store.delete_bucket(Bucket=warehouse.bucket)
    assert _shows(_send(catalog, "maud", "DELETE", places, orders | {"trashed": True})) == [(SALES, False)]
    assert not dropped & catalog.store.tuples()
    assert _shows(_send(catalog, "maud", "DELETE", places, sales)) == []
    assert _send(catalog, "root", "DELETE", "/management/v1/warehouses/wh-acme?cascade=true").status_code == 200


@pytest.mark.parametrize(("kind", "name"), [pytest.param("table", ORDERS, id="table"), pytest.param("namespace", SALES, id="namespace")])
def test_what_is_undropped_once_its_lock_was_lifted_and_deleted_is_open(estate: Administered, kind: str, name: str) -> None:
    catalog, _ = estate
    door = _locked(catalog, kind, name)
    _clear_root(catalog, door)
    catalog.ok(f"/v1/{kind}/{name}/drop", "root", json={"behavior": "Cascade"} if kind == "namespace" else {})
    place = {"kind": kind, "id": name, "trashed": kind == "table"}
    assert _send(catalog, "maud", "DELETE", f"{door}/places", place).status_code == 200
    assert _send(catalog, "maud", "POST", f"{LOCKS}/labels/pii/delete").status_code == 200

    catalog.ok(f"/management/v1/{kind}/{name}/undrop", "root")
    assert (_lies(catalog), _reads(catalog, "rita")) == ([], True)
    assert [tup for tup in catalog.store.tuples() if "lock:" in tup[0] + tup[2]] == []
    assert _repair(estate) == {}


def test_a_step_that_always_fails_keeps_no_other_waiting(estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog, _ = estate
    holders = f"{_locked(catalog)}/holders"
    writes = lock_steps.fga_writes.write_tuples

    async def _never_mina(client: Any, tuples: list[Any], **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's arguments
        if any("mina" in tup.user for tup in tuples):
            raise ServiceUnavailableError("the request stopped here")
        return await writes(client, tuples, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(lock_steps.fga_writes, "write_tuples", _stops)
        for person in ("mina", "rita"):
            assert _refused(_send(catalog, "maud", "PUT", holders, {"role": "cleared", "principal": f"dex~{person}"})) == (503, 17)
    _a_minute_passes(catalog_database)
    monkeypatch.setattr(lock_steps, "BATCH_LIMIT", 1)
    monkeypatch.setattr(lock_steps.fga_writes, "write_tuples", _never_mina)

    assert _tick(estate).settled == 0
    assert _tick(estate).settled == 1
    assert _reads(catalog, "rita")


def test_a_deleted_project_leaves_nobody_a_hold_on_the_locks_of_the_next_one(
    estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The timer settles a manager whose request stopped, once the delete has revoked the project's tuples."""
    catalog, _ = estate
    lock = _locked_by_maud(catalog)
    assert _send(catalog, "maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~rita"}).status_code == 200
    with monkeypatch.context() as patched:
        patched.setattr(lock_steps.fga_writes, "write_tuples", _stops)
        assert _refused(_send(catalog, "root", "PUT", MANAGERS, {"principal": "dex~mina"})) == (503, 17)
    assert _send(catalog, "root", "DELETE", "/management/v1/warehouses/wh-acme?cascade=true&purge_bucket=true").status_code == 200
    ends = projects._end_its_records

    async def _settled_first(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's arguments
        _a_minute_passes(catalog_database)
        await owed_steps.tick(Tick(app_of(catalog.client), get_settings(), control=estate[1]))
        return await ends(*args, **kwargs)

    monkeypatch.setattr(projects, "_end_its_records", _settled_first)
    assert _send(catalog, "root", "DELETE", LOCKS).status_code == 200
    assert [tup for tup in catalog.store.tuples() if tup[2] in (PROJECT, lock)] == []


def _locked(catalog: GovernedCatalog, kind: str = "namespace", name: str = SALES) -> str:
    """Let the lock `pii` lie on the namespace, or on what is named, and answer its door."""
    _locked_by_maud(catalog)
    door = f"{LOCKS}/locks/pii"
    placed = _send(catalog, "maud", "PUT", f"{door}/places", {"kind": kind, "id": name})
    assert [(p["kind"], p["id"], p["state"]) for p in placed.json()["places"]] == [(kind, name, "locked")]
    return door


def _repair(estate: Administered, *, maintainers: Sequence[str] = ()) -> dict[str, int]:
    """One repair under `maintainers` as the accounts the release names, and the alarms it raised."""
    catalog, told = estate
    assert catalog.client.portal is not None
    settings = get_settings().model_copy(update={"fga_maintainers": list(maintainers)})
    return dict(catalog.client.portal.call(lock_repair.tick, Tick(app_of(catalog.client), settings, control=told)).alarms)


def test_the_repair_mends_each_relation_changed_by_hand_and_keeps_a_lock_it_finds(
    estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    catalog, _ = estate
    catalog.create_table("root", f"{SALES}$returns")
    returns = f"table:{catalog.uuid('table', f'{SALES}$returns', 'root')}"
    _locked(catalog)
    [lock] = [f"lock:{one['uuid']}" for one in _send(catalog, "maud", "GET", f"{LOCKS}/labels").json()]
    sales, orders = (f"{kind}:{catalog.uuid(kind, name, 'root')}" for kind, name in (("namespace", SALES), ("table", ORDERS)))
    rita, maud = catalog.person("rita"), catalog.person("maud")
    assert _repair(estate) == {}, "what the doors wrote raises nothing"

    for lost in (("user:*", "everyone", lock), (lock, "lock", sales), (sales, "parent", orders), (maud, "lock_manager", PROJECT)):
        catalog.store.delete(lost)
        assert _repair(estate) == {"relation_changed": 1}, lost
        assert lost in catalog.store.tuples()
    for given, cause in (((rita, "cleared", lock), "clearance_without_a_row"), ((rita, "lock_manager", PROJECT), "manager_by_hand")):
        catalog.store.write(given)
        assert _repair(estate) == {cause: 1}, given
        assert given not in catalog.store.tuples()
    nowhere = (lock, "lock", "namespace:no-uuid")
    catalog.store.write(nowhere)
    assert _repair(estate) == {"relation_changed": 1}, "no namespace can have this id"
    catalog.store.delete(nowhere)
    for found in ((lock, "lock", "warehouse:wh-acme"), (lock, "lock", orders)):
        catalog.store.write(found)
        assert _repair(estate) == {"relation_changed": 1}, found
        assert found in catalog.store.tuples()
        catalog.store.delete(found)
    wrong, true = (f"namespace:{uuid.uuid4()}", "parent", orders), (sales, "parent", orders)
    catalog.store.delete(true)
    catalog.store.write(wrong)
    assert _repair(estate) == {"relation_changed": 1}, "the lock reaches the table over the true link alone"
    assert not _reads(catalog, "rita")
    catalog.store.delete(wrong, true)
    with monkeypatch.context() as patched:
        patched.setattr(lock_repair.fga_writes, "restore_link", _the_database_goes_after(lock_repair.fga_writes.restore_link, catalog_database))
        assert _repair(estate) == {"relation_changed": 1}, "the next repair finds the link there"
    assert true in catalog.store.tuples()

    lost = f"lock:{uuid.uuid4()}"
    switch, edge, cleared = ("user:*", "everyone", lost), (lost, "lock", orders), (rita, "cleared", lost)
    catalog.store.write(switch, edge, cleared)
    assert _repair(estate) == {"clearance_without_a_row": 1, "relation_changed": 1}, "after a restore it may be all that is left of a lock"
    assert {switch, edge, cleared} & catalog.store.tuples() == {switch, edge}
    catalog.store.delete(edge)
    assert _repair(estate) == {}, "a delete that stopped leaves a lock that lies nowhere"
    assert switch not in catalog.store.tuples()

    by_hand, of_an_ended_table = {(returns, "source", orders), (orders, "source", returns)}, (f"table:{uuid.uuid4()}", "source", returns)
    catalog.store.write(*by_hand, of_an_ended_table, (catalog.person("mx"), "reconciler", "estate:sjobod"))
    assert _repair(estate) == {}, "the repair reads the clones alone, and neither is one"
    caplog.clear()
    reads, clones = [], source_edges._clones

    async def _counted(session: AsyncSession) -> object:
        reads.append(session)
        return await clones(session)

    monkeypatch.setattr(source_edges, "_clones", _counted)
    assert _send(catalog, "mx", "GET", "/management/v1/grants/census").status_code == 200
    found_by_the_census = [r.__dict__ for r in caplog.records if r.message == "lock_changed_outside_its_doors"]
    assert {(r["user"], r["relation"], r["object"], r["done"]) for r in found_by_the_census} == {(*edge, "kept") for edge in by_hand}
    assert by_hand <= catalog.store.tuples()
    assert len(reads) == 1, "every clone of the estate is read once, however many edges are judged"


@pytest.mark.parametrize("after", [pytest.param(step, id=step) for step in ("granted", "made", "answered")])
@pytest.mark.parametrize(
    ("name", "mode"),
    [pytest.param(SALES, "Create", id="again"), pytest.param("wh-acme$hr", "Overwrite", id="overwrite"), pytest.param(f"{SALES}$eu", "ExistOk", id="beneath")],
)
def test_a_namespace_made_where_a_lock_lies_is_locked_from_its_first_moment(
    estate: Administered, monkeypatch: pytest.MonkeyPatch, name: str, mode: str, after: str
) -> None:
    """`wendy` may write in the whole warehouse, and the lock has not cleared her."""
    catalog, _ = estate
    catalog.store.write((catalog.person("wendy"), "writer", "warehouse:wh-acme"))
    catalog.ok("/v1/namespace/wh-acme$hr/create", "root", json={})
    door = _locked(catalog)
    _clear_root(catalog, door)
    assert _send(catalog, "maud", "PUT", f"{door}/places", {"kind": "namespace", "id": "wh-acme$hr"}).status_code == 200
    if name == SALES:
        catalog.ok(f"/v1/namespace/{SALES}/drop", "root", json={"behavior": "Cascade"})
    before = catalog.store.tuples()

    module, step = {
        "granted": (object_grants.fga_writes, "grant_before_arrival"),
        "made": (namespaces, "create_afresh"),
        "answered": (namespaces, "_link_and_announce"),
    }[after]
    takes = getattr(module, step)

    async def _and_stops(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — the real one's arguments
        await takes(*args, **kwargs)
        raise asyncio.CancelledError

    with monkeypatch.context() as patched:
        patched.setattr(module, step, _and_stops)
        with pytest.raises(CancelledError):
            _send(catalog, "root", "POST", f"/v1/namespace/{name}/create", {"mode": mode})

    written = catalog.store.tuples() - before
    table = _send(catalog, "wendy", "POST", f"/v1/table/{name}$t/declare", {})
    assert table.status_code in (403, 404), "wendy wrote where the lock lies"
    [made] = {obj for _, relation, obj in written if relation == "parent"}
    locked = {obj for _, relation, obj in written if relation == "lock"}
    assert locked == (set() if name.endswith("$eu") else {made}), "beneath a place, the link to the parent carries the lock"
    assert _repair(estate) == {}


@pytest.mark.parametrize("change", ["PUT", "DELETE"])
@pytest.mark.parametrize("at", ["before-the-grants", "before-the-places-are-held"])
def test_a_lock_placed_or_lifted_while_a_namespace_is_made_again_reaches_the_new_one(
    estate: Administered, monkeypatch: pytest.MonkeyPatch, change: str, at: str
) -> None:
    catalog, _ = estate
    hr = {"kind": "namespace", "id": "wh-acme$hr"}
    catalog.ok("/v1/namespace/wh-acme$hr/create", "root", json={})
    door = _locked(catalog)
    _clear_root(catalog, door)
    if change == "DELETE":
        assert _send(catalog, "maud", "PUT", f"{door}/places", hr).status_code == 200
    changed: list[int] = []

    def _change() -> None:
        if not changed:
            changed.append(0)
            changed[0] = _send(catalog, "maud", change, f"{door}/places", hr).status_code

    grants, lies_at = object_grants.fga_writes.grant_before_arrival, lock_steps.locks.lies_at

    async def _changed_before_the_grants(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — the real one's arguments
        await run_in_threadpool(Context().run, _change)
        await grants(*args, **kwargs)

    async def _changed_before_the_hold(session: AsyncSession, segments: Sequence[str]) -> bool:
        found = await lies_at(session, segments)
        # Gives the pool its one connection back for the other request.
        await session.rollback()
        await run_in_threadpool(Context().run, _change)
        return found

    with monkeypatch.context() as patched:
        if at == "before-the-grants":
            patched.setattr(object_grants.fga_writes, "grant_before_arrival", _changed_before_the_grants)
        else:
            patched.setattr(lock_steps.locks, "lies_at", _changed_before_the_hold)
        catalog.ok("/v1/namespace/wh-acme$hr/create", "root", json={"mode": "Overwrite"})
        _change()
    assert changed == [200]
    made = f"namespace:{catalog.uuid('namespace', 'wh-acme$hr', 'root')}"
    assert bool({tup for tup in catalog.store.tuples() if tup[1:] == ("lock", made)}) is (change == "PUT")
    assert _repair(estate) == {}


def test_a_namespace_waits_for_a_lift_that_stopped_and_a_link_put_back_brings_the_lock(
    estate: Administered, monkeypatch: pytest.MonkeyPatch, catalog_database: PostgresDatabase
) -> None:
    catalog, _ = estate
    door, place = _locked(catalog), {"kind": "namespace", "id": SALES}
    _clear_root(catalog, door)
    [edge] = [tup for tup in catalog.store.tuples() if tup[1] == "lock"]
    link = ("warehouse:wh-acme", "parent", edge[2])
    catalog.store.write((catalog.person("mx"), "reconciler", "estate:sjobod"))
    catalog.store.delete(edge, link)
    linked: list[bool] = []
    restores = link_repair.fga_writes.restore_link

    async def _looks_first(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's arguments
        linked.append(edge in await run_in_threadpool(catalog.store.tuples))
        return await restores(*args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(link_repair.fga_writes, "restore_link", _looks_first)
        catalog.ok("/management/v1/grants/links/rebuild", "mx", json={"objects": [edge[2]]})
    assert (linked, link in catalog.store.tuples()) == ([True], True), "the link lets in whoever holds a grant on the warehouse"

    catalog.ok(f"/v1/namespace/{SALES}/drop", "root", json={"behavior": "Cascade"})
    with monkeypatch.context() as patched:
        patched.setattr(lock_steps.fga_writes, "delete_tuples", _stops)
        assert _refused(_send(catalog, "maud", "DELETE", f"{door}/places", place)) == (503, 17)
    assert _refused(_send(catalog, "root", "POST", f"/v1/namespace/{SALES}/create", {})) == (409, 14)
    _a_minute_passes(catalog_database)
    assert _tick(estate).settled == 1
    assert _send(catalog, "root", "POST", f"/v1/namespace/{SALES}/create", {}).status_code == 200


def test_a_table_no_uuid_identifies_stays_where_it_is_beneath_a_lock(
    estate: Administered, catalog_database: PostgresDatabase, moto_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OpenFGA cannot be asked about one, so the recorded places say whether a lock covers it."""
    catalog, _ = estate
    lost, elsewhere = f"{SALES}$lost", "wh-acme$open$lost"
    catalog.ok("/v1/namespace/wh-acme$open/create", "root", json={})
    warehouse = seeding.read_warehouse(catalog_database.url, "wh-acme")
    assert warehouse is not None
    store = {"endpoint": moto_url, "allow_http": "true", "region": "us-east-1", "aws_access_key_id": "test", "aws_secret_access_key": "test"}
    rows = pa.table({"id": pa.array([7], pa.int64())})
    lance.write_dataset(rows, f"{warehouse.root_uri}/lost", storage_options=store, data_storage_version="2.2", enable_stable_row_ids=True)
    catalog.ok(f"/v1/table/{lost}/register", "root", json={"location": "lost"})
    with psycopg.connect(catalog_database.url) as connection:
        connection.execute("DELETE FROM sjobod.governed_objects WHERE name = %s", (lost,))
    door = _locked(catalog)
    _clear_root(catalog, door)

    taken = _send(catalog, "root", "POST", f"/v1/table/{elsewhere}/register", {"location": "lost"})
    assert _refused(taken) == (403, 15), "its rows would be read under the other name"
    assert _refused(_send(catalog, "root", "POST", f"/v1/table/{lost}/count_rows", {})) == (409, 19)
    assert _refused(_send(catalog, "root", "POST", f"/v1/table/{lost}/deregister", {})) == (403, 15)
    assert _refused(_send(catalog, "root", "POST", f"/v1/namespace/{SALES}/drop", {"behavior": "Cascade"})) == (403, 15)

    place = {"kind": "namespace", "id": SALES}
    assert _send(catalog, "maud", "DELETE", f"{door}/places", place).status_code == 200
    with monkeypatch.context() as patched:
        patched.setattr(namespace_subtrees, "detach_unidentified_table", _stops)
        assert _refused(_send(catalog, "root", "POST", f"/v1/namespace/{SALES}/drop", {"behavior": "Cascade"})) == (503, 17)
    assert _send(catalog, "maud", "PUT", f"{door}/places", place).status_code == 200

    def _waiting() -> list[str | None]:
        listed = _send(catalog, "root", "GET", "/management/v1/warehouses/wh-acme/trash").json()["objects"]
        return [each.get("waiting") for each in listed if each["id"] == SALES]

    assert _tick(estate).failed == 0
    taken = _send(catalog, "root", "POST", f"/v1/table/{elsewhere}/register", {"location": "lost"})
    assert _refused(taken) == (403, 15), "the drop that was owed waits for the lock"
    assert _waiting() == ["a lock covers a table without an identity in it; the drop goes on once a lock manager has lifted the lock"]
    assert _send(catalog, "maud", "DELETE", f"{door}/places", place).status_code == 200
    assert _tick(estate).settled == 1
    assert _waiting() == [None]
    assert _send(catalog, "root", "POST", f"/v1/table/{elsewhere}/register", {"location": "lost"}).status_code == 200

    with psycopg.connect(catalog_database.url) as connection:
        connection.execute("DELETE FROM sjobod.governed_objects WHERE name = %s", (elsewhere,))
    takes_off = retirement._deregister

    async def _locked_meanwhile(ns: LanceNamespace, segments: list[str]) -> Any:  # noqa: ANN401 — the deregister's own answer
        lock = partial(_send, catalog, "maud", "PUT", f"{door}/places", {"kind": "namespace", "id": "wh-acme$open"})
        assert (await run_in_threadpool(lock)).status_code == 200
        return await takes_off(ns, segments)

    with monkeypatch.context() as patched:
        patched.setattr(retirement, "_deregister", _locked_meanwhile)
        assert _send(catalog, "root", "POST", f"/v1/table/{elsewhere}/deregister", {}).status_code == 200
    catalog.ok("/v1/namespace/wh-acme$again/create", "root", json={})
    taken = _send(catalog, "root", "POST", "/v1/table/wh-acme$again$lost/register", {"location": "lost"})
    assert _refused(taken) == (403, 15), "its files keep the lock that was placed above it while it was taken off"


def test_the_repair_puts_back_an_end_and_what_a_lock_lacks_in_the_trash(estate: Administered) -> None:
    catalog, _ = estate
    holders = f"{_locked(catalog)}/holders"
    assert _send(catalog, "maud", "PUT", holders, {"role": "cleared", "principal": "dex~rita", "ends_at": _until(3600)}).status_code == 200
    [cleared] = [tup for tup in catalog.store.tuples() if tup[1] == "cleared"]
    catalog.store.delete(cleared)
    catalog.store.write(cleared)
    assert _repair(estate) == {"relation_changed": 1}, "a clearance somebody made endless"
    assert _repair(estate) == {}, "it ends when its row says"
    user, relation, obj = cleared
    catalog.store.delete(cleared)
    # OpenFGA takes an hour of one digit, which Python cannot read, and a condition that lacks a parameter.
    windows = {user: {"grant_time": "2026-01-01T5:00:00Z", "grant_duration": "87600h"}, catalog.person("owen"): {"grant_time": "2026-01-01T05:00:00Z"}}
    by_hand = [
        {"user": holder, "relation": relation, "object": obj, "condition": {"name": "non_expired_grant", "context": window}}
        for holder, window in windows.items()
    ]
    written = httpx.post(f"{catalog.store.url}/stores/{catalog.store.store_id}/write", json={"writes": {"tuple_keys": by_hand}})
    assert written.status_code == 200, written.text
    assert _repair(estate) == {"relation_changed": 1, "clearance_without_a_row": 1}, "an end nobody can tell is not the row's"
    assert [tup for tup in catalog.store.tuples() if tup[1] == "cleared"] == [cleared]

    in_the_trash = (obj, "lock", f"namespace:{catalog.uuid('namespace', SALES, 'root')}")
    catalog.ok(f"/v1/namespace/{SALES}/drop", "root", json={"behavior": "Cascade"})
    catalog.ok(f"/v1/namespace/{SALES}/create", "root", json={})
    assert _repair(estate) == {}, "the create locked the namespace it made again"
    catalog.store.delete(in_the_trash)
    assert _repair(estate) == {"relation_changed": 1}, "an undrop brings it back, and the lock must lie on it then"
    assert in_the_trash in catalog.store.tuples()


def _the_database_goes_after(change: Callable[..., Awaitable[Any]], database: PostgresDatabase) -> Callable[..., Awaitable[Any]]:
    """`change` of OpenFGA, after which the transaction around it cannot commit."""

    async def _and_then(*args: object, **kwargs: object) -> Any:  # noqa: ANN401 — the real one's answer
        changed = await change(*args, **kwargs)
        assert await run_in_threadpool(end_open_transactions, database) >= 1
        return changed

    return _and_then


def test_only_an_edge_of_a_lock_without_a_record_is_deleted_at_the_tuple_door_and_each_is_told(
    estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    catalog, _ = estate
    catalog.create_table("root", f"{SALES}$returns")
    _locked(catalog)
    orders, returns = (f"table:{catalog.uuid('table', name, 'root')}" for name in (ORDERS, f"{SALES}$returns"))
    [placed] = [tup for tup in catalog.store.tuples() if tup[1] == "lock"]
    found, nowhere, source = (placed[0], "lock", orders), (placed[0], "lock", "namespace:no-uuid"), (returns, "source", orders)
    catalog.store.write(found, nowhere, source)

    def delete(tup: tuple[str, str, str]) -> int:
        return _send(catalog, "root", "DELETE", "/management/v1/access/tuples", dict(zip(("user", "relation", "object"), tup, strict=True))).status_code

    def told() -> list[tuple[str, str, str]]:
        alarms = [record.__dict__ for record in caplog.records if record.message == "lock_changed_outside_its_doors"]
        return [(alarm["user"], alarm["relation"], alarm["object"]) for alarm in alarms]

    with monkeypatch.context() as patched:
        patched.setattr(lock_steps.fga_writes, "delete_tuples", _the_database_goes_after(lock_steps.fga_writes.delete_tuples, catalog_database))
        assert [delete(tup) >= 500 for tup in (found, source)] == [True, True]
    assert told() == [found, source], "OpenFGA holds neither any more, so nothing tells of them later"

    everyone = next(tup for tup in catalog.store.tuples() if tup[1] == "everyone")
    assert [delete(tup) for tup in (placed, everyone, found, source, nowhere)] == [403, 403, 200, 200, 200]
    assert {placed, everyone, found, nowhere, source} & catalog.store.tuples() == {placed, everyone}
    assert told() == [found, source, nowhere], "a repeat finds nothing and tells of nothing"


@pytest.mark.parametrize(
    ("of", "step", "answers"),
    [
        pytest.param(access_admin, "_name_to_announce", (200, 409), id="before-it-holds-the-locks"),
        pytest.param(lock_steps.fga_writes, "delete_tuples", (409, 200), id="while-it-holds-them"),
    ],
)
def test_a_lock_placed_while_its_old_edge_is_deleted_holds_where_its_door_says_so(
    two_connections: PostgresDatabase, estate: Administered, monkeypatch: pytest.MonkeyPatch, of: object, step: str, answers: tuple[int, int]
) -> None:
    catalog, _ = estate
    _locked_by_maud(catalog)
    [lock] = [f"lock:{one['uuid']}" for one in _send(catalog, "maud", "GET", f"{LOCKS}/labels").json()]
    edge = {"user": lock, "relation": "lock", "object": f"table:{catalog.uuid('table', ORDERS, 'root')}"}
    catalog.store.write((edge["user"], edge["relation"], edge["object"]))
    monkeypatch.setattr(row_locks, "_LOCK_WAIT", text("SET LOCAL lock_timeout = '100ms'"))
    real, placed = getattr(of, step), []

    async def _after_a_place(*args: object, **kwargs: object) -> object:
        place = partial(_send, catalog, "maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "table", "id": ORDERS})
        # In a context of its own, as another person's request is.
        placed.append((await run_in_threadpool(Context().run, place)).status_code)
        return await real(*args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(of, step, _after_a_place)
        deleted = _send(catalog, "root", "DELETE", "/management/v1/access/tuples", edge).status_code
    assert _reads(catalog, "rita") == (placed != [200])
    assert (*placed, deleted) == answers


def test_the_repair_leaves_what_a_door_or_its_step_is_still_at(
    two_connections: PostgresDatabase, estate: Administered, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    catalog, _ = estate
    door = _locked(catalog)
    caplog.clear()
    asked = ((f"{door}/places", {"kind": "table", "id": ORDERS}), (f"{door}/holders", {"role": "cleared", "principal": "dex~rita"}))
    before = catalog.store.tuples()
    with monkeypatch.context() as patched:
        patched.setattr(lock_steps, "owe_control", _stops)
        patched.setattr(lock_steps, "_is_told", _stops)
        for path, body in asked:
            assert _refused(_send(catalog, "maud", "PUT", path, body)) == (503, 17)
    written = catalog.store.tuples() - before
    assert {relation for _, relation, _ in written} == {"lock", "cleared"}
    changes = [r.__dict__["audit.change"] for r in caplog.records if r.__dict__.get("audit.action") == "lock_change"]
    assert changes == ["place", "add_holder"], "what OpenFGA was told is in the trail, though the request stopped then"

    assert _repair(estate) == {}
    assert written <= catalog.store.tuples()
    catalog.store.delete(*written)
    assert _repair(estate) == {}
    assert catalog.store.tuples() == before

    monkeypatch.setattr(row_locks, "_LOCK_WAIT", text("SET LOCAL lock_timeout = '100ms'"))
    switch_on, every_tuple = lock_steps.switch_on, lock_repair.fga_reads.every_tuple
    with monkeypatch.context() as patched:

        async def _repaired_before_its_row(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — the real one's arguments
            await switch_on(*args, **kwargs)
            with pytest.raises(ConcurrentModificationError):
                await run_in_threadpool(Context().run, _repair, estate)

        patched.setattr(lock_steps, "switch_on", _repaired_before_its_row)
        early = f"lock:{_define(catalog, 'maud', name='early').json()['uuid']}"
    assert ("user:*", "everyone", early) in catalog.store.tuples()

    late: list[str] = []
    with monkeypatch.context() as patched:

        def _places_another() -> None:
            late.append(f"lock:{_define(catalog, 'maud', name='late').json()['uuid']}")
            assert _send(catalog, "maud", "PUT", f"{LOCKS}/locks/late/holders", {"role": "cleared", "principal": "dex~rita"}).status_code == 200
            assert _send(catalog, "maud", "PUT", f"{LOCKS}/locks/late/places", {"kind": "table", "id": ORDERS}).status_code == 200

        async def _once_the_definitions_are_read(*args: Any, **kwargs: Any) -> AsyncGenerator[Any]:  # noqa: ANN401 — the real one's arguments
            if kwargs.get("obj") == "lock:" and not late:
                await run_in_threadpool(Context().run, _places_another)
            async for tup in every_tuple(*args, **kwargs):
                yield tup

        patched.setattr(lock_repair.fga_reads, "every_tuple", _once_the_definitions_are_read)
        assert _repair(estate) == {}
    assert (catalog.person("rita"), "cleared", late[0]) in catalog.store.tuples()


def test_a_lock_is_not_laid_again_on_what_its_release_has_ended(
    two_connections: PostgresDatabase, estate: Administered, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog, _ = estate
    door = _locked(catalog)
    assert _send(catalog, "maud", "PUT", f"{door}/places", {"kind": "table", "id": ORDERS}).status_code == 200
    catalog.store.write((catalog.person("root"), "reclaimer", "estate:sjobod"))
    trashed = [(kind, catalog.uuid(kind, name, "root")) for kind, name in (("table", ORDERS), ("namespace", SALES))]
    catalog.ok(f"/v1/namespace/{SALES}/drop", "root", json={"behavior": "Cascade"})
    with psycopg.connect(two_connections.url) as connection:
        connection.execute("UPDATE sjobod.governed_objects SET dropped_at = dropped_at - interval '9 days', deadline = deadline - interval '9 days'")
    confirm, found = trashing.confirm_release, []

    async def _once_it_revoked(*args: Any, **kwargs: Any) -> bool:  # noqa: ANN401 — the real one's arguments
        found.append(await run_in_threadpool(Context().run, _repair, estate))
        return await confirm(*args, **kwargs)

    monkeypatch.setattr(trashing, "confirm_release", _once_it_revoked)
    for kind, uuid_ in trashed:
        released = _send(catalog, "root", "POST", f"/management/v1/trash/{kind}/{uuid_}/release")
        assert (released.status_code, released.json().get("stamped")) == (200, True), released.text
        found.append(_repair(estate))
    assert [tup for tup in catalog.store.tuples() if tup[1] == "lock"] == []
    assert found == [{}] * 4


@pytest.mark.parametrize(
    ("of", "read", "failed"),
    [
        pytest.param(lock_repair.namespace_index, "recorded_namespaces", 1, id="its-index"),
        pytest.param(Resolver, "namespace_uuid_now", 2, id="after-its-index"),
    ],
)
def test_the_repair_leaves_a_place_whose_bucket_cannot_be_read_and_mends_the_rest(
    estate: Administered, monkeypatch: pytest.MonkeyPatch, of: object, read: str, failed: int
) -> None:
    catalog, _ = estate
    _locked(catalog)
    edge = next(tup for tup in catalog.store.tuples() if tup[1] == "lock")
    parent = (edge[2], "parent", f"table:{catalog.uuid('table', ORDERS, 'root')}")
    by_hand = (catalog.person("rita"), "cleared", edge[0])
    catalog.store.write(by_hand)
    catalog.store.delete(edge, parent)

    def unread(*_: object, **__: object) -> None:
        raise OSError("the bucket does not answer")

    exported = Exported()
    monkeypatch.setattr(lock_repair, "_buckets_unread", exported.meter.create_counter("catalog.locks.buckets_unread"))
    monkeypatch.setattr(of, read, unread)
    assert _repair(estate) == {"clearance_without_a_row": 1}
    assert not {edge, parent, by_hand} & catalog.store.tuples()
    assert exported.points("catalog.locks.buckets_unread") == [({}, failed)]


def test_the_repairs_timer_counts_the_steps_nobody_finishes_and_the_projects_nobody_manages(
    estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog, told = estate
    exported = Exported()
    lock_repair._create_gauges(exported.meter)

    def counted() -> list[list[tuple[dict[str, object], int | float]]]:
        return [exported.points(f"catalog.locks.{name}") for name in ("steps_owed", "unmanaged_projects", "waiting_projects")]

    door = _locked(catalog)
    assert _expects(catalog, "maud", "pii").is_success
    lock_repair.forget_measured()
    assert catalog.client.portal is not None
    catalog.client.portal.call(lock_repair.before_serving, Tick(app_of(catalog.client), get_settings(), control=told))
    assert counted() == [[], [], []], "a pod that runs no timer would report its first count for good"
    _repair(estate)
    assert counted() == [[({}, 0)], [({}, 0)], [({}, 0)]], "a project whose locks stand does not wait for them"
    catalog.ok("/management/v1/projects", "root", json={"id": "brief", "expects_locks": ["pii"]})

    with monkeypatch.context() as patched:
        patched.setattr(lock_steps.fga_writes, "write_tuples", _stops)
        for wanted, body in (("holders", {"role": "cleared", "principal": "dex~rita"}), ("places", {"kind": "table", "id": ORDERS})):
            assert _refused(_send(catalog, "maud", "PUT", f"{door}/{wanted}", body)) == (503, 17)
        _repair(estate)
        assert counted()[0] == [({}, 0)], "its request may still be at it"
        _a_minute_passes(catalog_database)
        assert _tick(estate).failed == 2
    assert _send(catalog, "root", "DELETE", "/management/v1/access/principals/dex~maud").status_code == 200
    with monkeypatch.context() as away:
        away.setattr(lock_repair.fga_reads, "every_tuple", _reads_nothing)
        with pytest.raises(ServiceUnavailableError):
            _repair(estate)
    assert counted() == [[({}, 2)], [({}, 1)], [({}, 1)]], "counted also while OpenFGA does not answer"

    catalog_timers(get_settings())[LOCK_REPAIR_TIMER].elsewhere()
    assert counted() == [[], [], []], "another replica counts now"


def test_the_repair_reads_a_lock_and_a_namespace_larger_than_a_request_may_read(estate: Administered, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog, _ = estate
    for more in range(4):
        catalog.create_table("root", f"{ORDERS}{more}")
    _locked(catalog)
    lock, _, sales = next(tup for tup in catalog.store.tuples() if tup[1] == "lock")
    links = [tup for tup in catalog.store.tuples() if tup[:2] == (sales, "parent")]
    by_hand = {(catalog.person(name), "cleared", lock) for name in ("rita", "owen", "ann")}
    before = catalog.store.tuples()
    monkeypatch.setattr(lock_repair.fga_reads, "READ_PAGE_SIZE", 1)
    monkeypatch.setattr(lock_repair.fga_reads, "READ_MAX_PAGES", 3)
    assert (len(links), _repair(estate)) == (5, {})

    catalog.store.delete(("user:*", "everyone", lock), links[-1])
    catalog.store.write(*by_hand)
    assert _repair(estate) == {"relation_changed": 2, "clearance_without_a_row": 3}
    assert catalog.store.tuples() == before


def _comes_back(catalog: GovernedCatalog, tup: tuple[str, str, str]) -> bool:
    deadline = time.monotonic() + 20
    while tup not in catalog.store.tuples():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def test_a_pod_mends_the_locks_before_it_serves_and_those_of_a_busy_project_as_soon_as_it_is_free(
    estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog, _ = estate
    _locked(catalog)
    app = app_of(catalog.client)
    edge = next(tup for tup in catalog.store.tuples() if tup[1] == "lock")
    catalog.store.delete(edge)
    assert _reads(catalog, "rita")
    with TestClient(app):
        assert edge in catalog.store.tuples()

    monkeypatch.setattr(lock_repair, "_RETRY_SECONDS", 0.2)
    # The repair gives the project up, and then the start is over while the repair still waits for it.
    for module, name, short in ((row_locks, "_LOCK_WAIT", text("SET LOCAL lock_timeout = '100ms'")), (lock_repair, "_START_SECONDS", 0.5)):
        catalog.store.delete(edge)
        with psycopg.connect(catalog_database.url) as another, monkeypatch.context() as patched:
            patched.setattr(module, name, short)
            # So that a start that waits for the end of it serves too, and is seen to have waited.
            another.execute("SET idle_in_transaction_session_timeout = '8s'")
            another.execute("SELECT pg_advisory_xact_lock(hashtextextended('sjobod.locks:acme', 0))")
            with TestClient(app):
                assert edge not in catalog.store.tuples(), name
                another.rollback()
                assert _comes_back(catalog, edge), "the timer's next run may be five minutes off"

    with monkeypatch.context() as away:
        # The start reads OpenFGA in other steps too, and only the repair reads it this way.
        away.setattr(lock_repair.fga_reads, "every_tuple", _reads_nothing)
        with pytest.raises(ServiceUnavailableError), TestClient(app):
            pytest.fail("it served while OpenFGA did not answer")


def test_the_repair_reports_a_lock_on_a_namespace_in_a_warehouse_without_a_place(estate: Administered) -> None:
    catalog, _ = estate
    door = _locked(catalog)
    assert _send(catalog, "maud", "DELETE", f"{door}/places", {"kind": "namespace", "id": SALES}).status_code == 200
    lock = next(tup[2] for tup in catalog.store.tuples() if tup[1] == "everyone")
    by_hand = (lock, "lock", f"namespace:{catalog.uuid('namespace', SALES, 'root')}")
    catalog.store.write(by_hand)
    assert not _reads(catalog, "rita")
    assert _repair(estate) == {"relation_changed": 1}
    assert by_hand in catalog.store.tuples()


@pytest.mark.parametrize(
    ("error", "failures", "at_once"),
    [
        pytest.param(OSError("the bucket does not answer"), 1, True, id="a-moment"),
        pytest.param(StoreCredentialUnavailableError("no store session"), math.inf, False, id="no-credential"),
        pytest.param(None, math.inf, False, id="never-answers"),
    ],
)
def test_a_lock_in_a_bucket_that_a_starting_pod_cannot_read_is_mended_without_the_timer(
    estate: Administered, monkeypatch: pytest.MonkeyPatch, error: Exception | None, failures: float, at_once: bool
) -> None:
    catalog, _ = estate
    _locked(catalog)
    edge = next(tup for tup in catalog.store.tuples() if tup[1] == "lock")
    forged = (catalog.person("rita"), "cleared", edge[0])
    catalog.store.delete(edge)
    catalog.store.write(forged)
    recorded_namespaces, asked, answers = lock_repair.namespace_index.recorded_namespaces, count(), threading.Event()

    def unread_at_first(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's arguments
        if next(asked) < failures and not answers.is_set():
            if error is not None:
                raise error
            answers.wait(timeout=5)
        return recorded_namespaces(*args, **kwargs)

    monkeypatch.setattr(lock_repair.namespace_index, "recorded_namespaces", unread_at_first)
    monkeypatch.setattr(lock_repair, "_START_READS_SECONDS", 30.0 if at_once else 0.3)
    monkeypatch.setattr(lock_repair, "_RETRY_SECONDS", 0.2)
    with TestClient(app_of(catalog.client)):
        assert (edge in catalog.store.tuples(), forged in catalog.store.tuples()) == (at_once, False), "the rest is mended before it serves"
        answers.set()
        assert _comes_back(catalog, edge)


def test_a_starting_pod_reads_the_buckets_side_by_side(estate: Administered, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog, _ = estate
    catalog.serve_warehouse({"id": "wh-more", "project": "acme"})
    catalog.store.write((PROJECT, "project", "warehouse:wh-more"))
    catalog.ok("/v1/namespace/wh-more$sales/create", "root", json={})
    door = _locked(catalog)
    assert _send(catalog, "maud", "PUT", f"{door}/places", {"kind": "namespace", "id": "wh-more$sales"}).status_code == 200
    edges = {tup for tup in catalog.store.tuples() if tup[1] == "lock"}
    catalog.store.delete(*edges)
    recorded_namespaces, both = lock_repair.namespace_index.recorded_namespaces, threading.Barrier(2)

    def once_both_are_read(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's arguments
        both.wait(timeout=5)
        return recorded_namespaces(*args, **kwargs)

    monkeypatch.setattr(lock_repair.namespace_index, "recorded_namespaces", once_both_are_read)
    with TestClient(app_of(catalog.client)):
        assert (len(edges), edges <= catalog.store.tuples()) == (2, True), "one that does not answer would hold up every other"


def test_a_project_that_cannot_be_judged_keeps_no_other_one_from_it_and_no_pod_from_serving(
    estate: Administered, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog, _ = estate
    _locked(catalog)
    catalog.ok("/management/v1/projects", "root", json={"id": "beta"})
    assert _send(catalog, "root", "PUT", "/management/v1/projects/beta/lock-managers", {"principal": "dex~maud"}).status_code == 200
    manages = (catalog.person("maud"), "lock_manager", "project:beta")
    switch_tuples, tried = locks.switch_tuples, threading.Semaphore(0)

    def _not_of_acme(project: str, definition: uuid.UUID) -> object:
        if project == "acme":
            tried.release()
            raise ValueError("something only this project has")
        return switch_tuples(project, definition)

    monkeypatch.setattr(locks, "switch_tuples", _not_of_acme)
    catalog.store.delete(manages)
    with pytest.raises(ValueError, match="only this project"):
        _repair(estate)
    assert manages in catalog.store.tuples()

    edge = next(tup for tup in catalog.store.tuples() if tup[1] == "lock")
    catalog.store.delete(manages, edge)
    monkeypatch.setattr(lock_repair, "_RETRY_SECONDS", 0.1)
    caplog.clear()
    with TestClient(app_of(catalog.client)):
        assert {manages, edge} & catalog.store.tuples() == {manages}
        assert all(tried.acquire(timeout=10) for _ in range(5)), "it is tried again and again"
        assert [r.getMessage() for r in caplog.records].count("lock_repair_part_failed") == 1, "a failure that lasts is an error once"
        monkeypatch.setattr(locks, "switch_tuples", switch_tuples)
        assert _comes_back(catalog, edge), "the timer's next run may be five minutes off"


def _until(seconds: float) -> str:
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()


def test_a_clearance_that_was_removed_or_has_ended_refuses_the_next_request(estate: Administered, catalog_database: PostgresDatabase) -> None:
    catalog, told = estate
    holders = f"{_locked(catalog)}/holders"
    rita = {"role": "cleared", "principal": "dex~rita"}
    assert not _reads(catalog, "rita")

    assert _send(catalog, "maud", "PUT", holders, rita).status_code == 200
    assert _reads(catalog, "rita")
    assert _send(catalog, "maud", "DELETE", holders, rita).status_code == 200
    assert not _reads(catalog, "rita")
    spoken = [(e.action, e.extra["relation"], e.extra["subject"]) for e in told.events if e.object_type == "grant" and e.extra["relation"] == "cleared"]
    assert spoken == [("grant_added", "cleared", "user:dex~rita"), ("grant_revoked", "cleared", "user:dex~rita")]

    answered = _send(catalog, "maud", "PUT", holders, rita | {"ends_at": _until(3600)}).json()
    assert ([h["principal"] for h in answered["cleared"]], _reads(catalog, "rita")) == (["dex~rita"], True)
    assert _send(catalog, "maud", "PUT", holders, rita | {"ends_at": _until(1)}).status_code == 200, "an end can be moved"
    deadline = time.monotonic() + 10
    while _reads(catalog, "rita"):
        assert time.monotonic() < deadline, "the clearance outlived its end"
        time.sleep(0.05)
    told.events.clear()
    assert _tick(estate).settled == 1
    assert _send(catalog, "maud", "GET", f"{LOCKS}/locks/pii").json()["cleared"] == []
    assert (catalog.person("rita"), "cleared") not in {(user, relation) for user, relation, _ in catalog.store.tuples()}
    assert told.events == [], "an end everybody was told of is not announced"

    with psycopg.connect(catalog_database.url) as connection:
        assert connection.execute("SELECT count(*) FROM sjobod.lock_holders WHERE role <> 'manager'").fetchone() == (0,)


def _denials(caplog: pytest.LogCaptureFixture) -> list[tuple[object, ...]]:
    """The relation, the object's kind and what is said of a lock, of every refusal in the audit trail."""
    trail = [r.__dict__ for r in caplog.records if r.name == AUDIT_LOGGER]
    denied = [r for r in trail if (r["audit.action"], r["audit.outcome"]) == ("authz", "deny")]
    return [(r["audit.relation"], r["audit.resource"].partition(":")[0], r.get("audit.lock")) for r in denied]


@pytest.mark.parametrize(
    ("user", "door", "body", "detail", "denied"),
    [
        pytest.param("rita", f"{ORDERS}/count_rows", {}, f"can_read_data required on table:{ORDERS}", ("can_read_data", "table", "refused"), id="one-question"),
        pytest.param(
            "owen",
            "batch-commit",
            {"operations": [{"deregister_table": {"id": ORDERS.split("$")}}]},
            f"permission denied on table:{ORDERS}",
            ("can_deregister", "table", "refused"),
            id="a-batch",
        ),
        pytest.param(
            "rita",
            f"{ORDERS}/describe",
            {"vend_credentials": True},
            f"can_read_data required on table:{ORDERS} to vend credentials",
            ("can_read_data", "table", "refused"),
            id="a-credential",
        ),
        pytest.param(
            "owen",
            f"{ORDERS}/rename",
            {"new_table_name": "orders", "new_namespace_id": ["wh-acme", "open"]},
            f"can_move required on table:{ORDERS}",
            ("can_move", "table", "refused"),
            id="a-lock-that-stays-behind",
        ),
        pytest.param("rita", f"{ORDERS}/drop", {}, f"can_drop required on table:{ORDERS}", ("can_drop", "table", None), id="what-no-lock-refuses"),
    ],
)
def test_a_refusal_by_a_lock_is_told_in_the_audit_record_and_not_to_the_caller(  # noqa: PLR0913 — the case and the trail
    estate: Administered, caplog: pytest.LogCaptureFixture, user: str, door: str, body: dict[str, Any], detail: str, denied: tuple[object, ...]
) -> None:
    catalog, _ = estate
    catalog.ok("/v1/namespace/wh-acme$open/create", "root", json={})
    catalog.ok("/management/v1/namespace/wh-acme$open/access/grant", "root", json={"user": "dex~owen", "relation": "writer"})
    _locked(catalog)
    app_of(catalog.client).dependency_overrides[get_vendor] = RecordingVendor
    caplog.clear()

    answer = _send(catalog, user, "POST", f"/v1/table/{door}", body)

    assert (_refused(answer), answer.json()["detail"]) == ((403, 15), detail)
    assert _denials(caplog) == [denied]


_ON_ORDERS, _MANAGED = f"/v1/table/{ORDERS}", f"/management/v1/table/{ORDERS}"


@pytest.mark.parametrize(
    ("door", "sent", "relation"),
    [
        pytest.param(f"{_ON_ORDERS}/create?mode=Overwrite", None, "can_overwrite", id="an-overwrite"),
        pytest.param(f"{_MANAGED}/erasure", {"predicate": "id = 1"}, "can_request_erasure", id="an-erasure"),
        pytest.param(f"{_ON_ORDERS}/version/delete", {"ranges": [{"start_version": 1, "end_version": 2}]}, "can_discard_history", id="a-version"),
        pytest.param(f"{_ON_ORDERS}/branches/delete", {"name": "trial"}, "can_discard_history", id="a-branch"),
        pytest.param(f"{_ON_ORDERS}/tags/delete", {"tag": "kept"}, "can_discard_history", id="a-tag"),
        pytest.param(f"{_MANAGED}/policy/set", {"retain_versions": 3}, "can_discard_history", id="a-policy"),
        pytest.param(f"{_MANAGED}/policy/delete", {}, "can_discard_history", id="a-policys-end"),
        pytest.param(f"/management/v1/namespace/{SALES}/policy/set", {"retain_versions": 3}, "can_discard_history", id="a-namespaces-policy"),
        pytest.param(f"/management/v1/namespace/{SALES}/policy/delete", {}, "can_discard_history", id="a-namespaces-policys-end"),
    ],
)
def test_an_owner_takes_no_row_away_until_the_lock_has_cleared_them(
    estate: Administered, caplog: pytest.LogCaptureFixture, door: str, sent: dict[str, Any] | None, relation: str
) -> None:
    catalog, _ = estate
    catalog.ok(f"/management/v1/namespace/{SALES}/access/grant", "root", json={"user": "dex~owen", "relation": "owner"})
    catalog.ok(f"{_ON_ORDERS}/insert", "owen", content=ROWS, headers=_ARROW)
    catalog.ok(f"{_ON_ORDERS}/branches/create", "owen", json={"name": "trial"})
    catalog.ok(f"{_ON_ORDERS}/tags/create", "owen", json={"tag": "kept", "version": 2})
    # On the table alone, for a door whose question to the namespace another lock there would refuse first.
    kind, name = ("namespace", SALES) if "/namespace/" in door else ("table", ORDERS)
    holders = f"{_locked(catalog, kind, name)}/holders"
    headers = catalog.bearer("owen") | (_ARROW if sent is None else {})

    def asked() -> Any:  # noqa: ANN401 — an httpx Response
        return catalog.client.post(door, headers=headers, content=ROWS if sent is None else None, json=sent)

    caplog.clear()
    refused = asked()
    assert _refused(refused) == (403, 15), refused.text
    assert refused.json()["detail"] == f"{relation} required on {kind}:{name}"
    assert _denials(caplog) == [(relation, kind, "refused")]

    assert _send(catalog, "maud", "PUT", holders, {"role": "cleared", "principal": "dex~owen"}).status_code == 200
    let_past = asked()
    assert let_past.status_code in (200, 202), let_past.text


def test_a_cleared_person_reads_through_the_doors_and_is_given_no_credential(estate: Administered) -> None:
    catalog, _ = estate
    catalog.ok(f"/management/v1/namespace/{SALES}/access/grant", "root", json={"user": "dex~owen", "relation": "owner"})
    vendor = RecordingVendor()
    app_of(catalog.client).dependency_overrides[get_vendor] = lambda: vendor

    def answers(table: str) -> list[object]:
        """What `owen` is told of a key at each door that gives one."""
        described = [catalog.ok(f"/v1/table/{table}/describe", "owen", json=body) for body in ({}, {"vend_credentials": True})]
        credentials = [_send(catalog, "owen", "POST", f"/management/v1/table/{table}/credentials?tier={tier}").json() for tier in ("read", "write")]
        return ["aws_access_key_id" in one["storage_options"] for one in described] + [one.get("mode", one) for one in credentials]

    assert answers(ORDERS) == [True, True, "direct", "direct"]
    holders = f"{_locked(catalog)}/holders"
    assert _send(catalog, "maud", "PUT", holders, {"role": "cleared", "principal": "dex~owen"}).status_code == 200
    vendor.calls.clear()

    assert answers(ORDERS) == [False, False, "server_mediated", "server_mediated"]
    declared = catalog.ok(f"/v1/table/{SALES}$fresh/declare", "owen", json={"vend_credentials": True})
    assert "aws_access_key_id" not in declared["storage_options"]
    assert vendor.calls == []
    assert catalog.ok(f"{_ON_ORDERS}/count_rows", "owen", json={}) == 2
    for tier in ("read", "write"):
        assert _refused(_send(catalog, "rita", "POST", f"{_MANAGED}/credentials?tier={tier}")) == (403, 15), "nobody the lock has not cleared is told more"


@pytest.mark.parametrize(
    ("rungs", "cleared", "given"),
    [
        pytest.param(("maintainer",), False, {}, id="a-maintainer"),
        pytest.param(("reader", "maintainer"), False, {"describe": "write", "read": "read"}, id="a-reader-and-maintainer"),
        pytest.param(("writer", "maintainer"), True, {"describe": "write", "read": "read", "write": "write"}, id="a-cleared-writer-and-maintainer"),
    ],
)
def test_an_upkeep_account_is_given_the_credentials_it_would_be_given_without_the_locks(  # noqa: PLR0913 — the case and the trail
    estate: Administered, caplog: pytest.LogCaptureFixture, rungs: tuple[str, ...], *, cleared: bool, given: dict[str, str]
) -> None:
    catalog, _ = estate
    tidy = ServicePrincipal(principal=Principal.parse("dex-client~tidy"))
    for rung in rungs:
        catalog.ok(f"{_MANAGED}/access/grant", "root", json={"user": tidy.subject, "relation": rung})
    vendor = RecordingVendor()
    overrides = app_of(catalog.client).dependency_overrides
    overrides[get_vendor] = lambda: vendor

    def credentials() -> dict[str, str]:
        """The tier of the credential `tidy` is given at the describe door and for each tier of the management door."""
        asks = {"describe": f"{_ON_ORDERS}/describe"} | {tier: f"{_MANAGED}/credentials?tier={tier}" for tier in ("read", "write", "maintain")}
        tiers: dict[str, str] = {}
        overrides[authenticate] = lambda: tidy
        try:
            for door, path in asks.items():
                vendor.calls.clear()
                answer = catalog.client.post(path, json={"vend_credentials": True})
                assert answer.status_code == 200 or _refused(answer) == (403, 15), answer.text
                if vendor.calls:
                    tiers[door] = vendor.calls[-1]["tier"]
        finally:
            del overrides[authenticate]
        return tiers

    assert credentials() == given
    holders = f"{_locked(catalog)}/holders"
    assert credentials() == {}, "the lock does not name it yet"
    for role in ("upkeep", "cleared") if cleared else ("upkeep",):
        assert _send(catalog, "maud", "PUT", holders, {"role": role, "principal": tidy.subject}).status_code == 200
    caplog.clear()

    assert credentials() == given
    issued = [r.__dict__ for r in caplog.records if r.__dict__.get("audit.action") == "vend_credentials"]
    assert [(r["audit.subject"], r["audit.tier"], r.get("audit.lock")) for r in issued] == [(tidy.subject, tier, "pii") for tier in given.values()]
    assert any(relation == "can_read_data" for relation, *_ in _denials(caplog)) is not bool(given), "nobody who is let in leaves a refusal"

    assert _define(catalog, "maud", name="secret").status_code == 200
    assert _send(catalog, "maud", "PUT", f"{LOCKS}/locks/secret/places", {"kind": "table", "id": ORDERS}).status_code == 200
    assert credentials() == {}, "one of the two locks does not name it"


def test_nobody_but_the_accounts_the_release_names_keeps_the_rung_that_opens_files_under_every_lock(
    estate: Administered, caplog: pytest.LogCaptureFixture
) -> None:
    catalog, _ = estate
    _locked(catalog)
    app_of(catalog.client).dependency_overrides[get_vendor] = RecordingVendor
    rita, tidy = catalog.person("rita"), "dex-client~tidy"
    past_the_doors = {(rita, "maintenance", warehouse) for warehouse in ("warehouse:wh-acme", "warehouse:lance_catalog")}
    kept = {(fga_ids.user_object(each), "maintenance", "warehouse:wh-acme") for each in (CATALOG_ACCOUNT, tidy)}
    by_hand = {"user": rita, "relation": "maintenance", "object": "warehouse:wh-acme"}

    def _opens() -> int:
        return _send(catalog, "rita", "POST", f"{_MANAGED}/credentials?tier=maintain").status_code

    caplog.clear()
    assert _refused(_send(catalog, "root", "POST", "/management/v1/access/tuples", by_hand)) == (403, 15)
    assert [r.__dict__["audit.reason"] for r in caplog.records if r.__dict__.get("audit.relation") == "maintenance"] == ["managed_by_git"]
    catalog.store.write(*past_the_doors, *kept)
    assert _opens() == 200, "the lock does not hold for this rung"
    caplog.clear()

    assert _repair(estate, maintainers=[tidy]) == {"relation_changed": 2}

    assert {tup for tup in catalog.store.tuples() if tup[1] == "maintenance"} == kept
    assert _opens() == 403
    alarms = [r.__dict__ for r in caplog.records if r.message == "lock_changed_outside_its_doors"]
    assert {(r["user"], r["relation"], r["object"], r["done"]) for r in alarms} == {(*tup, "deleted") for tup in past_the_doors}
    audited = {r.__dict__["audit.resource"] for r in caplog.records if r.__dict__.get("audit.action") == "access_tuple_delete"}
    assert audited == {obj for _, _, obj in past_the_doors}
    catalog.store.write((rita, "maintenance", "warehouse:wh-acme"))
    assert _send(catalog, "root", "DELETE", "/management/v1/access/tuples", by_hand).status_code == 200, "who sees it may take it at once"
    assert _opens() == 403


def test_a_refusal_alone_asks_about_a_lock_and_stands_where_that_goes_unanswered(
    estate: Administered, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """dina sees the table and may not read it, so what rita is answered can be compared with a refusal no lock makes."""
    catalog, _ = estate
    catalog.ok(f"/management/v1/table/{ORDERS}/access/grant", "root", json={"user": "dex~dina", "relation": "describer"})
    asked: list[str] = []
    unanswered: set[str] = set()
    stopped: list[bool] = []
    check, batch_check = OpenFgaClient.check, OpenFgaClient.batch_check

    async def one(client: OpenFgaClient, body: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the SDK call's own arguments
        asked.append(body.relation)
        return await check(client, body, *args, **kwargs)

    async def several(client: OpenFgaClient, body: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the SDK call's own arguments
        relations = {question.relation for question in body.checks}
        asked.append("+".join(sorted(relations)))
        if stopped and "blocked" in relations:
            raise asyncio.CancelledError
        if relations & unanswered:
            raise ApiException(status=503, reason="Service Unavailable")
        return await batch_check(client, body, *args, **kwargs)

    monkeypatch.setattr(OpenFgaClient, "check", one)
    monkeypatch.setattr(OpenFgaClient, "batch_check", several)

    def counts(user: str, door: str = f"{_ON_ORDERS}/count_rows") -> tuple[int, str, list[str], list[tuple[object, ...]]]:
        asked.clear()
        caplog.clear()
        answer = _send(catalog, user, "POST", door, {})
        return answer.status_code, answer.json()["detail"] if answer.status_code != 200 else "", list(asked), _denials(caplog)

    assert counts("rita") == (200, "", ["can_read_data"], [])
    assert counts("rita", f"{_MANAGED}/credentials") == (200, "", ["can_read_data+can_vend_read+can_vend_upkeep"], [])
    status, detail, questions, denied = counts("dina")
    assert (status, questions, denied) == (403, ["can_read_data", "blocked", "can_get_metadata"], [("can_read_data", "table", None)])
    _locked(catalog)
    assert counts("rita") == (status, detail, questions, [("can_read_data", "table", "refused")])
    unanswered.add("blocked")
    assert counts("rita") == (status, detail, questions, [("can_read_data", "table", "unknown")])
    stopped.append(True)
    with pytest.raises(CancelledError):
        counts("rita")
    assert _denials(caplog) == [("can_read_data", "table", "unknown")], "a request that is stopped while it asks leaves its record"


def _expects(catalog: GovernedCatalog, user: str, *names: str) -> Any:  # noqa: ANN401 — an httpx Response
    return _send(catalog, user, "PUT", f"{LOCKS}/expected-locks", {"names": list(names)})


def _expected(catalog: GovernedCatalog, user: str = "ann") -> dict[str, Any] | None:
    return _send(catalog, user, "GET", LOCKS).json()["expected_locks"]


def _who_reads(catalog: GovernedCatalog) -> list[str]:
    return [user for user in ("root", "owen", "rita") if _reads(catalog, user)]


def test_a_project_in_use_gives_nobody_a_row_from_the_name_it_expects_until_that_lock_stands(estate: Administered) -> None:
    catalog, _ = estate
    _locked_by_maud(catalog)
    door = f"{LOCKS}/locks/pii"
    assert _who_reads(catalog) == ["root", "owen", "rita"]

    assert _expects(catalog, "maud", "pii").json() == {"names": ["pii"], "missing": ["pii"], "waits": True}
    assert _send(catalog, "maud", "PUT", f"{door}/holders", {"role": "cleared", "principal": "dex~rita"}).status_code == 200
    assert _who_reads(catalog) == [], "the lock lies nowhere yet, so its clearance lets nobody in"
    assert _send(catalog, "root", "POST", f"/v1/table/{ORDERS}/drop", {}).status_code == 200, "a table in the trash has not ended"
    assert _send(catalog, "root", "POST", f"/management/v1/table/{ORDERS}/undrop", {}).status_code == 200

    sales = {"kind": "namespace", "id": SALES}
    assert _send(catalog, "maud", "PUT", f"{door}/places", sales).status_code == 200
    assert _expected(catalog) == {"names": ["pii"], "missing": [], "waits": False}
    assert _who_reads(catalog) == ["rita"]

    assert _send(catalog, "maud", "DELETE", f"{door}/places", sales).status_code == 200
    assert _expects(catalog, "maud", "pii").json() == {"names": ["pii"], "missing": ["pii"], "waits": False}, "only a name that is added shuts it"
    assert _who_reads(catalog) == ["root", "owen", "rita"]


@pytest.mark.parametrize(
    ("method", "path", "naming", "times"),
    [
        pytest.param("POST", f"/v1/table/{ORDERS}/deregister", ("gate_shut", "FOR SHARE"), 2, id="a-table-that-ends-before-its-name-goes-and-with-its-row"),
        pytest.param("POST", "/v1/namespace/wh-acme$empty/drop", ("gate_shut", "starts_with"), 0, id="a-namespace-looks-for-no-table"),
        pytest.param("GET", "/management/v1/projects", ("label_definitions",), 1, id="all-the-projects-of-a-list-at-once"),
    ],
)
def test_what_the_gate_of_a_project_that_does_not_wait_costs(estate: Administered, method: str, path: str, naming: tuple[str, ...], times: int) -> None:
    catalog, _ = estate
    catalog.ok("/v1/namespace/wh-acme$empty/create", "root", json={})
    for project in ("first", "second"):
        catalog.ok("/management/v1/projects", "root", json={"id": project, "expects_locks": ["pii"]})
    with statements_naming("sjobod.") as ran:
        assert _send(catalog, "root", method, path, {}).status_code == 200
    assert sum(all(name in one.statement for name in naming) for one in ran) == times


_WAITS = f"can_read_data required on table:{ORDERS}: project 'acme' waits for the locks it expects, and until they stand nobody reads or writes rows in it"


@pytest.mark.parametrize(
    ("user", "door", "detail"),
    [
        pytest.param("root", "count_rows", f"{_WAITS}; missing: pii", id="the-estates-admin-sees-the-labels"),
        pytest.param("mo", "count_rows", f"{_WAITS}; missing: pii", id="so-does-a-member"),
        pytest.param("rita", "count_rows", _WAITS, id="a-reader-of-one-table-does-not"),
        pytest.param("an agent for root", "count_rows", _WAITS, id="nor-an-agent-under-a-permit-though-a-member"),
        pytest.param("nora", "count_rows", f"can_read_data required on table:{ORDERS}", id="a-stranger-learns-nothing"),
        pytest.param("owen", "describe", _WAITS.replace(f"{ORDERS}:", f"{ORDERS} to vend credentials:"), id="a-credential"),
        pytest.param("owen", "batch-commit", _WAITS.replace("can_read_data required", "permission denied"), id="a-batch"),
        pytest.param("owen", "delete", _WAITS.replace("can_read_data", "can_write_data"), id="a-write-of-rows"),
    ],
)
def test_a_refusal_says_that_the_project_waits_and_names_its_locks_to_who_sees_its_labels(
    estate: Administered,
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    user: str,
    door: str,
    detail: str,
) -> None:
    catalog, _ = estate
    app_of(catalog.client).dependency_overrides[get_vendor] = RecordingVendor
    catalog.store.write(("warehouse:wh-acme", "child", PROJECT), *((fga_ids.user_object(who), "member", PROJECT) for who in ("dex~mo", "dex-client~agent")))
    for member in ("dex~mo", "dex-client~agent"):
        catalog.ok(f"/management/v1/table/{ORDERS}/access/grant", "root", json={"user": member, "relation": "reader"})
    covered = {"account": "dex-client~agent", "objects": [{"kind": "table", "id": ORDERS, "rung": "reader"}]}
    permit = catalog.ok("/management/v1/permits", "root", json=covered | {"ends_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()})
    under_it = {"Authorization": f"Bearer {dex_issuer.mint_client('agent', audience='lance-catalog')}", "x-lance-permit": permit["id"]}
    _locked_by_maud(catalog)
    _expects(catalog, "maud", "pii")
    path = f"/v1/table/{door}" if door == "batch-commit" else f"/v1/table/{ORDERS}/{door}"
    bodies = {
        "describe": {"vend_credentials": True},
        "batch-commit": {"operations": [{"deregister_table": {"id": ORDERS.split("$")}}]},
        "delete": {"predicate": "true"},
    }
    signed_in = under_it if user == "an agent for root" else catalog.bearer(user)
    answer = catalog.client.post(path, json=bodies.get(door, {}), headers=signed_in)
    problem = answer.json()
    told = "permissiondeniederror" if user == "nora" else "projectwaitsforlockserror"
    assert (answer.status_code, problem.get("code"), problem.get("detail", answer.text)) == (403, 15, detail)
    assert problem["type"] == f"https://lance.org/problems/{told}"


@pytest.mark.parametrize(
    ("user", "managed_by", "names", "refused"),
    [
        pytest.param("ann", None, [], (403, 15), id="the-projects-admin-takes-none-off"),
        pytest.param("maud", "git", [], (403, 15), id="nor-a-lock-manager-where-git-declares"),
        pytest.param("maud", None, ["pii", "pii"], (400, 13), id="a-name-twice"),
        pytest.param("maud", None, [f"lock{n}" for n in range(21)], (400, 13), id="one-too-many"),
    ],
)
def test_who_may_not_change_what_a_project_expects_changes_nothing(  # noqa: PLR0913 — the case's own columns and its fixtures
    estate: Administered, catalog_database: PostgresDatabase, user: str, managed_by: str | None, names: list[str], refused: tuple[int, int]
) -> None:
    catalog, _ = estate
    _locked_by_maud(catalog)
    _expects(catalog, "maud", "pii")
    with psycopg.connect(catalog_database.url) as connection:
        connection.execute("UPDATE sjobod.projects SET managed_by = %s WHERE id = 'acme'", (managed_by,))
    assert _refused(_expects(catalog, user, *names)) == refused
    assert (_expected(catalog), _who_reads(catalog)) == ({"names": ["pii"], "missing": ["pii"], "waits": True}, [])


def test_an_installation_made_from_git_gives_out_no_row_before_its_locks_stand(estate: Administered) -> None:
    """The order is the worst one: the tables' warehouse before the lock, the manager after it, and one place's warehouse last."""
    catalog, _ = estate
    catalog.store.write(*((catalog.person("gitops"), role, "estate:sjobod") for role in ("operator", "lock_operator")))
    lab, runs, late, project = "wh-new$lab", "wh-new$lab$runs", "wh-late$lab", "/management/v1/projects/new"
    catalog.ok("/management/v1/projects", "gitops", json={"id": "new", "managed_by": "git", "expects_locks": ["pii"]})
    catalog.store.write((catalog.person("nils"), "admin", "project:new"))
    place = {"kind": "namespace", "id": lab}
    definition = {"name": "pii", "scope": ["table", "namespace"], "kind": "marker", "locked": True, "places": [lab, late]}
    defined = _send(catalog, "gitops", "POST", f"{project}/labels/define", definition)
    assert (defined.status_code, defined.json().get("places")) == (200, [late, lab]), defined.text
    assert _refused(_send(catalog, "gitops", "PUT", f"{project}/locks/pii/places", place)) == (404, 1), "its warehouse is not there"
    catalog.ok("/management/v1/warehouses", "gitops", json={"id": "wh-new", "project": "new", "bucket": "wh-new-bucket", "managed_by": "git"})
    catalog.ok(f"/v1/namespace/{lab}/create", "nils", json={})

    def may_create() -> int:
        return catalog.client.post(f"/v1/table/{runs}/create", content=ROWS, headers=catalog.bearer("nils") | _ARROW).status_code

    assert may_create() == 403
    assert _send(catalog, "gitops", "PUT", f"{project}/lock-managers", {"principal": "dex~maud"}).is_success
    assert may_create() == 403, "the lock lies nowhere"
    assert _send(catalog, "gitops", "PUT", f"{project}/locks/pii/places", place).is_success
    assert _send(catalog, "nils", "GET", project).json()["expected_locks"] == {"names": ["pii"], "missing": ["pii"], "waits": True}
    catalog.ok("/management/v1/warehouses", "gitops", json={"id": "wh-late", "project": "new", "bucket": "wh-late-bucket", "managed_by": "git"})
    assert _send(catalog, "gitops", "PUT", f"{project}/locks/pii/places", {"kind": "namespace", "id": late}).is_success
    assert _send(catalog, "nils", "GET", project).json()["expected_locks"] == {"names": ["pii"], "missing": [], "waits": False}
    assert (may_create(), _reads(catalog, "root", runs)) == (403, False), "the lock itself refuses now"


_LATER = "wh-acme$later"


@pytest.mark.parametrize(
    ("last", "named", "readers"),
    [
        pytest.param(
            lambda catalog: _send(catalog, "maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": SALES}),
            [_LATER, SALES],
            [],
            id="a-lock-manager-places-it-there",
        ),
        pytest.param(lambda catalog: _define(catalog, "gitops", places=[_LATER]), [_LATER], ["root", "owen", "rita"], id="git-names-that-place-no-more"),
        pytest.param(
            lambda catalog: _send(catalog, "gitops", "POST", f"{LOCKS}/locks/pii/release", {"managers": []}),
            [],
            ["root", "owen", "rita"],
            id="git-lets-go-of-the-lock",
        ),
    ],
)
def test_a_project_waits_until_its_lock_lies_on_every_place_that_git_names(
    estate: Administered, last: Callable[[GovernedCatalog], Any], named: list[str], readers: list[str]
) -> None:
    catalog, _ = estate
    catalog.store.write((catalog.person("gitops"), "lock_operator", "estate:sjobod"))
    _locked_by_maud(catalog)
    assert _define(catalog, "gitops", places=[SALES, _LATER]).is_success
    assert _expects(catalog, "gitops", "pii").is_success
    assert _send(catalog, "gitops", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": _LATER}).is_success
    assert (_expected(catalog), _who_reads(catalog)) == ({"names": ["pii"], "missing": ["pii"], "waits": True}, [])

    assert last(catalog).status_code == 200
    assert (_expected(catalog), _who_reads(catalog)) == ({"names": ["pii"], "missing": [], "waits": False}, readers)
    assert _send(catalog, "maud", "GET", f"{LOCKS}/locks/pii").json()["definition"]["places"] == named
    assert "places" not in _send(catalog, "ann", "GET", f"{LOCKS}/labels").json()[0], "a member of the project may not see every namespace"


@pytest.mark.parametrize(
    ("user", "body", "refused"),
    [
        pytest.param("maud", {"places": [SALES]}, (400, 13), id="from-a-lock-manager"),
        pytest.param("ann", {"places": [SALES], "locked": False}, (400, 13), id="for-a-label"),
        pytest.param("gitops", {"places": ["wh-acme"]}, (400, 13), id="a-whole-warehouse"),
        pytest.param("gitops", {"places": ["wh-other$sales"]}, (404, 1), id="in-another-project"),
    ],
)
def test_a_definition_names_places_for_git_alone_and_in_the_project(estate: Administered, user: str, body: dict[str, Any], refused: tuple[int, int]) -> None:
    catalog, _ = estate
    catalog.ok("/management/v1/projects", "root", json={"id": "other"})
    catalog.serve_warehouse({"id": "wh-other", "project": "other"})
    catalog.store.write((catalog.person("gitops"), "lock_operator", "estate:sjobod"))
    assert _send(catalog, "root", "PUT", MANAGERS, {"principal": "dex~maud"}).is_success
    assert _refused(_define(catalog, user, **body)) == refused
    assert _send(catalog, "ann", "GET", f"{LOCKS}/labels").json() == []


def test_git_alone_locks_a_namespace_that_is_not_made_yet(estate: Administered) -> None:
    catalog, _ = estate
    catalog.store.write((catalog.person("gitops"), "lock_operator", "estate:sjobod"))
    _locked_by_maud(catalog)
    door, place = f"{LOCKS}/locks/pii", {"kind": "namespace", "id": "wh-acme$later"}
    assert _refused(_send(catalog, "maud", "PUT", f"{door}/places", place)) == (404, 1)

    placed = _send(catalog, "gitops", "PUT", f"{door}/places", place).json()["places"]
    assert [(one["id"], one["state"], one["exists"]) for one in placed] == [("wh-acme$later", "locked", False)]
    catalog.ok("/v1/namespace/wh-acme$later/create", "root", json={})
    [there] = _send(catalog, "maud", "GET", door).json()["places"]
    assert there["exists"] is True
    made = {"id": ["wh-acme", "later", "runs"], "location": None}
    assert _send(catalog, "root", "POST", "/v1/table/wh-acme$later$runs/declare", made).status_code == 403


@pytest.mark.parametrize(
    ("step", "taken"),
    [
        pytest.param("write_tuples", False, id="before-it-shut"),
        pytest.param("delete_tuples", False, id="before-it-opened"),
        pytest.param("delete_tuples", True, id="opened-before-its-row-said-so"),
    ],
)
def test_a_gate_whose_request_stopped_is_finished_by_the_timer(estate: Administered, monkeypatch: pytest.MonkeyPatch, step: str, taken: bool) -> None:
    catalog, _ = estate
    _locked_by_maud(catalog)
    door, place = f"{LOCKS}/locks/pii", {"kind": "namespace", "id": SALES}
    assert _send(catalog, "maud", "PUT", f"{door}/holders", {"role": "cleared", "principal": "dex~rita"}).is_success
    if step == "delete_tuples":
        _expects(catalog, "maud", "pii")
    real = getattr(fga_writes, step)

    async def _stops_there(client: OpenFgaClient, tuples: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's arguments
        if any(tup.relation == "everyone" for tup in tuples):
            if taken:
                await real(client, tuples, **kwargs)
            await _stops()
        return await real(client, tuples, **kwargs)

    with monkeypatch.context() as stopping:
        stopping.setattr(fga_writes, step, _stops_there)
        stopped = _expects(catalog, "maud", "pii") if step == "write_tuples" else _send(catalog, "maud", "PUT", f"{door}/places", place)
    assert stopped.status_code == 503, stopped.text
    shut = step == "write_tuples"
    missing = ["pii"] if shut else []
    assert _expected(catalog) == {"names": ["pii"], "missing": missing, "waits": True}, "the row says so until the gate is open"

    _tick(estate)
    assert (_expected(catalog), _who_reads(catalog)) == ({"names": ["pii"], "missing": missing, "waits": shut}, [] if shut else ["rita"])


def test_a_deleted_project_leaves_nothing_of_its_gate(estate: Administered) -> None:
    catalog, _ = estate
    before = catalog.store.tuples()
    catalog.ok("/management/v1/projects", "root", json={"id": "brief", "expects_locks": ["pii"]})
    assert "everyone" in {relation for _, relation, _ in catalog.store.tuples() - before}

    assert _send(catalog, "root", "DELETE", "/management/v1/projects/brief").status_code == 200
    assert catalog.store.tuples() == before


def test_the_repair_keeps_a_gate_shut_and_tells_of_what_would_let_somebody_past_it(estate: Administered, caplog: pytest.LogCaptureFixture) -> None:
    catalog, _ = estate
    _locked_by_maud(catalog)
    before = catalog.store.tuples()
    _expects(catalog, "maud", "pii")
    gate = catalog.store.tuples() - before
    [edge] = [tup for tup in gate if tup[1] == "lock"]
    [switch] = [tup for tup in gate if tup[1] == "everyone"]
    assert (edge[2], switch) == ("warehouse:wh-acme", ("user:*", "everyone", edge[0]))
    assert _repair(estate) == {}
    for user, relation, obj in gate:
        answer = _send(catalog, "root", "DELETE", "/management/v1/access/tuples", {"user": user, "relation": relation, "object": obj})
        assert answer.status_code == 403, answer.text

    catalog.store.delete(edge, switch)
    assert _repair(estate) == {}
    assert gate <= catalog.store.tuples()

    past = (catalog.person("rita"), "cleared", edge[0])
    catalog.store.write(past)
    caplog.clear()
    assert _repair(estate) == {"clearance_without_a_row": 1}
    assert (past in catalog.store.tuples(), _who_reads(catalog)) == (False, [])


@pytest.mark.parametrize(
    ("user", "holder", "refused"),
    [
        pytest.param("maud", {"role": "cleared", "principal": "role:acme/readers#assignee"}, (400, 13), id="a-role"),
        pytest.param("maud", {"role": "cleared", "principal": "*"}, (400, 13), id="everybody"),
        pytest.param("maud", {"role": "cleared", "principal": "dex~rita", "ends_at": "2020-01-01T00:00:00Z"}, (400, 13), id="an-end-gone-by"),
        pytest.param("maud", {"role": "cleared", "principal": "dex~rita", "ends_at": "2999-01-01T00:00:00Z"}, (400, 13), id="an-end-too-far"),
        pytest.param("maud", {"role": "upkeep", "principal": "dex~rita"}, (400, 13), id="a-person-for-upkeep"),
        pytest.param("maud", {"role": "upkeep", "principal": "dex-client~tidy", "ends_at": "2999-01-01T00:00:00Z"}, (400, 13), id="an-end-for-upkeep"),
        pytest.param("ann", {"role": "cleared", "principal": "dex~ann"}, (403, 15), id="the-projects-admin"),
        pytest.param("owen", {"role": "upkeep", "principal": "dex-client~tidy"}, (403, 15), id="the-tables-owner"),
    ],
)
def test_a_holder_nobody_may_name_is_refused(estate: Administered, user: str, holder: dict[str, str], refused: tuple[int, int]) -> None:
    catalog, _ = estate
    door = _locked(catalog)
    held = catalog.store.tuples()
    assert _refused(_send(catalog, user, "PUT", f"{door}/holders", holder)) == refused
    assert catalog.store.tuples() == held
    shown = _send(catalog, "maud", "GET", door).json()
    assert (shown["cleared"], shown["upkeep"]) == ([], []), "nothing of it is kept"
    allowed = {"role": "upkeep", "principal": "dex-client~tidy"}
    assert [one["principal"] for one in _send(catalog, "maud", "PUT", f"{door}/holders", allowed).json()["upkeep"]] == ["dex-client~tidy"]


@pytest.mark.parametrize(
    ("place", "refused"),
    [
        pytest.param({"kind": "namespace", "id": "wh-acme"}, (400, 13), id="a-whole-warehouse"),
        pytest.param({"kind": "namespace", "id": "wh-acme$nowhere"}, (404, 1), id="an-absent-namespace"),
        pytest.param({"kind": "table", "id": "wh-other$sales$orders"}, (404, 4), id="another-projects-table"),
    ],
)
def test_a_place_no_lock_of_the_project_may_lie_on_is_refused(estate: Administered, place: dict[str, str], refused: tuple[int, int]) -> None:
    catalog, _ = estate
    door = _locked(catalog)
    catalog.ok("/management/v1/projects", "root", json={"id": "other"})
    catalog.serve_warehouse({"id": "wh-other", "project": "other"})
    catalog.store.write(("project:other", "project", "warehouse:wh-other"))
    catalog.ok("/v1/namespace/wh-other$sales/create", "root", json={})
    catalog.create_table("root", "wh-other$sales$orders")
    assert _refused(_send(catalog, "maud", "PUT", f"{door}/places", place)) == refused


def _names(catalog: GovernedCatalog, user: str, query: str = "") -> list[list[str] | int]:
    """The warehouses, the namespaces of `wh-acme`, the tables of its `sales` and the tables of every warehouse, as listed to `user`.

    A listing that is refused is given as its status.
    """
    listings = (
        ("/v1/namespace/$/list", "namespaces"),
        ("/v1/namespace/wh-acme/list", "namespaces"),
        (f"/v1/namespace/{SALES}/table/list{query}", "tables"),
        (f"/v1/table{query}", "tables"),
    )
    answers = [(_send(catalog, user, "GET", path), named) for path, named in listings]
    return [answer.json()[named] if answer.status_code == 200 else answer.status_code for answer, named in answers]


def test_a_lock_manager_finds_the_names_in_their_project_alone(estate: Administered) -> None:
    catalog, _ = estate
    catalog.ok("/management/v1/projects", "root", json={"id": "other"})
    catalog.serve_warehouse({"id": "wh-other", "project": "other"})
    catalog.store.write(("project:other", "project", "warehouse:wh-other"))
    catalog.ok("/v1/namespace/wh-other$sales/create", "root", json={})
    catalog.create_table("root", "wh-other$sales$orders")
    catalog.create_table("root", f"{SALES}$hidden")
    for project, manager in (("acme", "maud"), ("other", "max")):
        _managers(_send(catalog, "root", "PUT", f"/management/v1/projects/{project}/lock-managers", {"principal": f"dex~{manager}"}))

    assert _names(catalog, "maud") == [["wh-acme"], ["sales"], ["hidden", "orders"], [f"{SALES}$hidden", ORDERS]]
    assert _names(catalog, "max") == [["wh-other"], 403, 403, ["wh-other$sales$orders"]]
    assert _names(catalog, "rita") == [["wh-acme"], ["sales"], ["orders"], [ORDERS]], "who manages no lock sees what they are granted"
    assert _names(catalog, "maud", "?include_declared=false")[2:] == [[], []], "whether a table was ever written is more than its name"

    assert _managers(_send(catalog, "root", "DELETE", MANAGERS, {"principal": "dex~maud"})) == []
    assert _names(catalog, "maud") == [[], 403, 403, []]


def test_a_lock_manager_is_told_nothing_of_a_table_but_its_name(estate: Administered) -> None:
    catalog, _ = estate
    _locked_by_maud(catalog)

    def told(door: tuple[str, str], name: str) -> tuple[int, int | None, str]:
        method, template = door
        path = router_walk.PARAM.sub(lambda match: name if match.group(1) == "id" else "1", template)
        answer = _send(catalog, "maud", method, path, None if method == "GET" else {})
        if answer.is_success:
            return answer.status_code, None, ""
        return *_refused(answer), answer.json()["detail"].replace(name, "")

    doors = [(method, template) for template, route in router_walk.mounted() if "/table/{id}" in template for method in route.methods or ()]
    answers = {door: (told(door, ORDERS), told(door, f"{SALES}$nothing")) for door in doors}
    assert len(answers) > 50
    assert {door: told for door, told in answers.items() if told[0] != told[1] or told[0][0] < 400} == {}, "a listed name is refused as an absent one"

    assert catalog.ok("/management/v1/tables/figures", "maud", json={"tables": [ORDERS]})["tables"] == [{"name": ORDERS, "state": "not_found"}]
    assert _send(catalog, "maud", "GET", "/management/v1/tables").json()["tables"] == [], "the search also tells uuids, protection and labels"


OPEN = "wh-acme$open"
_PII, _GDPR, _AT_BOTH = (("pii", SALES),), (("gdpr", SALES),), (("pii", SALES), ("pii", OPEN))
_NOT_THERE = f"can_accept_moved_table required on namespace:{OPEN}"
_LEFT_BEHIND = f"can_move required on table:{ORDERS}"


def _may_rename(catalog: GovernedCatalog) -> None:
    """Let `owen` and `maud` move the table to `OPEN`, and `mila` and `cora` only rename it where it is."""
    catalog.ok(f"/v1/namespace/{OPEN}/create", "root", json={})
    grants = [(f"table/{ORDERS}", who, rung) for who, rung in (("mila", "modifier"), ("cora", "owner"), ("maud", "owner"))]
    grants += [(f"namespace/{where}", who, "creator" if who == "cora" else "writer") for where in (SALES, OPEN) for who in ("owen", "mila", "cora", "maud")]
    for where, who, rung in grants:
        catalog.ok(f"/management/v1/{where}/access/grant", "root", json={"user": f"dex~{who}", "relation": rung})


def _places(catalog: GovernedCatalog, method: str, lock: str, where: str) -> Any:  # noqa: ANN401 — an httpx Response
    return _send(catalog, "maud", method, f"{LOCKS}/locks/{lock}/places", {"kind": "table" if where == ORDERS else "namespace", "id": where})


def _lay(catalog: GovernedCatalog, *lies: tuple[str, str], cleared: str | None = None) -> None:
    """Define the locks `pii` and `gdpr`, let each lie where `lies` says, and let `cleared` past both."""
    _locked_by_maud(catalog)
    assert _define(catalog, "maud", name="gdpr").status_code == 200
    for lock, where in lies:
        assert _places(catalog, "PUT", lock, where).status_code == 200
    for lock in ("pii", "gdpr") if cleared else ():
        let_in = _send(catalog, "maud", "PUT", f"{LOCKS}/locks/{lock}/holders", {"role": "cleared", "principal": f"dex~{cleared}"})
        assert let_in.status_code == 200, let_in.text


def _rename(catalog: GovernedCatalog, user: str, *, into: str) -> Any:  # noqa: ANN401 — an httpx Response
    return _send(catalog, user, "POST", f"/v1/table/{ORDERS}/rename", {"new_table_name": "moved", "new_namespace_id": into.split("$")})


@pytest.mark.parametrize(
    ("user", "cleared", "lies", "into", "refusal"),
    [
        pytest.param("owen", False, _PII, SALES, None, id="an-owner-within-a-locked-namespace"),
        pytest.param("mila", False, _PII, SALES, None, id="a-modifier-within-a-locked-namespace"),
        pytest.param("cora", False, _PII, SALES, None, id="a-creator-within-a-locked-namespace"),
        pytest.param("owen", False, (), OPEN, None, id="an-owner-between-two-open-namespaces"),
        pytest.param("mila", False, (), OPEN, f"can_move_under_same_locks required on table:{ORDERS}", id="a-modifier-moves-no-table"),
        pytest.param("cora", False, (), OPEN, _NOT_THERE, id="a-creator-brings-no-table-in"),
        pytest.param("owen", False, _PII, OPEN, _LEFT_BEHIND, id="a-lock-left-behind"),
        pytest.param("owen", True, _PII, OPEN, _LEFT_BEHIND, id="a-lock-left-behind-by-a-cleared-owner"),
        pytest.param("maud", False, _PII, OPEN, None, id="a-lock-left-behind-by-its-manager"),
        pytest.param("owen", False, (("pii", OPEN),), OPEN, _NOT_THERE, id="into-a-lock"),
        pytest.param("owen", True, (("pii", OPEN),), OPEN, None, id="into-a-lock-by-a-cleared-owner"),
        pytest.param("maud", False, (("pii", OPEN),), OPEN, _NOT_THERE, id="into-a-lock-by-its-manager"),
        pytest.param("owen", False, _AT_BOTH, OPEN, _NOT_THERE, id="under-one-lock"),
        pytest.param("owen", True, _AT_BOTH, OPEN, None, id="under-one-lock-by-a-cleared-owner"),
        pytest.param("owen", True, _PII, f"{SALES}$eu", None, id="under-one-place-above-both"),
        pytest.param("owen", True, (*_AT_BOTH, *_GDPR), OPEN, _LEFT_BEHIND, id="one-of-two-left-behind"),
        pytest.param("owen", True, (*_AT_BOTH, ("gdpr", OPEN)), OPEN, None, id="one-more-at-the-target"),
        pytest.param("owen", False, (("pii", ORDERS),), OPEN, None, id="a-lock-of-its-own"),
        pytest.param("owen", False, (*_PII, ("pii", ORDERS)), OPEN, None, id="a-lock-of-its-own-that-lies-above-too"),
        pytest.param("owen", False, (*_GDPR, ("pii", ORDERS)), OPEN, _LEFT_BEHIND, id="a-lock-of-its-own-and-another-left-behind"),
    ],
)
def test_a_rename_is_refused_only_where_a_lock_would_stop_holding_or_has_not_cleared_the_mover(  # noqa: PLR0913 — the case
    estate: Administered, user: str, cleared: bool, lies: tuple[tuple[str, str], ...], into: str, refusal: str | None
) -> None:
    catalog, _ = estate
    _may_rename(catalog)
    catalog.ok(f"/v1/namespace/{SALES}$eu/create", "root", json={})
    _lay(catalog, *lies, cleared=user if cleared else None)

    answer = _rename(catalog, user, into=into)

    assert (answer.status_code, answer.json().get("detail")) == ((200, None) if refusal is None else (403, refusal))
    named = ORDERS if refusal is not None else f"{into}$moved"
    described = catalog.ok(f"/management/v1/table/{named}/labels/describe", "root", json={})["locks"]
    assert _reads(catalog, "rita", named) is not bool(described), "the locks that are shown are those that hold"
    if refusal is None:
        assert {lock["name"] for lock in described} == {lock for lock, where in lies if where == ORDERS or f"{into}$".startswith(f"{where}$")}


def test_a_rename_where_no_lock_lies_asks_two_questions_and_reads_the_places_once_at_most(estate: Administered, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog, _ = estate
    _may_rename(catalog)
    asked: list[str] = []
    check = OpenFgaClient.check

    async def one(client: OpenFgaClient, body: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the SDK call's own arguments
        asked.append(body.relation)
        return await check(client, body, *args, **kwargs)

    monkeypatch.setattr(OpenFgaClient, "check", one)

    def costs(into: str) -> tuple[list[str], int]:
        asked.clear()
        with statements_naming("sjobod.") as ran:
            assert _rename(catalog, "owen", into=into).status_code == 200
        return list(asked), sum("lock_places" in each.statement for each in ran)

    moved = costs(OPEN)
    catalog.create_table("owen", ORDERS)
    assert moved == (["can_move_under_same_locks", "can_accept_moved_table"], 1)
    assert costs(SALES) == (["can_drop", "can_rename_within"], 0)


@pytest.mark.parametrize(
    ("cleared", "lies", "changes", "answered"),
    [
        pytest.param(False, (), [("PUT", "pii", OPEN)], (403, 15, _NOT_THERE), id="a-lock-placed-at-the-target"),
        pytest.param(False, (), [("PUT", "pii", SALES)], (403, 15, _LEFT_BEHIND), id="a-lock-placed-at-the-source"),
        pytest.param(True, _AT_BOTH, [("DELETE", "pii", OPEN)], (403, 15, _LEFT_BEHIND), id="a-lock-lifted-at-the-target"),
        pytest.param(True, _AT_BOTH, [(), ("DELETE", "pii", OPEN)], (409, 14, None), id="a-lock-lifted-while-the-others-are-asked-about"),
    ],
)
def test_a_move_is_judged_by_the_places_as_they_are_once_it_is_recorded(  # noqa: PLR0913 — the case
    estate: Administered,
    monkeypatch: pytest.MonkeyPatch,
    cleared: bool,
    lies: tuple[tuple[str, str], ...],
    changes: list[tuple[str, str, str]],
    answered: tuple[int, int, str | None],
) -> None:
    catalog, _ = estate
    _may_rename(catalog)
    _lay(catalog, *lies, cleared="owen" if cleared else None)
    left = iter(changes)
    renames = rename.rename_table

    def _after_a_change(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's arguments
        if change := next(left, None):
            assert _places(catalog, *change).status_code == 200
        return renames(*args, **kwargs)

    monkeypatch.setattr(rename, "rename_table", _after_a_change)

    answer = _rename(catalog, "owen", into=OPEN)

    status, code, detail = answered
    assert _refused(answer) == (status, code)
    assert detail in (None, answer.json()["detail"])
    assert catalog.uuid("table", ORDERS, "root"), "it kept its name"


def test_a_place_waits_for_a_move_that_has_read_the_places_and_a_move_finds_one_that_is_not_laid_yet(
    two_connections: PostgresDatabase, estate: Administered, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog, _ = estate
    _may_rename(catalog)
    _lay(catalog)
    with monkeypatch.context() as patched:
        patched.setattr(lock_steps.fga_writes, "write_tuples", _stops)
        assert _refused(_places(catalog, "PUT", "gdpr", OPEN)) == (503, 17)
    assert _refused(_rename(catalog, "owen", into=OPEN)) == (409, 14), "whether `gdpr` holds there is not known"
    assert _places(catalog, "PUT", "gdpr", OPEN).status_code == 200
    assert _places(catalog, "DELETE", "gdpr", OPEN).status_code == 200

    judges = locks.require_judged
    with ThreadPoolExecutor(max_workers=1) as pool:
        placing: list[Future[Any]] = []

        async def _judged_as_a_lock_is_placed(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — the real one's arguments
            await judges(*args, **kwargs)
            placing.append(pool.submit(_places, catalog, "PUT", "pii", SALES))
            await run_in_threadpool(until_waiting_on_a_lock, two_connections, 1)

        monkeypatch.setattr(locks, "require_judged", _judged_as_a_lock_is_placed)
        assert _rename(catalog, "owen", into=OPEN).status_code == 200
        assert placing[0].result(timeout=30).status_code in (200, 409)


def test_the_repair_and_a_namespace_that_arrives_under_two_locks_do_not_wait_for_each_other(two_connections: PostgresDatabase, estate: Administered) -> None:
    catalog, _ = estate
    catalog.ok(f"/v1/namespace/{OPEN}/create", "root", json={})
    _lay(catalog, ("pii", OPEN), ("gdpr", OPEN))
    catalog.ok(f"/v1/namespace/{OPEN}/drop", "root", json={})
    with psycopg.connect(two_connections.url) as holder, ThreadPoolExecutor(max_workers=2) as pool:
        # Written again, the row with the lowest id is the last one a read without an order finds.
        lowest = "(SELECT id FROM sjobod.lock_places ORDER BY id LIMIT 1)"
        holder.execute(f"UPDATE sjobod.lock_places SET changed_at = changed_at WHERE id = {lowest}")
        holder.commit()
        holder.execute(f"SELECT id FROM sjobod.lock_places WHERE id = {lowest} FOR SHARE")
        repairing = pool.submit(_repair, estate)
        until_waiting_on_a_lock(two_connections, 1)
        creating = pool.submit(_send, catalog, "root", "POST", f"/v1/namespace/{OPEN}/create", {})
        until_waiting_on_a_lock(two_connections, 2, unless=creating.done)
        holder.commit()
        created = creating.result(timeout=30)
        assert created.status_code == 200, created.text
        assert repairing.result(timeout=30) == {}


class _Died(BaseException):
    """The process that served the move was killed. A `BaseException`, so that the move undoes nothing."""


@pytest.mark.parametrize(
    ("step", "carried_out", "holds_at", "named"),
    [
        pytest.param("_move_inheritance_to_the_destination", False, OPEN, ORDERS, id="recorded"),
        pytest.param("_move_inheritance_to_the_destination", True, OPEN, ORDERS, id="inheriting-from-the-target"),
        pytest.param("_move_inheritance_to_the_destination", True, ORDERS, ORDERS, id="inheriting-from-the-target-under-a-lock-of-its-own"),
        pytest.param("_register_destination", False, OPEN, f"{OPEN}$moved", id="without-a-name"),
        pytest.param("_register_destination", True, OPEN, f"{OPEN}$moved", id="under-its-new-name"),
        pytest.param("_arrive", True, OPEN, f"{OPEN}$moved", id="arrived"),
    ],
)
def test_a_move_that_dies_leaves_the_table_under_the_lock_of_both_sides_and_no_place_on_the_way_changes_meanwhile(  # noqa: PLR0913 — the case
    estate: Administered, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, step: str, carried_out: bool, holds_at: str, named: str
) -> None:
    catalog, _ = estate
    _may_rename(catalog)
    _lay(catalog, *_PII, ("pii", holds_at), cleared="owen")
    table = f"table:{catalog.uuid('table', ORDERS, 'root')}"
    renames, steps = rename.rename_table, getattr(rename, step)

    def _dies(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — the real one's arguments
        if carried_out:
            steps(*args, **kwargs)
        raise _Died

    def _until_it_dies(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's arguments
        try:
            return renames(*args, **kwargs)
        except _Died:
            raise ServiceUnavailableError("the process died") from None

    def rita_reads() -> bool:
        assert catalog.client.portal is not None
        question = ClientCheckRequest(user=catalog.person("rita"), relation="can_read_data", object=table)
        past_the_cache = {"consistency": ConsistencyPreference.HIGHER_CONSISTENCY}
        return bool(catalog.client.portal.call(app_of(catalog.client).state.fga.check, question, past_the_cache).allowed)

    with monkeypatch.context() as patched:
        patched.setattr(rename, step, _dies)
        patched.setattr(rename, "rename_table", _until_it_dies)
        assert _refused(_rename(catalog, "owen", into=OPEN)) == (503, 17)
    assert not rita_reads()

    assert _refused(_places(catalog, "DELETE", "pii", holds_at)) == (409, 14)
    assert not rita_reads(), "the table may inherit from there, while its name still shows it at the source"
    assert _refused(_places(catalog, "PUT", "gdpr", SALES)) == (409, 14), "its door does not say that it holds for the table"

    (owed,) = seeding.owed_tables(catalog_database.url)
    seeding.age_table_step(catalog_database.url, owed, by=2 * LEASE)
    _tick(estate)
    assert catalog.uuid("table", named, "root") == table.removeprefix("table:")
    assert rita_reads() is False, "the lift is still owed"
    _a_minute_passes(catalog_database)
    assert _tick(estate).failed == 0
    lying = catalog.ok(f"/management/v1/table/{named}/labels/describe", "root", json={})["locks"]
    assert [lock["name"] for lock in lying] == (["gdpr", "pii"] if named == ORDERS else [])
    assert rita_reads() is not bool(lying)

"""A project's locks: who manages them, where they lie, whom they let in, and what a stopped request leaves.

`root` administers the estate, `ann` the project, and `maud` manages its locks. `owen` owns the table and `rita` reads it.
"""

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from lance_namespace import ServiceUnavailableError

from catalog.api import lock_steps, owed_steps
from catalog.api.ticks import Tick
from catalog.core.config import get_settings
from lakehouse.governed.audit import AUDIT_LOGGER
from tests.app_state import app_of
from tests.control_emitter_double import ControlEmitterDouble
from tests.governed_catalog import GovernedCatalog
from tests.postgres_server import PostgresDatabase


PROJECT = "project:acme"
LOCKS = "/management/v1/projects/acme"
MANAGERS = f"{LOCKS}/lock-managers"
SALES, ORDERS = "wh-acme$sales", "wh-acme$sales$orders"

type Administered = tuple[GovernedCatalog, ControlEmitterDouble]


@pytest.fixture
def estate(administered: Administered, caplog: pytest.LogCaptureFixture) -> Administered:
    catalog, told = administered
    catalog.ok("/management/v1/projects", "root", json={"id": "acme"})
    catalog.serve_warehouse({"id": "wh-acme", "project": "acme"})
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


def _refused(answer: Any) -> tuple[int, int]:  # noqa: ANN401 — an httpx Response
    return answer.status_code, answer.json()["code"]


def _managers(answer: Any) -> list[str]:  # noqa: ANN401 — an httpx Response
    assert answer.status_code == 200, answer.text
    return [manager["principal"] for manager in answer.json()["managers"]]


def test_the_last_manager_of_a_placed_lock_stays_unless_they_leave_the_estate(estate: Administered, caplog: pytest.LogCaptureFixture) -> None:
    catalog, told = estate
    maud, mina = {"principal": "dex~maud"}, {"principal": "dex~mina"}
    manages = (catalog.person("maud"), "lock_manager", PROJECT)

    assert _refused(_send(catalog, "ann", "PUT", MANAGERS, maud)) == (403, 15), "a project's admin appoints no lock manager"
    assert _managers(_send(catalog, "root", "PUT", MANAGERS, maud)) == ["dex~maud"]
    assert manages in catalog.store.tuples()
    assert _managers(_send(catalog, "root", "DELETE", MANAGERS, maud)) == [], "a project whose locks lie nowhere needs no manager"
    assert manages not in catalog.store.tuples()
    assert [(e.action, e.object_id, e.extra["relation"], e.extra["subject"], e.actor) for e in told.events] == [
        (action, PROJECT, "lock_manager", "user:dex~maud", "user:dex~root") for action in ("grant_added", "grant_revoked")
    ]

    _locked(catalog)
    assert _refused(_send(catalog, "root", "DELETE", MANAGERS, maud)) == (409, 14)
    assert _managers(_send(catalog, "root", "PUT", MANAGERS, mina)) == ["dex~maud", "dex~mina"]
    assert _managers(_send(catalog, "root", "DELETE", MANAGERS, mina)) == ["dex~maud"]

    left = _send(catalog, "root", "DELETE", "/management/v1/access/principals/dex~maud")
    assert (left.status_code, left.json()["projects_without_lock_manager"]) == (200, ["acme"])
    assert manages not in catalog.store.tuples()
    assert _managers(_send(catalog, "root", "GET", MANAGERS)) == []
    [recorded] = [r.__dict__ for r in caplog.records if r.__dict__.get("audit.action") == "principal_delete"]
    assert recorded["audit.projects_without_lock_manager"] == "acme"
    assert _refused(_send(catalog, "root", "PUT", MANAGERS, maud)) == (409, 14), "one who left is given nothing again"


def _define(catalog: GovernedCatalog, user: str, *, locked: bool = True, **body: Any) -> Any:  # noqa: ANN401 — an httpx Response
    asked = {"name": "pii", "scope": ["table", "namespace"], "kind": "marker", "locked": locked} | body
    return _send(catalog, user, "POST", f"{LOCKS}/labels/define", asked)


def _locked_by_maud(catalog: GovernedCatalog) -> str:
    """Appoint `maud` and define the lock `pii`, and answer it as OpenFGA names it."""
    assert _managers(_send(catalog, "root", "PUT", MANAGERS, {"principal": "dex~maud"})) == ["dex~maud"]
    defined = _define(catalog, "maud")
    assert (defined.status_code, defined.json().get("locked")) == (200, True), defined.text
    return f"lock:{defined.json()['uuid']}"


def test_a_tables_owner_cannot_take_a_lock_off(estate: Administered) -> None:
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
    relation = {"user": catalog.person("owen"), "relation": "cleared", "object": lock}
    assert _refused(_send(catalog, "root", "POST", "/management/v1/access/tuples", relation)) == (403, 15)

    renamed = _define(catalog, "maud", name="personal", renamed_from="pii")
    assert (renamed.status_code, f"lock:{renamed.json()['uuid']}") == (200, lock)
    assert [one["name"] for one in _send(catalog, "maud", "GET", f"{LOCKS}/labels").json()] == ["personal", "team"]
    assert _send(catalog, "maud", "POST", f"{LOCKS}/labels/personal/delete").status_code == 200
    assert not switched_on & catalog.store.tuples()


def _lies(catalog: GovernedCatalog) -> list[tuple[str, str, str]]:
    described = catalog.ok(f"/management/v1/table/{ORDERS}/labels/describe", "owen", json={})
    return [(lock["name"], lock["lies"], lock["state"]) for lock in described["locks"]]


def _reads(catalog: GovernedCatalog, user: str) -> bool:
    return _send(catalog, user, "POST", f"/v1/table/{ORDERS}/count_rows", {}).status_code == 200


def _tick(estate: Administered) -> owed_steps.OwedStepsTick:
    catalog, told = estate
    assert catalog.client.portal is not None
    return catalog.client.portal.call(owed_steps.tick, Tick(app_of(catalog.client), get_settings(), control=told))


def _a_minute_passes(database: PostgresDatabase) -> None:
    with psycopg.connect(database.url) as connection:
        for table in ("lock_places", "lock_holders"):
            connection.execute(f"UPDATE sjobod.{table} SET changed_at = changed_at - interval '1 minute'")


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

    async def _stops(*_: object, **__: object) -> None:
        raise ServiceUnavailableError("the request stopped here")

    assert _refused(_send(catalog, "ann", "PUT", places, place)) == (403, 15)
    assert _reads(catalog, "rita")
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
    catalog.ok("/v1/namespace/wh-acme$open/create", "root", json={})
    assert catalog.ok("/management/v1/namespace/wh-acme$open/labels/describe", "root", json={})["locks"] == []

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


def _locked(catalog: GovernedCatalog) -> str:
    """Let the lock `pii` lie on the namespace, and answer its door."""
    _locked_by_maud(catalog)
    door = f"{LOCKS}/locks/pii"
    placed = _send(catalog, "maud", "PUT", f"{door}/places", {"kind": "namespace", "id": SALES})
    assert [(p["kind"], p["id"], p["state"]) for p in placed.json()["places"]] == [("namespace", SALES, "locked")]
    return door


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


@pytest.mark.parametrize(
    ("user", "holder", "refused"),
    [
        pytest.param("maud", {"role": "cleared", "principal": "role:acme/readers#assignee"}, (400, 13), id="a-role"),
        pytest.param("maud", {"role": "cleared", "principal": "*"}, (400, 13), id="everybody"),
        pytest.param("maud", {"role": "cleared", "principal": "dex~rita", "ends_at": "2020-01-01T00:00:00Z"}, (400, 13), id="an-end-gone-by"),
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
    assert _refused(_send(catalog, "maud", "PUT", f"{door}/places", place)) == refused

"""A lock on a table holds for every shallow clone that reads its files, however many clones lie between them.

`root` administers the estate, `maud` manages the project's locks, and `rita` reads every table and is cleared for nothing.
"""

import asyncio
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock

import boto3
import lance
import psycopg
import pyarrow as pa
import pytest
from fastapi.concurrency import run_in_threadpool
from lance_namespace import ConcurrentModificationError, LanceNamespaceError
from sqlalchemy import text

from catalog.api import lock_repair, owed_steps
from catalog.api.authz import object_grants
from catalog.api.dependencies import app_wire
from catalog.api.ticks import Tick
from catalog.core.config import get_settings
from catalog.services import row_locks, source_edges
from catalog.services.request_lease import LEASE
from catalog.services.tables import registering, retirement
from lakehouse.database import Database
from lakehouse.records import base_registry
from lakehouse.records.warehouse_records import WarehouseRecord
from tests import seeding
from tests.app_state import app_of
from tests.catalog_sessions import end_open_transactions, until_waiting_on_a_lock
from tests.control_emitter_double import ControlEmitterDouble
from tests.exported_points import Exported
from tests.governed_catalog import GovernedCatalog
from tests.postgres_server import PostgresDatabase


PROJECT = "project:acme"
LOCKS = "/management/v1/projects/acme"
LAB = "wh-acme$lab"

type Changed = list[tuple[tuple[str, str], str]]


class _Lab:
    """A namespace of one project's warehouse, in which tables are cloned by pylance and registered at the catalog's door."""

    def __init__(
        self, administered: tuple[GovernedCatalog, ControlEmitterDouble], warehouse: WarehouseRecord, moto_url: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        self.catalog, self._told = administered
        self._warehouse, self._moto_url, self._caplog = warehouse, moto_url, caplog
        self._store = {"endpoint": moto_url, "allow_http": "true", "region": "us-east-1", "aws_access_key_id": "test", "aws_secret_access_key": "test"}
        #: Each table's name by its uuid, one that has ended included.
        self._names: dict[str, str] = {}

    def send(self, user: str, method: str, path: str, body: dict[str, Any]) -> Any:  # noqa: ANN401 — an httpx Response
        return self.catalog.client.request(method, path, json=body, headers=self.catalog.bearer(user))

    def create(self, name: str) -> None:
        self.catalog.create_table("root", f"{LAB}${name}")
        self._remember(name)

    def _remember(self, name: str) -> None:
        self._names[self.catalog.uuid("table", f"{LAB}${name}", "root")] = name

    def clone(self, source: str, name: str) -> None:
        """Clone `source` to the location `name` and register it there. What lay there before is deleted."""
        self.copy(source, name)
        self.register(name)

    def copy(self, source: str, name: str) -> None:
        """Write the files of a clone of `source` at the location `name`, and register nothing."""
        location = self.catalog.ok(f"/v1/table/{LAB}${source}/describe", "root", json={})["location"]
        self._clear(name)
        original = lance.dataset(location, storage_options=self._store)
        original.shallow_clone(f"{self._warehouse.root_uri}/{name}", original.version, storage_options=self._store)

    def write(self, name: str) -> None:
        """Write a table that reads no other at the location `name`, and register it there."""
        self._clear(name)
        rows = pa.table({"id": pa.array([7], pa.int64())})
        target = f"{self._warehouse.root_uri}/{name}"
        lance.write_dataset(rows, target, storage_options=self._store, data_storage_version="2.2", enable_stable_row_ids=True)
        self.register(name)

    def register(self, name: str) -> None:
        self.catalog.ok(f"/v1/table/{LAB}${name}/register", "root", json={"location": name})
        self._remember(name)

    def deregister(self, name: str) -> None:
        self.catalog.ok(f"/v1/table/{LAB}${name}/deregister", "root", json={})

    def _clear(self, name: str) -> None:
        s3 = boto3.resource("s3", endpoint_url=self._moto_url, region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test")
        s3.Bucket(self._warehouse.bucket).objects.filter(Prefix=f"{name}/").delete()

    def mend(self) -> Changed:
        """Run the repair of the locks, and answer what it told as changed past the doors."""
        self._caplog.clear()
        assert self.catalog.client.portal is not None
        self.catalog.client.portal.call(lock_repair.tick, Tick(app_of(self.catalog.client), get_settings(), control=self._told))
        return self.alarms()

    def chains_warned_of(self) -> list[str]:
        """The names in the warnings of the last repair about a chain that is too long."""
        told = [record for record in self._caplog.records if record.message == "clone_chain_too_long_for_locks" and record.levelno == logging.WARNING]
        return [record.__dict__["table"] for record in told]

    def finish_what_was_stopped(self, database: PostgresDatabase) -> None:
        """Let the lease of each stopped request pass, and run the timer that settles what it left."""
        for owed in seeding.owed_tables(database.url):
            seeding.age_table_step(database.url, owed, by=2 * LEASE)
        assert self.catalog.client.portal is not None
        self.catalog.client.portal.call(owed_steps.tick, Tick(app_of(self.catalog.client), get_settings(), control=self._told))
        assert seeding.owed_tables(database.url) == []

    def delete_edge(self, clone: str, source: str) -> tuple[int, Changed]:
        """Delete the edge at the tuple door, and answer its status and what it told as changed past the doors."""
        self._caplog.clear()
        body = dict(zip(("user", "relation", "object"), self.edge(clone, source), strict=True))
        return self.send("root", "DELETE", "/management/v1/access/tuples", body).status_code, self.alarms()

    def alarms(self) -> Changed:
        """What was told as changed past the doors since the last `mend` or `delete_edge` began."""
        told = [record.__dict__ for record in self._caplog.records if record.message == "lock_changed_outside_its_doors"]
        assert {one["cause"] for one in told} <= {"relation_changed"}
        return [(self._named(one["user"], one["object"]), one["done"]) for one in told]

    def out_of_reach(self, project: str) -> str | None:
        async def _asked() -> str | None:
            request = Tick(app_of(self.catalog.client), get_settings(), control=self._told).request
            async with app_wire(request, "database", Database).reading() as session:
                return (await source_edges.tables_out_of_reach(session, [project])).get(project)

        assert self.catalog.client.portal is not None
        return self.catalog.client.portal.call(_asked)

    def _named(self, source: str, clone: str) -> tuple[str, str]:
        """The clone and what it reads, each by its name, or by its id where no table ever had it."""
        ids = clone.removeprefix("table:"), source.removeprefix("table:")
        return self._names.get(ids[0], ids[0]), self._names.get(ids[1], ids[1])

    def edge(self, clone: str, source: str) -> tuple[str, str, str]:
        """The tuple between two tables given by name. What is no table's name is taken for an id."""
        ids = {name: uuid for uuid, name in self._names.items()}
        return f"table:{ids.get(source, source)}", "source", f"table:{ids.get(clone, clone)}"

    def edges(self) -> set[tuple[str, str]]:
        """Each stored edge, as the clone and what it reads."""
        return {self._named(user, obj) for user, relation, obj in self.catalog.store.tuples() if relation == "source"}

    def reads(self, name: str) -> bool:
        """Whether `rita` is let in to read the table. A table that is not admitted yet refuses whom it lets in with a 409."""
        answer = self.send("rita", "POST", f"/v1/table/{LAB}${name}/count_rows", {})
        assert answer.status_code in (200, 403, 404, 409), answer.text
        return answer.status_code in (200, 409)

    def place(self, name: str) -> Any:  # noqa: ANN401 — an httpx Response
        return self.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "table", "id": f"{LAB}${name}"})

    def lock(self, name: str) -> None:
        placed = self.place(name)
        assert placed.status_code == 200, placed.text


@pytest.fixture
def lab(administered: tuple[GovernedCatalog, ControlEmitterDouble], moto_url: str, caplog: pytest.LogCaptureFixture) -> _Lab:
    catalog, _ = administered
    catalog.ok("/management/v1/projects", "root", json={"id": "acme"})
    warehouse = catalog.serve_warehouse({"id": "wh-acme", "project": "acme", "delete_profile": {"mode": "soft", "grace_days": 7}})
    catalog.store.write((PROJECT, "project", "warehouse:wh-acme"))
    catalog.ok(f"/v1/namespace/{LAB}/create", "root", json={})
    catalog.ok(f"/management/v1/namespace/{LAB}/access/grant", "root", json={"user": "dex~rita", "relation": "reader"})
    lab = _Lab(administered, warehouse, moto_url, caplog)
    assert lab.send("root", "PUT", f"{LOCKS}/lock-managers", {"principal": "dex~maud"}).status_code == 200
    defined = lab.send("maud", "POST", f"{LOCKS}/labels/define", {"name": "pii", "scope": ["table", "namespace"], "kind": "marker", "locked": True})
    assert defined.status_code == 200, defined.text
    return lab


class _Killed(BaseException):
    """The process ended here. No `except Exception` of a door runs."""


def _killed_after(module: ModuleType, step: str, request: Callable[[], Any]) -> None:
    """Send a request whose process ends once `step` of `module` is done."""
    done = getattr(module, step)

    async def _dies(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — the step's own arguments
        await done(*args, **kwargs)
        raise _Killed

    with pytest.MonkeyPatch.context() as killing:
        killing.setattr(module, step, _dies)
        stopped = request()
    assert stopped.status_code == 500, stopped.text


async def _no_edges(*_args: object, **_kwargs: object) -> None:
    """Stands in for `source_edges.stand`, so that a clone gets no edges, as before any registration wrote them."""


def test_a_lock_on_the_original_refuses_the_uncleared_reader_of_a_clone_two_links_away(
    lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab.create("orders")
    with monkeypatch.context() as before:
        before.setattr(source_edges, "stand", _no_edges)
        lab.clone("orders", "one")
    assert lab.mend() == [], "the edges of a clone that stood before are written without an alarm"
    lab.clone("one", "two")
    lab.create("other")

    assert lab.edges() == {("one", "orders"), ("two", "one")}, "`two` reaches `orders` through `one`"
    lab.lock("orders")
    assert [lab.reads(name) for name in ("orders", "one", "two", "other")] == [False, False, False, True]
    assert lab.mend() == []

    lab.catalog.store.delete(lab.edge("one", "orders"))
    assert lab.reads("two"), "nothing else carries the lock"
    lab.catalog.store.write(lab.edge("one", "other"))
    assert sorted(lab.mend()) == [(("one", "orders"), "written"), (("one", "other"), "kept")]
    assert [lab.reads(name) for name in ("one", "two", "other")] == [False, False, True]
    assert lab.edges() == {("one", "orders"), ("one", "other"), ("two", "one")}

    lab.catalog.store.delete(lab.edge("one", "orders"))
    write_tuples = source_edges.fga_writes.write_tuples

    async def _and_the_database_goes(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — the real one's arguments
        await write_tuples(*args, **kwargs)
        assert await run_in_threadpool(end_open_transactions, catalog_database) >= 1

    with monkeypatch.context() as patched, pytest.raises(LanceNamespaceError):
        patched.setattr(source_edges.fga_writes, "write_tuples", _and_the_database_goes)
        lab.mend()
    assert lab.alarms() == [(("one", "orders"), "written")], "the next repair finds the edge there"

    lab.catalog.store.delete(lab.edge("one", "orders"), lab.edge("two", "one"))
    with psycopg.connect(catalog_database.url) as another, monkeypatch.context() as patched:
        patched.setattr(row_locks, "_LOCK_WAIT", text("SET LOCAL lock_timeout = '100ms'"))
        another.execute("SELECT FROM sjobod.governed_objects WHERE claimed_path LIKE '%/one' FOR UPDATE")
        with pytest.raises(ConcurrentModificationError):
            lab.mend()
    assert lab.edges() == {("one", "other"), ("two", "one")}, "a busy clone keeps no other one from its edges"
    assert (("one", "orders"), "written") in lab.mend()

    with psycopg.connect(catalog_database.url) as owner:
        owes = "UPDATE sjobod.governed_objects SET owed_step = %s, owed_by = %s, owed_since = %s WHERE claimed_path LIKE '%%/one'"
        owner.execute(owes, ("register", "a-registration", datetime.now(UTC)))
        owner.commit()
        assert lab.delete_edge("one", "other") == (409, []), "its record may not be complete yet"
        assert lab.mend() == [], "and its registration may have written the edge before the record"
        owner.execute(owes, ("deregister", "a-deregistration", datetime.now(UTC)))
        owner.commit()
        lab.catalog.store.delete(lab.edge("one", "orders"))
        assert lab.mend() == [(("one", "other"), "kept")], "its end took the edge"
        assert ("one", "orders") not in lab.edges()
        lab.catalog.store.write(lab.edge("one", "orders"))
        owner.execute(owes, (None, None, None))
    assert lab.delete_edge("one", "orders") == (403, []), "`one` reads `orders`, and a lock there would no longer hold for it"
    with monkeypatch.context() as meanwhile:
        meanwhile.setattr(source_edges, "has_to_stay", AsyncMock(return_value=False))
        assert lab.delete_edge("one", "orders") == (409, []), "the record came after the first look"
    assert lab.delete_edge("one", "other") == (200, [(("one", "other"), "deleted at the tuple door")])
    assert lab.delete_edge("one", "other") == (200, []), "nothing was left to delete"
    assert lab.edges() == {("one", "orders"), ("two", "one"), ("two", "orders")}, "`two` was led around `one` while that owed a step"
    assert lab.mend() == [], "nothing alarms any more"

    assert lab.send("root", "PUT", f"{LOCKS}/lock-managers", {"principal": "dex~root"}).status_code == 200, "who alone may deregister it"
    lab.deregister("one")
    assert not lab.reads("two")
    assert lab.edges() == {("two", "orders"), ("two", "one")}
    assert lab.mend() == []
    assert lab.delete_edge("two", "one") == (403, []), "no record can say any more whether `two` reads the files of `one`"


@pytest.mark.parametrize(
    ("module", "step"),
    [
        pytest.param(registering, "claim_the_location", id="its-row-is-written"),
        pytest.param(object_grants, "seed_before_write", id="its-grants-are-written"),
        pytest.param(registering, "require_registered_where_claimed", id="its-name-is-there"),
        pytest.param(registering, "admit_the_registration", id="its-record-is-written"),
        pytest.param(registering, "record_the_admission", id="it-is-admitted"),
    ],
)
def test_a_clone_is_never_open_while_it_is_registered(lab: _Lab, catalog_database: PostgresDatabase, module: ModuleType, step: str) -> None:
    """A clone of `one` was at the location before, and its record stays. So the data doors take the new one at once."""
    lab.create("orders")
    lab.clone("orders", "one")
    lab.clone("one", "two")
    lab.deregister("two")
    lab.lock("orders")
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200, "who may then clone it"

    _killed_after(module, step, lambda: lab.send("root", "POST", f"/v1/table/{LAB}$two/register", {"location": "two"}))
    assert not lab.reads("two")
    assert lab.mend() == []

    lab.finish_what_was_stopped(catalog_database)
    assert not lab.reads("two")
    assert lab.mend() == []


@pytest.mark.parametrize("step", [pytest.param("_deregister", id="its-name-is-gone"), pytest.param("detach", id="its-row-is-gone")])
def test_a_clone_is_never_open_while_the_one_it_was_made_from_ends(lab: _Lab, catalog_database: PostgresDatabase, step: str) -> None:
    lab.create("orders")
    lab.clone("orders", "one")
    lab.clone("one", "two")
    lab.lock("orders")
    assert lab.send("root", "PUT", f"{LOCKS}/lock-managers", {"principal": "dex~root"}).status_code == 200, "who alone may deregister it"

    _killed_after(retirement, step, lambda: lab.send("root", "POST", f"/v1/table/{LAB}$one/deregister", {}))
    assert not lab.reads("two")

    lab.finish_what_was_stopped(catalog_database)
    assert lab.mend() == []
    assert ("two", "orders") in lab.edges()
    assert not lab.reads("two")


def test_a_clone_goes_around_the_one_it_was_made_from_when_that_ends_before_its_record_is_written(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    lab.create("orders")
    lab.clone("orders", "one")
    lab.copy("one", "two")
    claim = base_registry.claim_bases

    def _after_the_end(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the claim's own arguments
        lab.deregister("one")
        return claim(*args, **kwargs)

    monkeypatch.setattr(base_registry, "claim_bases", _after_the_end)
    lab.register("two")
    lab.lock("orders")
    assert not lab.reads("two")
    assert lab.mend() == []


def test_a_lock_on_a_table_registered_where_a_clone_reads_holds_for_the_clone_while_both_are_registered(
    two_connections: PostgresDatabase, lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new table looks for records that name its place while the clone's is written and not yet committed."""
    lab.write("one")
    lab.copy("one", "two")
    claim, stand = base_registry.claim_bases, source_edges.stand
    looked, recorded = threading.Event(), threading.Event()

    async def _stays_open(*args: Any, reads: set[str], **kwargs: Any) -> None:  # noqa: ANN401 — the step's own arguments
        await stand(*args, reads=reads, **kwargs)
        if not reads and not looked.is_set():
            looked.set()
            await asyncio.to_thread(until_waiting_on_a_lock, two_connections, 1, unless=recorded.is_set)

    with ThreadPoolExecutor(1) as beside:

        def _once_the_source_was_replaced(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the claim's own arguments
            monkeypatch.setattr(base_registry, "claim_bases", claim)
            lab.deregister("one")
            replacing.append(beside.submit(lab.write, "one"))
            assert looked.wait(20)
            try:
                return claim(*args, **kwargs)
            finally:
                recorded.set()

        replacing: list[Future[None]] = []
        monkeypatch.setattr(source_edges, "stand", _stays_open)
        monkeypatch.setattr(base_registry, "claim_bases", _once_the_source_was_replaced)
        lab.register("two")
        replacing[0].result(20)

    lab.lock("one")
    assert not lab.reads("two")
    assert lab.mend() == []


@pytest.mark.parametrize("replaced", ["raw orders", "one"])
def test_a_table_registered_at_a_place_that_a_record_names_is_reached_by_the_locks_the_record_calls_for(lab: _Lab, replaced: str) -> None:
    lab.write("raw orders")
    lab.clone("raw orders", "one")
    lab.deregister(replaced)
    lab.write(replaced)

    lab.lock("raw orders")
    assert not lab.reads("one")


def test_a_plain_table_is_registered_and_another_ends_while_an_end_reads_the_edges(
    lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab.create("orders")
    monkeypatch.setattr(row_locks, "_LOCK_WAIT", text("SET LOCAL lock_timeout = '100ms'"))

    with psycopg.connect(catalog_database.url) as ending:
        ending.execute("SELECT pg_advisory_xact_lock_shared(hashtextextended('sjobod.source-edges', 0))")
        lab.write("invoices")
        lab.deregister("orders")


@pytest.mark.parametrize("spelled", [pytest.param(lambda _: "no-uuid", id="no-uuid"), pytest.param(lambda uuid: uuid.replace("-", ""), id="without-hyphens")])
def test_an_edge_to_an_id_no_table_can_have_hides_no_lost_edge_and_can_be_deleted(lab: _Lab, spelled: Callable[[str], str]) -> None:
    lab.create("orders")
    lab.clone("orders", "one")
    lab.mend()
    lab.lock("orders")
    stray = spelled(lab.edge("one", "orders")[0].removeprefix("table:"))

    lab.catalog.store.delete(lab.edge("one", "orders"))
    lab.catalog.store.write(lab.edge("one", stray), lab.edge(stray, "orders"))
    assert sorted(lab.mend()) == sorted([(("one", "orders"), "written"), (("one", stray), "kept")])
    assert not lab.reads("one")

    for clone, source in (("one", stray), (stray, "orders")):
        assert lab.delete_edge(clone, source) == (200, [((clone, source), "deleted at the tuple door")])
    assert lab.edges() == {("one", "orders")}


def test_a_clone_in_the_place_of_another_keeps_its_original_when_the_one_it_replaced_goes(lab: _Lab) -> None:
    """The record of the location `copy` keeps `one`, which the first clone there read, and `one` reads `orders` too. Nothing
    of the second clone lies in `one`, so that table may end while `copy` stands."""
    lab.create("orders")
    lab.clone("orders", "one")
    lab.clone("one", "copy")
    lab.deregister("copy")
    lab.clone("orders", "copy")
    lab.mend()
    assert lab.edges() == {("one", "orders"), ("copy", "one")}

    lab.catalog.ok(f"/v1/table/{LAB}$one/drop", "root", json={})
    lab.lock("orders")
    assert lab.mend() == [], "`copy` reached `orders` all along, so nobody took its edge"
    assert ("copy", "orders") in lab.edges(), "the end of a dropped table takes its edges, so nothing may lean on it"
    assert not lab.reads("copy")


def _nine_links(lab: _Lab) -> tuple[str, str]:
    """The clone that would make the chain too long, and the last one that a lock on `t1` reaches without it."""
    lab.create("t0")
    for link in range(1, 9):
        lab.clone(f"t{link - 1}", f"t{link}")
    lab.copy("t8", "t9")
    return "t9", "t8"


def _a_ring(lab: _Lab) -> tuple[str, str]:
    """`t1` was a clone of `t0`, and then each location was used again: `t0` now holds a clone of `t1`."""
    lab.write("t0")
    lab.clone("t0", "t1")
    for name in ("t1", "t0"):
        lab.deregister(name)
    lab.write("t1")
    lab.copy("t1", "t0")
    return "t0", "t1"


@pytest.mark.parametrize("chained", [pytest.param(_nine_links, id="nine-links"), pytest.param(_a_ring, id="a-ring")])
def test_a_chain_of_clones_that_a_lock_could_not_follow_is_neither_made_nor_locked(
    lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, chained: Callable[[_Lab], tuple[str, str]]
) -> None:
    exported = Exported()
    lock_repair._create_gauges(exported.meter)
    last, far = chained(lab)
    before = lab.catalog.store.tuples()
    refused = lab.send("root", "POST", f"/v1/table/{LAB}${last}/register", {"location": last})
    assert (refused.status_code, refused.json().get("code")) == (409, 14), refused.text
    assert (lab.catalog.store.tuples(), seeding.owed_tables(catalog_database.url)) == (before, [])

    # Such a chain can stand from before, when a registration did not look for one.
    monkeypatch.setattr(source_edges, "stand", _no_edges)
    lab.register(last)
    lab.create("other")
    lab.mend()
    assert last not in {clone for clone, _ in lab.edges()}
    assert lab.chains_warned_of() == []
    assert exported.points("catalog.locks.steps_owed") == [({}, 0)], "no lock lies there, so nobody passes one"

    refused = lab.place("other")
    assert (refused.status_code, refused.json().get("code")) == (409, 14), refused.text
    assert f"{LAB}${last}" in refused.json()["detail"]
    assert lab.out_of_reach("elsewhere") is None

    lab.deregister(last)
    lab.lock("other")
    lab.register(last)
    lab.mend()
    assert exported.points("catalog.locks.steps_owed") == [({}, 1)], "a clone stands beside a lock that could miss it"
    assert f"{LAB}${last}" in lab.chains_warned_of()

    lab.deregister(last)
    lab.lock("t1")
    assert not lab.reads(far)

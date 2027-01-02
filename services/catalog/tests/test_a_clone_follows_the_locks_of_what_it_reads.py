"""A lock on a table holds for every shallow clone that reads its files, however many clones lie between them.

`root` administers the estate, `maud` manages the project's locks, and `rita` reads every table and is cleared for nothing.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import boto3
import lance
import psycopg
import pyarrow as pa
import pytest
from fastapi.concurrency import run_in_threadpool
from lance_namespace import ConcurrentModificationError, LanceNamespaceError
from sqlalchemy import text

from catalog.api import lock_repair
from catalog.api.dependencies import app_wire
from catalog.api.ticks import Tick
from catalog.core.config import get_settings
from catalog.services import row_locks, source_edges
from lakehouse.database import Database
from lakehouse.records.warehouse_records import WarehouseRecord
from tests.app_state import app_of
from tests.catalog_sessions import end_open_transactions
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
        location = self.catalog.ok(f"/v1/table/{LAB}${source}/describe", "root", json={})["location"]
        self._clear(name)
        original = lance.dataset(location, storage_options=self._store)
        original.shallow_clone(f"{self._warehouse.root_uri}/{name}", original.version, storage_options=self._store)
        self.register(name)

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
        answer = self.send("rita", "POST", f"/v1/table/{LAB}${name}/count_rows", {})
        assert answer.status_code in (200, 403), answer.text
        return answer.status_code == 200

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


def test_a_lock_on_the_original_refuses_the_uncleared_reader_of_a_clone_two_links_away(
    lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab.create("orders")
    lab.clone("orders", "one")
    lab.clone("one", "two")
    lab.create("other")

    assert lab.mend() == [], "the edges of clones that stood before are written without an alarm"
    assert lab.edges() == {("one", "orders"), ("two", "one")}, "`two` reaches `orders` through `one`"
    lab.lock("orders")
    assert [lab.reads(name) for name in ("orders", "one", "two", "other")] == [False, False, False, True]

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
        owner.execute(owes, (None, None, None))
    assert lab.delete_edge("one", "orders") == (403, []), "`one` reads `orders`, and a lock there would no longer hold for it"
    assert lab.delete_edge("one", "other") == (200, [(("one", "other"), "deleted at the tuple door")])
    assert lab.delete_edge("one", "other") == (200, []), "nothing was left to delete"
    assert lab.edges() == {("one", "orders"), ("two", "one")}
    assert lab.mend() == [], "nothing alarms any more"

    assert lab.send("root", "PUT", f"{LOCKS}/lock-managers", {"principal": "dex~root"}).status_code == 200, "who alone may deregister it"
    lab.deregister("one")
    assert lab.mend() == [(("two", "orders"), "written")], "nobody is told of the edge that leads to the ended `one`"
    assert lab.delete_edge("two", "one") == (403, []), "no record can say any more whether `two` reads the files of `one`"
    assert not lab.reads("two")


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
    """The clone that makes the chain too long, and the last one that a lock on `t1` reaches without it."""
    lab.create("t0")
    for link in range(1, 10):
        lab.clone(f"t{link - 1}", f"t{link}")
    return "t9", "t8"


def _a_ring(lab: _Lab) -> tuple[str, str]:
    """`t1` was a clone of `t0`, and then each location was used again: `t0` now holds a clone of `t1`."""
    lab.write("t0")
    lab.clone("t0", "t1")
    for name in ("t1", "t0"):
        lab.deregister(name)
    lab.write("t1")
    lab.clone("t1", "t0")
    return "t0", "t1"


@pytest.mark.parametrize("chained", [pytest.param(_nine_links, id="nine-links"), pytest.param(_a_ring, id="a-ring")])
def test_no_lock_is_placed_in_a_project_whose_chain_of_clones_it_could_not_follow(lab: _Lab, chained: Callable[[_Lab], tuple[str, str]]) -> None:
    exported = Exported()
    lock_repair._create_gauges(exported.meter)
    last, far = chained(lab)
    lab.create("other")
    lab.mend()
    assert last not in {clone for clone, _ in lab.edges()}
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

    lab.deregister(last)
    lab.lock("t1")
    assert not lab.reads(far)

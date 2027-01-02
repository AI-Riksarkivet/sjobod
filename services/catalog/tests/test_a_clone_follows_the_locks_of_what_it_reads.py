"""A lock on a table holds for every shallow clone that reads its files, however many clones lie between them.

`root` administers the estate, `maud` manages the project's locks, and `rita` reads every table and is cleared for nothing.
"""

import asyncio
import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import Context
from datetime import UTC, datetime, timedelta
from functools import partial
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import boto3
import lance
import psycopg
import pyarrow as pa
import pytest
from announcement_filings import age_filings
from fastapi.concurrency import run_in_threadpool
from lance.blob import Blob, blob_array
from lance_namespace import ConcurrentModificationError, InternalError, LanceNamespace, LanceNamespaceError, ServiceUnavailableError
from openfga_sdk import OpenFgaClient
from sqlalchemy import text

from catalog.api import events_relay, idempotency, lock_repair, lock_steps, name_steps, owed_steps, warehouse_delete
from catalog.api.authz import object_grants, write_doors
from catalog.api.dependencies import app_wire, get_vendor
from catalog.api.ticks import Tick
from catalog.api.v1.endpoints import projects, tables, trash_reclaim
from catalog.core import manifest_bytes
from catalog.core.config import get_settings
from catalog.services import clone_endings, ended_sources, locks, object_endings, row_locks, source_edges, table_claims, table_rows, trashing, warehouses
from catalog.services.request_lease import LEASE
from catalog.services.tables import registering, rename, retirement
from lakehouse.arrow_ipc import encode_arrow_stream
from lakehouse.database import Database
from lakehouse.governed import fga_reads
from lakehouse.governed.audit import AUDIT_LOGGER
from lakehouse.records import base_registry
from lakehouse.records.warehouse_records import WarehouseRecord
from tests import seeding
from tests.app_state import app_of
from tests.catalog_sessions import end_open_transactions, until_waiting_on_a_lock
from tests.control_emitter_double import ControlEmitterDouble
from tests.database_statements import statements_naming
from tests.exported_points import Exported
from tests.governed_catalog import GovernedCatalog
from tests.postgres_server import PostgresDatabase
from tests.vendor_double import RecordingVendor


PROJECT = "project:acme"
LOCKS = "/management/v1/projects/acme"
LAB = "wh-acme$lab"
RAW = "wh-acme$raw"
OTHER = "wh-other$lab"

type Changed = list[tuple[tuple[str, str], str]]


class _Lab:
    """A namespace of one project's warehouse, in which tables are cloned by pylance and registered at the catalog's door."""

    def __init__(
        self, administered: tuple[GovernedCatalog, ControlEmitterDouble], warehouse: WarehouseRecord, moto_url: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        self.catalog, self._told = administered
        #: The warehouse that files are written in from now on.
        self.home = warehouse
        self._moto_url, self._caplog = moto_url, caplog
        #: The namespace of each table that is not in `LAB`.
        self._at: dict[str, str] = {}
        self._store = {"endpoint": moto_url, "allow_http": "true", "region": "us-east-1", "aws_access_key_id": "test", "aws_secret_access_key": "test"}
        #: Each table's name by its uuid, one that has ended included.
        self._names: dict[str, str] = {}

    def send(self, user: str, method: str, path: str, body: dict[str, Any]) -> Any:  # noqa: ANN401 — an httpx Response
        return self.catalog.client.request(method, path, json=body, headers=self.catalog.bearer(user))

    def path(self, name: str) -> str:
        return f"{self._at.get(name, LAB)}${name}"

    def create(self, name: str, *, at: str = LAB) -> None:
        self._at[name] = at
        self.catalog.create_table("root", self.path(name))
        self._remember(name)

    def _remember(self, name: str) -> None:
        self._names[self.catalog.uuid("table", self.path(name), "root")] = name

    def clone(self, source: str, name: str, *, at: str = LAB) -> None:
        """Clone `source` to the location `name` and register it there. What lay there before is deleted."""
        self.copy(source, name, at=at)
        self.register(name)

    def copy(self, source: str, name: str, *, at: str = LAB, base: lance.DatasetBasePath | None = None) -> None:
        """Write the files of a clone of `source` at the location `name`, and register nothing. It may write to `base` too."""
        self._at[name] = at
        location = self.catalog.ok(f"/v1/table/{self.path(source)}/describe", "root", json={})["location"]
        self._clear(name)
        original = lance.dataset(location, storage_options=self._store)
        copied = original.shallow_clone(f"{self.home.root_uri}/{name}", original.version, storage_options=self._store)
        if base is not None:
            copied.add_bases([base])

    def write(self, name: str, *, at: str = LAB) -> None:
        """Write a table that reads no other at the location `name`, and register it there."""
        self._at[name] = at
        self.files(name)
        self.register(name)

    def insert(self, table: str, value: int, *, mode: str = "append") -> Any:  # noqa: ANN401 — an httpx Response
        """Let `root` write one row."""
        row = encode_arrow_stream(pa.table({"id": pa.array([value], pa.int64())}))
        arrow = self.catalog.bearer("root") | {"Content-Type": "application/vnd.apache.arrow.stream"}
        return self.catalog.client.post(f"/v1/table/{table}/insert?mode={mode}", content=row, headers=arrow)

    def staged_append(self, name: str, value: int, *, properties: dict[str, str] | None = None) -> dict[str, Any]:
        """Stage a commit of one row at the location `name` as a stock client does, and answer what it then sends to have it made."""
        target = f"{self.home.root_uri}/{name}"
        stands = lance.dataset(target, storage_options=self._store)
        rows = pa.table({"id": pa.array([value], pa.int64())})
        append = lance.LanceOperation.Append(lance.fragment.write_fragments(rows, stands, mode="append", storage_options=self._store))
        transaction = lance.Transaction(stands.version, append, transaction_properties=properties or {})
        detached = lance.LanceDataset.commit(target, transaction, detached=True, storage_options=self._store).version
        versions, following = f"{name}/_versions", stands.version + 1
        bucket = self._s3().Bucket(self.home.bucket)
        manifest = bucket.Object(f"{versions}/d{detached}.manifest").get()["Body"].read()
        staged = f"{versions}/{(1 << 64) - 1 - following}.manifest-{uuid4()}"
        bucket.put_object(Key=staged, Body=manifest_bytes.with_manifest_version(manifest, following))
        return {"version": following, "manifest_path": staged}

    def files(self, location: str, *, bases: list[lance.DatasetBasePath] | None = None) -> None:
        """Write a table's files at `location`, and register nothing."""
        self._clear(location)
        rows = pa.table({"id": pa.array([7], pa.int64())})
        target = f"{self.home.root_uri}/{location}"
        lance.write_dataset(rows, target, storage_options=self._store, data_storage_version="2.2", enable_stable_row_ids=True, initial_bases=bases)

    def register(self, name: str) -> None:
        self.catalog.ok(f"/v1/table/{self.path(name)}/register", "root", json={"location": name})
        self._remember(name)

    def deregister(self, name: str) -> None:
        self.catalog.ok(f"/v1/table/{self.path(name)}/deregister", "root", json={})

    def _s3(self) -> Any:  # noqa: ANN401 — boto3 types no resource
        return boto3.resource("s3", endpoint_url=self._moto_url, region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test")

    def make_bucket(self, bucket: str) -> None:
        self._s3().create_bucket(Bucket=bucket)

    def _clear(self, name: str) -> None:
        self._s3().Bucket(self.home.bucket).objects.filter(Prefix=f"{name}/").delete()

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
        assert self.left_owed(database) == []

    def left_owed(self, database: PostgresDatabase) -> list[str]:
        """Let the lease of each stopped request pass, run the timer, and answer the tables that still owe a step."""
        for owed in seeding.owed_tables(database.url):
            seeding.age_table_step(database.url, owed, by=2 * LEASE)
        assert self.catalog.client.portal is not None
        self.catalog.client.portal.call(owed_steps.tick, Tick(app_of(self.catalog.client), get_settings(), control=self._told))
        return seeding.owed_tables(database.url)

    def relay_what_was_filed(self, database: PostgresDatabase) -> None:
        """Let the lease of each stopped filing pass, and run the relay, for which a release of the table waits."""
        age_filings(database.url)
        assert self.catalog.client.portal is not None
        self.catalog.client.portal.call(events_relay.tick, Tick(app_of(self.catalog.client), get_settings(), control=self._told))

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

    def age_places(self, database: PostgresDatabase) -> None:
        """Let the time pass after which the timer settles a place that a request left."""
        with psycopg.connect(database.url) as owner:
            owner.execute("UPDATE sjobod.lock_places SET changed_at = changed_at - interval '1 minute'")

    def reads(self, name: str, who: str = "rita") -> bool:
        """Whether `who` is let in to read the table. A table that is not admitted yet refuses whom it lets in with a 409."""
        answer = self.send(who, "POST", f"/v1/table/{self.path(name)}/count_rows", {})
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


def test_a_clone_of_a_table_whose_registration_is_undone_keeps_the_locks_above_it(lab: _Lab, catalog_database: PostgresDatabase) -> None:
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.create("orders", at=RAW)
    lab.write("bills")
    lab.copy("bills", "one")
    lab.deregister("bills")
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": RAW}).status_code == 200
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200, "who may register there"

    registers = partial(lab.send, "root", "POST", f"/v1/table/{RAW}$bills/register", {"location": "bills"})
    _killed_after(registering, "require_registered_where_claimed", registers)
    lab.register("one")
    assert not lab.reads("one")

    lab.finish_what_was_stopped(catalog_database)
    assert lab.send("root", "POST", f"/v1/table/{RAW}$bills/describe", {}).status_code == 404, "its registration was undone"
    assert not lab.reads("one")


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


@pytest.mark.parametrize("ends", [pytest.param(True, id="the-one-it-was-made-from-ends"), pytest.param(False, id="what-it-reads-is-registered-again")])
def test_a_clone_whose_own_deregister_fails_has_the_edges_it_came_to_need_meanwhile(lab: _Lab, monkeypatch: pytest.MonkeyPatch, ends: bool) -> None:
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.write("orders", at=RAW)
    if ends:
        lab.clone("orders", "one")
        lab.clone("one", "two")
    else:
        lab.clone("orders", "two")
        lab.deregister("orders")
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": RAW}).status_code == 200
    assert lab.send("root", "PUT", f"{LOCKS}/lock-managers", {"principal": "dex~root"}).status_code == 200, "who alone may end them"
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200, "who may register there"
    leaves, seen = retirement._deregister, []

    async def _fails_late(ns: LanceNamespace, segments: list[str]) -> Any:  # noqa: ANN401 — the step's own answer
        if segments[-1] == "one":
            return await leaves(ns, segments)
        await run_in_threadpool(Context().run, *((lab.deregister, "one") if ends else (lab.register, "orders")))
        seen.append(await run_in_threadpool(Context().run, lab.reads, "two"))
        raise ServiceUnavailableError("the store did not answer")

    monkeypatch.setattr(retirement, "_deregister", _fails_late)
    assert _deregisters(f"{LAB}$two")(lab).status_code == 503
    assert (seen, lab.reads("two")) == ([False], False)
    assert lab.mend() == []


def _dropped_and_released(lab: _Lab, database: PostgresDatabase, cascade: bool) -> Callable[[], Any]:
    """Drop `orders`, or the namespace it is in, and answer what releases it from the trash."""
    uuid = lab.edge("one", "orders")[0].removeprefix("table:")
    if cascade:
        lab.catalog.ok(f"/v1/namespace/{RAW}/drop", "root", json={"behavior": "Cascade"})
    else:
        lab.catalog.ok(f"/v1/table/{RAW}$orders/drop", "root", json={})
    seeding.age_trash(database.url, uuid, by=timedelta(days=9))
    lab.catalog.store.write((lab.catalog.person("root"), "reclaimer", "estate:sjobod"))
    return lambda: lab.send("root", "POST", f"/management/v1/trash/table/{uuid}/release", {})


#: How `orders` ends, by what makes the request ready that deletes its relations.
_ENDS: dict[str, Callable[[_Lab, PostgresDatabase], Callable[[], Any]]] = {
    "deregistered": lambda lab, _: lambda: lab.send("root", "POST", f"/v1/table/{RAW}$orders/deregister", {}),
    "dropped": lambda lab, database: _dropped_and_released(lab, database, cascade=False),
    "dropped-with-its-namespace": lambda lab, database: _dropped_and_released(lab, database, cascade=True),
}


def _open_the_other_project(lab: _Lab, namespace: str) -> None:
    """Create the project `other` with `namespace` in its warehouse, where files are written from now on."""
    lab.catalog.ok("/management/v1/projects", "root", json={"id": "other"})
    lab.home = lab.catalog.serve_warehouse({"id": "wh-other", "project": "other", "delete_profile": {"mode": "soft", "grace_days": 7}})
    lab.catalog.store.write(("project:other", "project", "warehouse:wh-other"))
    lab.catalog.ok(f"/v1/namespace/{namespace}/create", "root", json={})


def _raw_orders_cloned(lab: _Lab, clone_in: str, place: dict[str, str]) -> None:
    """`one` in the namespace `clone_in` reads `orders` of another namespace, and `two` reads `one`. The lock lies at `place`."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    if clone_in != LAB:
        _open_the_other_project(lab, clone_in)
    for person in ("rita", "carl"):
        lab.catalog.ok(f"/management/v1/namespace/{clone_in}/access/grant", "root", json={"user": f"dex~{person}", "relation": "reader"})
    lab.create("orders", at=RAW)
    lab.clone("orders", "one", at=clone_in)
    lab.clone("one", "two", at=clone_in)
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~carl"}).status_code == 200
    assert lab.send("root", "PUT", f"{LOCKS}/lock-managers", {"principal": "dex~root"}).status_code == 200, "who alone may end it"
    placed = lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", place)
    assert placed.status_code == 200, placed.text


@pytest.mark.parametrize("end", _ENDS)
@pytest.mark.parametrize(
    ("clone_in", "place"),
    [
        pytest.param(LAB, {"kind": "table", "id": f"{RAW}$orders"}, id="a-lock-of-its-own"),
        pytest.param(OTHER, {"kind": "namespace", "id": RAW}, id="a-lock-above-it-and-a-clone-in-another-project"),
    ],
)
def test_the_locks_of_a_table_that_ended_hold_for_its_clones_until_they_are_lifted_there(
    lab: _Lab, catalog_database: PostgresDatabase, end: str, clone_in: str, place: dict[str, str]
) -> None:
    _raw_orders_cloned(lab, clone_in, place)
    ending = _ENDS[end](lab, catalog_database)
    assert ending().status_code == 200
    assert [lab.reads(name) for name in ("one", "two")] == [False, False]
    assert [lab.reads(name, "carl") for name in ("one", "two")] == [True, True]

    ending()
    lab.age_places(catalog_database)
    lab.finish_what_was_stopped(catalog_database)
    at_the_clone = {"kind": "table", "id": f"{clone_in}$one"}
    places = lab.send("maud", "GET", f"{LOCKS}/locks/pii", {}).json()["places"]
    # A released table keeps its row, and its own place with it, until its bytes are purged. A deregistered one leaves its files.
    at_the_source = {RAW, f"{RAW}$orders"}
    beyond = [one for one in places if one["id"] not in at_the_source and one["kind"] != "location"]
    assert [(one["kind"], one["id"], one["state"]) for one in beyond] == [("table", at_the_clone["id"], "locked")]
    [shown] = lab.send("root", "POST", f"/management/v1/table/{clone_in}$one/labels/describe", {}).json()["locks"]
    assert (shown["name"], shown["project"], shown["lies"]) == ("pii", "acme", "own")
    assert lab.mend() == []

    lifted = lab.send("maud", "DELETE", f"{LOCKS}/locks/pii/places", at_the_clone)
    assert lifted.status_code == 200, lifted.text
    assert [lab.reads(name) for name in ("one", "two")] == [True, True]
    assert lab.mend() == []


@pytest.mark.parametrize(
    ("end", "module", "step"),
    [
        pytest.param("deregistered", retirement, "_deregister", id="deregistered-its-name-is-gone"),
        pytest.param("deregistered", retirement, "detach", id="deregistered-its-row-is-gone"),
        pytest.param("deregistered", source_edges, "go_around", id="deregistered-its-clones-are-led-around-it"),
        pytest.param("deregistered", ended_sources, "lay", id="deregistered-the-edges-are-written"),
        pytest.param("deregistered", ended_sources, "revoke_relations", id="deregistered-its-relations-are-gone"),
        pytest.param("dropped", ended_sources, "hand_on", id="released-in-the-transaction-that-writes-the-places"),
        pytest.param("dropped", ended_sources, "lay", id="released-the-edges-are-written"),
        pytest.param("dropped", ended_sources, "revoke_relations", id="released-its-relations-are-gone"),
    ],
)
def test_a_clone_is_never_open_while_the_locked_table_it_reads_ends(
    lab: _Lab, catalog_database: PostgresDatabase, end: str, module: ModuleType, step: str
) -> None:
    _raw_orders_cloned(lab, LAB, {"kind": "table", "id": f"{RAW}$orders"})
    orders = lab.edge("one", "orders")[0].removeprefix("table:")
    ending = _ENDS[end](lab, catalog_database)

    _killed_after(module, step, ending)
    assert not lab.reads("one")
    assert lab.mend() == []

    seeding.age_trash(catalog_database.url, orders, by=2 * LEASE)
    lab.age_places(catalog_database)
    lab.finish_what_was_stopped(catalog_database)
    if end == "dropped":
        lab.relay_what_was_filed(catalog_database)
        again = ending()
        assert again.status_code == 200, again.text
    assert [lab.reads(name) for name in ("one", "two")] == [False, False]
    places = lab.send("maud", "GET", f"{LOCKS}/locks/pii", {}).json()["places"]
    assert f"{LAB}$one" in [one["id"] for one in places]
    assert lab.mend() == []


def _expects(lab: _Lab, *names: str) -> None:
    answer = lab.send("maud", "PUT", f"{LOCKS}/expected-locks", {"names": list(names)})
    assert answer.json() == {"names": list(names), "missing": list(names), "waits": bool(names)}


@pytest.mark.parametrize(
    ("ends", "status"),
    [
        # The gate takes the right to deregister itself. The others are refused for what they would end.
        *(pytest.param(ready, (403, 15) if end == "deregistered" else (409, 14), id=end) for end, ready in _ENDS.items()),
        pytest.param(
            lambda lab, _: lambda: lab.send("root", "DELETE", "/management/v1/warehouses/wh-acme?cascade=true", {}),
            (409, 14),
            id="its-warehouse-is-deleted",
        ),
    ],
)
def test_a_clone_in_another_project_stays_shut_since_what_it_reads_does_not_end_while_its_project_waits(
    lab: _Lab, catalog_database: PostgresDatabase, ends: Callable[[_Lab, PostgresDatabase], Callable[[], Any]], status: tuple[int, int]
) -> None:
    _raw_orders_cloned(lab, OTHER, {"kind": "table", "id": f"{RAW}$orders"})
    ending = ends(lab, catalog_database)
    assert lab.reads("one", "carl"), "cleared for the lock that lies there"

    _expects(lab, "secret")
    refused = ending()
    assert (refused.status_code, refused.json()["code"], lab.reads("one", "carl")) == (*status, False), refused.text

    _expects(lab)
    assert ending().status_code == 200
    assert (lab.reads("one", "carl"), lab.reads("one")) == (True, False)


def test_an_end_that_stopped_waits_for_the_timer_while_its_project_waits(lab: _Lab, catalog_database: PostgresDatabase) -> None:
    _raw_orders_cloned(lab, OTHER, {"kind": "table", "id": f"{RAW}$orders"})
    orders = lab.edge("one", "orders")[0].removeprefix("table:")
    _killed_after(retirement, "_deregister", _ENDS["deregistered"](lab, catalog_database))

    _expects(lab, "secret")
    assert (lab.left_owed(catalog_database), lab.reads("one", "carl")) == ([orders], False)

    _expects(lab)
    begins = name_steps.project_gates.begin_an_end

    async def _begins_late(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — the real one's arguments
        with psycopg.connect(catalog_database.url) as another:
            another.execute("UPDATE sjobod.governed_objects SET owed_by = 'another-request' WHERE object_uuid = %s", [orders])
        await begins(*args, **kwargs)

    def _relations() -> set[tuple[str, str, str]]:
        return {tup for tup in lab.catalog.store.tuples() if tup[2] == f"table:{orders}"}

    stood = _relations()
    with pytest.MonkeyPatch.context() as taking_over:
        taking_over.setattr(name_steps.project_gates, "begin_an_end", _begins_late)
        assert lab.left_owed(catalog_database) == [orders]
    assert _relations() == stood != set(), "the step is another request's now"

    lab.finish_what_was_stopped(catalog_database)
    assert lab.reads("one", "carl")


@pytest.mark.parametrize(
    ("path", "body"),
    [
        pytest.param("expected-locks", {"names": ["secret"]}, id="a-lock-is-expected"),
        pytest.param("locks/pii/places", {"kind": "namespace", "id": RAW}, id="a-lock-is-placed-above-it"),
    ],
)
def test_nothing_shuts_over_a_table_whose_end_stopped_after_its_relations_went(
    lab: _Lab, catalog_database: PostgresDatabase, path: str, body: dict[str, Any]
) -> None:
    """Its clone no longer reaches a gate or a lock through it, so a request that answered 200 would leave the clone open."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.create("orders", at=RAW)
    lab.clone("orders", "one")
    table = lab.edge("one", "orders")[0]
    _killed_after(retirement, "_deregister", partial(_deregisters(f"{RAW}$orders"), lab))
    with pytest.MonkeyPatch.context() as failing:
        failing.setattr(name_steps.table_claims, "end", Mock(side_effect=ServiceUnavailableError("the database did not answer")))
        assert lab.left_owed(catalog_database) == [table.removeprefix("table:")]
    assert not [tup for tup in lab.catalog.store.tuples() if tup[2] == table], "its relations are gone"

    refused = lab.send("maud", "PUT", f"{LOCKS}/{path}", body)
    assert (refused.status_code, refused.json().get("code")) == (409, 14), refused.text

    lab.finish_what_was_stopped(catalog_database)
    assert lab.send("maud", "PUT", f"{LOCKS}/{path}", body).status_code == 200


def _release_that_failed(lab: _Lab, database: PostgresDatabase) -> Callable[[], Any]:
    release = _dropped_and_released(lab, database, cascade=False)
    with pytest.MonkeyPatch.context() as failing:
        failing.setattr(trashing, "confirm_release", AsyncMock(side_effect=ServiceUnavailableError("the database did not answer")))
        assert release().status_code == 503
    return release


def _release_that_was_killed(lab: _Lab, database: PostgresDatabase) -> Callable[[], Any]:
    """The catalog's timer has given up its step too."""
    uuid = lab.edge("one", "orders")[0].removeprefix("table:")
    release = _dropped_and_released(lab, database, cascade=False)
    _killed_after(trash_reclaim, "_revoke_and_tell", release)
    seeding.age_trash(database.url, uuid, by=2 * LEASE)
    lab.finish_what_was_stopped(database)
    return release


def _warehouse_delete_that_was_killed(lab: _Lab, database: PostgresDatabase) -> Callable[[], Any]:
    _dropped_and_released(lab, database, cascade=False)
    delete = partial(lab.send, "root", "DELETE", "/management/v1/warehouses/wh-acme?cascade=true", {})
    _killed_after(object_grants, "revoke_removed_object", delete)
    return delete


_EXPECTS: tuple[str, dict[str, Any]] = ("expected-locks", {"names": ["secret"]})


@pytest.mark.parametrize(
    ("stops", "change"),
    [
        pytest.param(_release_that_failed, _EXPECTS, id="a-failed-release-and-an-expected-lock"),
        pytest.param(_release_that_failed, ("locks/pii/places", {"kind": "namespace", "id": RAW}), id="a-failed-release-and-a-place"),
        pytest.param(_release_that_was_killed, _EXPECTS, id="a-killed-release"),
        pytest.param(_warehouse_delete_that_was_killed, _EXPECTS, id="a-killed-warehouse-delete"),
    ],
)
def test_nothing_shuts_over_a_trashed_table_until_what_deleted_its_relations_is_finished(
    lab: _Lab, catalog_database: PostgresDatabase, stops: Callable[[_Lab, PostgresDatabase], Callable[[], Any]], change: tuple[str, dict[str, Any]]
) -> None:
    """Its clone in another project would stay open to `rita` under a lock that the door had answered 200 for."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.create("orders", at=RAW)
    _open_the_other_project(lab, OTHER)
    lab.clone("orders", "one", at=OTHER)
    table = lab.edge("one", "orders")[0]
    finishes = stops(lab, catalog_database)
    assert not [tup for tup in lab.catalog.store.tuples() if tup[2] == table], "its relations are gone"

    path, body = change
    refused = lab.send("maud", "PUT", f"{LOCKS}/{path}", body)
    assert (refused.status_code, refused.json().get("code")) == (409, 14), refused.text

    finished = finishes()
    assert finished.status_code == 200, finished.text
    assert lab.send("maud", "PUT", f"{LOCKS}/{path}", body).status_code == 200


@pytest.mark.parametrize("meanwhile", [pytest.param(False, id="before-the-undrop"), pytest.param(True, id="after-the-undrop-read-it")])
def test_a_dropped_table_whose_end_began_is_not_brought_back(lab: _Lab, monkeypatch: pytest.MonkeyPatch, meanwhile: bool) -> None:
    """Some of its relations may be gone. `root` still holds all of them here, and its recovery has days left."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.create("orders", at=RAW)
    lab.catalog.ok(f"/v1/table/{RAW}$orders/drop", "root", json={})
    stopped: list[Any] = []

    def _stops_the_delete() -> None:
        with pytest.MonkeyPatch.context() as refusing:
            refusing.setattr(object_grants, "revoke_removed_object", AsyncMock(side_effect=ConcurrentModificationError("another request holds the edges")))
            stopped.append(lab.send("root", "DELETE", "/management/v1/warehouses/wh-acme?cascade=true", {}))

    intends = idempotency.Converge.intend

    async def _claims_late(*args: Any) -> None:  # noqa: ANN401 — the real one's arguments
        """The last step before the undrop claims the table."""
        if not stopped:
            await run_in_threadpool(Context().run, _stops_the_delete)
        await intends(*args)

    if meanwhile:
        monkeypatch.setattr(idempotency.Converge, "intend", _claims_late)
    else:
        _stops_the_delete()

    undrop = lab.send("root", "POST", f"/management/v1/table/{RAW}$orders/undrop", {})

    assert (undrop.status_code, undrop.json().get("code")) == (409, 19), undrop.text
    assert lab.send("root", "POST", f"/v1/table/{RAW}$orders/describe", {}).status_code == 404
    assert [answer.status_code for answer in stopped] == [503], "a refusal would say that the delete changed nothing"
    finished = lab.send("root", "DELETE", "/management/v1/warehouses/wh-acme?cascade=true", {})
    assert finished.status_code == 200, finished.text


def test_an_admitted_registration_is_not_undone_while_its_project_waits(lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.write("orders", at=RAW)
    lab.deregister("orders")
    registers = partial(lab.send, "root", "POST", f"/v1/table/{RAW}$orders/register", {"location": "orders"})
    _killed_after(registering, "record_the_admission", registers)
    _open_the_other_project(lab, OTHER)
    lab.catalog.ok(f"/management/v1/namespace/{OTHER}/access/grant", "root", json={"user": "dex~rita", "relation": "reader"})
    lab.clone("orders", "one", at=OTHER)
    assert lab.reads("one"), "an admitted table can be cloned before its registration is settled"

    _expects(lab, "secret")
    monkeypatch.setattr(name_steps, "_namespace_admits", AsyncMock(return_value=False))
    assert (len(lab.left_owed(catalog_database)), lab.reads("one")) == (1, False)
    assert lab.send("root", "POST", f"/v1/table/{RAW}$orders/describe", {}).status_code == 200, "nothing of it is undone"

    _expects(lab)
    lab.finish_what_was_stopped(catalog_database)
    assert lab.send("root", "POST", f"/v1/table/{RAW}$orders/describe", {}).status_code == 404
    assert lab.reads("one")


@pytest.mark.parametrize(
    ("place", "stops"),
    [
        pytest.param({"kind": "table", "id": f"{RAW}$orders"}, True, id="its-request-stopped"),
        pytest.param({"kind": "namespace", "id": RAW}, False, id="its-request-goes-on"),
    ],
)
def test_a_namespace_dropped_while_a_table_in_it_is_deregistered_opens_no_clone(
    lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, place: dict[str, str], stops: bool
) -> None:
    """`olle` owns the namespace, which the table has left by name, so he may drop it. He manages no lock."""
    _raw_orders_cloned(lab, LAB, place)
    lab.catalog.ok(f"/management/v1/namespace/{RAW}/access/grant", "root", json={"user": "dex~olle", "relation": "owner"})
    deregisters = _ENDS["deregistered"](lab, catalog_database)
    leaves, seen = retirement._deregister, []

    def _drops() -> None:
        dropped = lab.send("olle", "POST", f"/v1/namespace/{RAW}/drop", {})
        seen.append((dropped.status_code, lab.reads("one"), lab.reads("two")))

    async def _and_the_namespace_is_dropped(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the step's own arguments and answer
        left = await leaves(*args, **kwargs)
        await run_in_threadpool(Context().run, _drops)
        return left

    if stops:
        _killed_after(retirement, "_deregister", deregisters)
        _drops()
    else:
        monkeypatch.setattr(retirement, "_deregister", _and_the_namespace_is_dropped)
        deregisters()
    assert seen == [(200, False, False)]

    lab.age_places(catalog_database)
    lab.finish_what_was_stopped(catalog_database)
    assert [lab.reads(name) for name in ("one", "two")] == [False, False]
    assert lab.mend() == []


@pytest.mark.parametrize(
    ("cascade", "path", "body"),
    [
        pytest.param(False, f"/v1/namespace/{RAW}/drop", {}, id="dropped"),
        pytest.param(False, f"/v1/namespace/{RAW}/drop?purge=true", {"behavior": "Cascade"}, id="purged"),
        pytest.param(False, f"/v1/namespace/{RAW}/create", {"mode": "Overwrite"}, id="overwritten"),
        pytest.param(True, "/management/v1/trash/namespace/{uuid}/release", {}, id="released"),
    ],
)
def test_a_locked_namespace_ends_only_after_the_tables_dropped_from_it(
    lab: _Lab, catalog_database: PostgresDatabase, cascade: bool, path: str, body: dict[str, Any]
) -> None:
    """`root` may skip the recovery window, and the deadlines of both have passed."""
    _raw_orders_cloned(lab, OTHER, {"kind": "namespace", "id": RAW})
    uuid = lab.catalog.uuid("namespace", RAW, "root")
    releases = _dropped_and_released(lab, catalog_database, cascade)
    if cascade:
        seeding.age_trash(catalog_database.url, uuid, by=timedelta(days=9))

    def _ends() -> Any:  # noqa: ANN401 — an httpx Response
        return lab.send("root", "POST", path.format(uuid=uuid), body)

    refused = _ends()
    assert (refused.status_code, refused.json().get("holds"), lab.reads("one")) == (409, [f"{RAW}$orders"], False), refused.text

    assert releases().status_code == 200
    assert (_ends().status_code, lab.reads("one"), lab.reads("one", "carl")) == (200, False, True)


def _marks_released(database_url: str, uuid: str) -> None:
    with psycopg.connect(database_url) as owner:
        owner.execute("UPDATE sjobod.governed_objects SET deadline = dropped_at, released_at = now() WHERE object_uuid = %s", (uuid,))


def _ends_its_namespaces_first(lab: _Lab, database: PostgresDatabase, ends: Callable[[str, str], None]) -> Callable[[], Any]:
    """Drop `orders` with its namespaces and end those before it, as no door does. Answers what releases `orders`."""
    releases = _dropped_and_released(lab, database, cascade=True)
    for row in seeding.trashed(database.url):
        if row["kind"] == "namespace":
            ended = f"namespace:{row['object_uuid']}"
            lab.catalog.store.delete(*(held for held in lab.catalog.store.tuples() if held[2] == ended or held[:2] == (ended, "child")))
            ends(database.url, str(row["object_uuid"]))
    assert lab.reads("one"), "nothing leads from the table to what lies above it"
    return releases


def _makes_raw_again_and_locks_it(lab: _Lab) -> None:
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    placed = lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": RAW})
    assert placed.status_code == 200, placed.text


@pytest.mark.parametrize(
    ("dropped_from", "locked", "shuts", "ends"),
    [
        pytest.param(RAW, RAW, lambda _: None, seeding.end_trash, id="under-a-lock"),
        pytest.param(RAW, RAW, lambda _: None, _marks_released, id="released-under-a-lock"),
        pytest.param(f"{RAW}$deep", RAW, lambda _: None, seeding.end_trash, id="under-a-lock-on-one-above-that-ended-too"),
        pytest.param(RAW, LAB, _makes_raw_again_and_locks_it, seeding.end_trash, id="before-a-lock-on-one-of-its-name"),
        pytest.param(RAW, LAB, lambda lab: _expects(lab, "secret"), seeding.end_trash, id="before-its-project-waits"),
    ],
)
def test_a_namespace_that_ended_before_a_table_dropped_from_it_is_put_back_for_the_locks(
    lab: _Lab,
    catalog_database: PostgresDatabase,
    dropped_from: str,
    locked: str,
    shuts: Callable[[_Lab], None],
    ends: Callable[[str, str], None],
) -> None:
    """No door ends one in that order, so its relations are deleted and its row is changed past them."""
    _raw_orders_cloned(lab, OTHER, {"kind": "namespace", "id": locked})
    if dropped_from != RAW:
        _clears(lab, "dex~root")
        lab.catalog.ok(f"/v1/namespace/{dropped_from}/create", "root", json={})
        lab.catalog.ok(f"/v1/table/{RAW}$orders/rename", "root", json={"new_table_name": "orders", "new_namespace_id": dropped_from.split("$")})
    releases = _ends_its_namespaces_first(lab, catalog_database, ends)

    lab.mend()
    shuts(lab)
    assert not lab.reads("one")

    _expects(lab)
    put_back = [row for row in seeding.trashed(catalog_database.url) if row["kind"] == "namespace"]
    assert {row["dropped_as"] for row in put_back} == {RAW, dropped_from}
    assert releases().status_code == 200
    released = [lab.send("root", "POST", f"/management/v1/trash/namespace/{row['object_uuid']}/release", {}) for row in reversed(put_back)]
    assert {answer.status_code for answer in released} == {200}, "it ends once what was dropped from it has"


def test_a_namespace_that_cannot_be_put_back_keeps_nothing_else_from_the_repair(
    lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _raw_orders_cloned(lab, OTHER, {"kind": "namespace", "id": RAW})
    _ends_its_namespaces_first(lab, catalog_database, seeding.end_trash)
    by_hand = (lab.catalog.person("rita"), "maintenance", "warehouse:wh-acme")
    lab.catalog.store.write(by_hand)

    with monkeypatch.context() as patched:
        patched.setattr(trashing, "put_back", AsyncMock(side_effect=InternalError("the row is refused")))
        with pytest.raises(InternalError, match="the row is refused"):
            lab.mend()
    assert by_hand not in lab.catalog.store.tuples()

    lab.mend()
    assert not lab.reads("one")


def test_the_lock_of_a_released_table_reaches_a_clone_whose_edge_was_deleted_past_the_doors(lab: _Lab, catalog_database: PostgresDatabase) -> None:
    _raw_orders_cloned(lab, LAB, {"kind": "table", "id": f"{RAW}$orders"})
    releasing = _ENDS["dropped"](lab, catalog_database)
    lab.catalog.store.delete(lab.edge("one", "orders"))
    assert releasing().status_code == 200

    lab.age_places(catalog_database)
    lab.finish_what_was_stopped(catalog_database)
    assert [lab.reads(name) for name in ("one", "two")] == [False, False]


def test_an_end_that_lost_its_mark_places_no_lock_on_the_clones(lab: _Lab) -> None:
    _raw_orders_cloned(lab, LAB, {"kind": "table", "id": f"{RAW}$orders"})
    orders = lab.edge("one", "orders")[0].removeprefix("table:")

    async def _ends() -> bool:
        async with app_wire(Tick(app_of(lab.catalog.client), get_settings()).request, "database", Database).writing() as session:
            return await table_rows.end(session, table_uuid=orders, step="deregister", by="another-request")

    assert lab.catalog.client.portal is not None
    assert lab.catalog.client.portal.call(_ends) is False
    places = lab.send("maud", "GET", f"{LOCKS}/locks/pii", {}).json()["places"]
    assert [one["id"] for one in places] == [f"{RAW}$orders"]


def _deregisters(table: str) -> Callable[[_Lab], Any]:
    return lambda lab: lab.send("root", "POST", f"/v1/table/{table}/deregister", {})


def _places(table: str) -> Callable[[_Lab], Any]:
    return lambda lab: lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "table", "id": table})


def _lifts(table: str) -> Callable[[_Lab], Any]:
    return lambda lab: lab.send("maud", "DELETE", f"{LOCKS}/locks/pii/places", {"kind": "table", "id": table})


_ORDERS, _BILLS, _ONE = f"{RAW}$orders", f"{RAW}$bills", f"{LAB}$one"
_HANDS_ON, _LIFTS, _PLACES = (ended_sources, "hand_on"), (locks, "lift"), (locks, "place")


@pytest.mark.parametrize(
    ("lies", "first", "held_after", "second", "answers", "closed"),
    [
        # The end may take the place before the request that wrote it has settled it, which then says so.
        pytest.param([], _places(_ORDERS), _PLACES, _deregisters(_ORDERS), ({200, 409}, {200}), {"one", "two", "both"}, id="placed-on-the-source-then-it-ends"),
        pytest.param([], _places(_ORDERS), (locks, "hold_project"), _deregisters(_ORDERS), ({404}, {200}), set(), id="it-ends-before-it-is-placed-on-it"),
        pytest.param([_ORDERS], _lifts(_ORDERS), _LIFTS, _deregisters(_ORDERS), ({200}, {200}), set(), id="lifted-from-the-source-then-it-ends"),
        pytest.param(
            [_ORDERS], _deregisters(_ORDERS), _HANDS_ON, _lifts(_ORDERS), ({200}, {200}), {"one", "two", "both"}, id="the-source-ends-then-lifted-from-it"
        ),
        pytest.param([_ORDERS, _ONE], _lifts(_ONE), _LIFTS, _deregisters(_ORDERS), ({200}, {200}), {"one", "two", "both"}, id="lifted-from-the-clone"),
        pytest.param([_ORDERS], _deregisters(_ORDERS), _HANDS_ON, _places(_ONE), ({200}, {200}), {"one", "two", "both"}, id="placed-on-the-clone"),
        pytest.param(
            [_ORDERS, _BILLS], _deregisters(_ORDERS), _HANDS_ON, _deregisters(_BILLS), ({200}, {200}), {"one", "two", "both"}, id="two-sources-of-one"
        ),
        pytest.param([_ORDERS], _deregisters(_ORDERS), _HANDS_ON, _deregisters(_ONE), ({200}, {200}), {"two", "both"}, id="the-source-then-its-clone"),
        pytest.param([_ORDERS], _deregisters(_ONE), _HANDS_ON, _deregisters(_ORDERS), ({200}, {200}), {"two", "both"}, id="the-clone-then-its-source"),
    ],
)
def test_a_change_beside_the_end_of_a_source_leaves_no_clone_open(  # noqa: PLR0913 — the case's own columns and its fixtures
    two_connections: PostgresDatabase,
    lab: _Lab,
    monkeypatch: pytest.MonkeyPatch,
    lies: list[str],
    first: Callable[[_Lab], Any],
    held_after: tuple[ModuleType, str],
    second: Callable[[_Lab], Any],
    answers: tuple[set[int], set[int]],
    closed: set[str],
) -> None:
    """`both` has an edge to `orders` and one to `bills`. `second` is sent once `first` has changed rows and not yet committed."""
    _raw_orders_cloned(lab, LAB, {"kind": "namespace", "id": RAW})
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200, "who may then clone it"
    lab.create("bills", at=RAW)
    lab.clone("bills", "both")
    lab.deregister("both")
    lab.clone("orders", "both")
    assert {("both", "orders"), ("both", "bills")} <= lab.edges()
    assert _lifts(f"{LAB}$both")(lab).status_code == 200, "its files kept the lock above `bills` when it ended"
    for table in lies:
        assert _places(table)(lab).status_code == 200
    assert lab.send("maud", "DELETE", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": RAW}).status_code == 200

    module, step = held_after
    done, changed, answered = getattr(module, step), threading.Event(), threading.Event()

    async def _stays_open(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the step's own arguments and answer
        result = await done(*args, **kwargs)
        if not changed.is_set():
            changed.set()
            await asyncio.to_thread(until_waiting_on_a_lock, two_connections, 1, unless=answered.is_set)
        return result

    monkeypatch.setattr(module, step, _stays_open)
    with ThreadPoolExecutor(1) as beside:
        going = beside.submit(first, lab)
        assert changed.wait(20)
        other = second(lab)
        answered.set()
        sent = going.result(20), other
    assert all(each.status_code in allowed for each, allowed in zip(sent, answers, strict=True)), [each.text for each in sent]

    lab.age_places(two_connections)
    lab.finish_what_was_stopped(two_connections)
    gone = {"one"} if {"two", "both"} == closed else set()
    assert {name for name in {"one", "two", "both"} - gone if not lab.reads(name)} == closed


def test_the_repair_of_the_locks_and_the_ends_of_a_source_and_its_clone_do_not_wait_for_each_other(
    two_connections: PostgresDatabase, lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    _raw_orders_cloned(lab, LAB, {"kind": "table", "id": _ORDERS})
    assert _places(_ONE)(lab).status_code == 200
    with psycopg.connect(two_connections.url) as owner:
        # The repair comes to the place on the clone first, by its id and by where the row lies.
        for first, name in enumerate(("one", "orders")):
            uuid = lab.edge(name, name)[0].removeprefix("table:")
            owner.execute("UPDATE sjobod.lock_places SET id = %s WHERE table_uuid = %s", (UUID(int=first + 1), uuid))

    def _meanwhile[T](table: str, module: ModuleType, step: str, other: Callable[[], T]) -> T:
        """Run `other` while the end of `table` stays at `step`. Postgres rolls one of two back where each waits for the other."""
        done, reached, answered = getattr(module, step), threading.Event(), threading.Event()

        async def _stays_open(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the step's own arguments and answer
            result = await done(*args, **kwargs)
            reached.set()
            await asyncio.to_thread(until_waiting_on_a_lock, two_connections, 1, unless=answered.is_set)
            return result

        with monkeypatch.context() as patched, ThreadPoolExecutor(1) as beside:
            patched.setattr(module, step, _stays_open)
            ending = beside.submit(_deregisters(table), lab)
            assert reached.wait(20)
            result = other()
            answered.set()
            assert ending.result(20).status_code == 200
        return result

    assert _meanwhile(_ORDERS, source_edges, "hold_direct_readers", lab.mend) == []
    assert [lab.reads(name) for name in ("one", "two")] == [False, False]
    clone_ends = partial(_deregisters(f"{LAB}$two"), lab)
    assert _meanwhile(_ONE, ended_sources, "hold_standing", clone_ends).status_code == 200


def test_a_clone_keeps_the_lock_of_a_table_that_ends_before_its_record_is_written(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    lab.create("orders")
    lab.lock("orders")
    lab.copy("orders", "one")
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200
    assert lab.send("root", "PUT", f"{LOCKS}/lock-managers", {"principal": "dex~root"}).status_code == 200
    claim = base_registry.claim_bases

    def _after_the_end(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the claim's own arguments
        lab.deregister("orders")
        return claim(*args, **kwargs)

    monkeypatch.setattr(base_registry, "claim_bases", _after_the_end)
    lab.register("one")
    assert not lab.reads("one")


@pytest.mark.parametrize(
    "stopped_after",
    [
        pytest.param(None, id="in-one-request"),
        pytest.param((lock_steps, "settle_place"), id="stopped-while-it-lifts"),
        pytest.param((projects, "_revoke_its_tuples"), id="stopped-once-it-revoked"),
    ],
)
def test_a_project_whose_lock_lies_in_another_one_is_deleted_by_its_lock_manager_alone_and_opens_no_files(
    lab: _Lab, catalog_database: PostgresDatabase, stopped_after: tuple[ModuleType, str] | None
) -> None:
    _raw_orders_cloned(lab, OTHER, {"kind": "table", "id": f"{RAW}$orders"})
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200
    lab.clone("orders", "left", at=OTHER)
    assert _ENDS["deregistered"](lab, catalog_database)().status_code == 200
    lab.deregister("left")
    gone = lab.send("root", "DELETE", "/management/v1/warehouses/wh-acme?cascade=true&purge_bucket=true", {})
    assert gone.status_code == 200, gone.text
    bucket = lab.home.bucket
    assert _lying(lab) == [("table", f"{OTHER}$one"), ("location", f"{bucket}/left")], "the files in the purged bucket are gone"

    lab.catalog.store.write(("user:dex~olle", "admin", "project:other"))
    unnamed = lab.send("olle", "DELETE", "/management/v1/warehouses/wh-other?cascade=true", {})
    assert (unnamed.status_code, unnamed.json().get("holds"), "pii" in unnamed.text) == (409, ["a lock of another project"], False), unnamed.text

    _manages(lab, "root", let=False)
    refused = lab.send("root", "DELETE", LOCKS, {})
    assert (refused.status_code, refused.json().get("code"), refused.json().get("holds")) == (409, 3, ["pii"]), refused.text
    assert not lab.reads("one")

    _manages(lab, "root", let=True)
    if stopped_after is not None:
        _killed_after(*stopped_after, lambda: lab.send("root", "DELETE", LOCKS, {}))
        with psycopg.connect(catalog_database.url) as owner:
            owner.execute("UPDATE sjobod.projects SET deleting_since = deleting_since - %s", (2 * LEASE,))
    deleted = lab.send("root", "DELETE", LOCKS, {})
    assert deleted.status_code == 200, deleted.text
    assert lab.reads("one"), "who deleted the project held the right to lift its locks"
    assert [tup for tup in lab.catalog.store.tuples() if "lock:" in tup[0] + tup[2]] == []
    assert lab.mend() == []

    lab.files("left")
    again = partial(_registered, lab, "left", table=f"{OTHER}$left")
    _manages_other(lab, let=True)
    assert _registered(lab, "left", table=f"{OTHER}$one").status_code == 409, "the name is taken"
    _killed_after(registering, "claim_the_location", again)
    lab.finish_what_was_stopped(catalog_database)
    _manages_other(lab, let=False)
    assert (again().status_code, again().json()["detail"]) == (
        403,
        "a lock covers the files at register location 'left'; a lock manager lifts the lock first",
    )
    _manages_other(lab, let=True)
    assert again().status_code == 200
    assert lab.reads("left"), "the project it was registered in chose so, and has no lock there"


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


def test_a_clone_comes_under_the_locks_its_original_is_moved_to_and_leaves_those_it_is_moved_from(lab: _Lab) -> None:
    staff = "wh-acme$staff"
    lab.catalog.ok(f"/v1/namespace/{staff}/create", "root", json={})
    lab.create("orders")
    lab.clone("orders", "one")
    lab.mend()
    for where, rung in ((f"table/{LAB}$orders", "owner"), (f"namespace/{LAB}", "writer"), (f"namespace/{staff}", "writer")):
        lab.catalog.ok(f"/management/v1/{where}/access/grant", "root", json={"user": "dex~maud", "relation": rung})
    for path, body in (("places", {"kind": "namespace", "id": staff}), ("holders", {"role": "cleared", "principal": "dex~maud"})):
        assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/{path}", body).status_code == 200

    def reads_once_moved(source: str, destination: str) -> bool:
        moved = lab.send("maud", "POST", f"/v1/table/{source}$orders/rename", {"new_table_name": "orders", "new_namespace_id": destination.split("$")})
        assert moved.status_code == 200, moved.text
        return lab.reads("one")

    assert lab.reads("one")
    assert (reads_once_moved(LAB, staff), reads_once_moved(staff, LAB)) == (False, True)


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


def _nine_links(lab: _Lab, *, rest: str = LAB) -> tuple[str, str, str]:
    """A chain from `t0` with `t2` and what follows in the namespace `rest`.

    Answers the clone that would make it too long, the last one that a lock on `t1` reaches without that, and the table of it
    that the project `acme` is told of.
    """
    lab.create("t0")
    lab.clone("t0", "t1")
    if rest != LAB:
        _open_the_other_project(lab, rest)
        lab.catalog.ok(f"/management/v1/namespace/{rest}/access/grant", "root", json={"user": "dex~rita", "relation": "reader"})
    for link in range(2, 9):
        lab.clone(f"t{link - 1}", f"t{link}", at=rest)
    lab.copy("t8", "t9", at=rest)
    return "t9", "t8", "t9" if rest == LAB else "t0"


def _a_ring(lab: _Lab) -> tuple[str, str, str]:
    """`t1` was a clone of `t0`, and then each location was used again: `t0` now holds a clone of `t1`."""
    lab.write("t0")
    lab.clone("t0", "t1")
    for name in ("t1", "t0"):
        lab.deregister(name)
    lab.write("t1")
    lab.copy("t1", "t0")
    return "t0", "t1", "t0"


@pytest.mark.parametrize(
    "chained",
    [
        pytest.param(_nine_links, id="nine-links"),
        pytest.param(partial(_nine_links, rest=OTHER), id="nine-links-over-two-projects"),
        pytest.param(_a_ring, id="a-ring"),
    ],
)
def test_a_chain_of_clones_that_a_lock_could_not_follow_is_neither_made_nor_locked(
    lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, chained: Callable[[_Lab], tuple[str, str, str]]
) -> None:
    exported = Exported()
    lock_repair._create_gauges(exported.meter)
    last, far, named = chained(lab)
    before = lab.catalog.store.tuples()
    refused = lab.send("root", "POST", f"/v1/table/{lab.path(last)}/register", {"location": last})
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

    for refused in (lab.place("other"), lab.send("maud", "PUT", f"{LOCKS}/expected-locks", {"names": ["pii"]})):
        assert (refused.status_code, refused.json().get("code")) == (409, 14), refused.text
        assert f"{LAB}${named}" in refused.json()["detail"]
        assert "wh-other" not in refused.text
    assert lab.out_of_reach("elsewhere") is None

    lab.deregister(last)
    lab.lock("other")
    lab.register(last)
    lab.mend()
    assert exported.points("catalog.locks.steps_owed") == [({}, 1)], "a clone stands beside a lock that could miss it"
    assert lab.path(last) in lab.chains_warned_of()

    lab.deregister(last)
    lab.lock("t1")
    assert not lab.reads(far)


_SHELVED, _AGAIN = f"{RAW}$orders", f"{LAB}$again"


def _manages(lab: _Lab, who: str, *, let: bool) -> None:
    answer = lab.send("root", "PUT" if let else "DELETE", f"{LOCKS}/lock-managers", {"principal": f"dex~{who}"})
    assert answer.status_code == 200, answer.text


def _manages_other(lab: _Lab, *, let: bool) -> None:
    """`root` manages the locks of the project `other`, or no longer."""
    answer = lab.send("root", "PUT" if let else "DELETE", "/management/v1/projects/other/lock-managers", {"principal": "dex~root"})
    assert answer.status_code == 200, answer.text


def _directory_elsewhere(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> lance.DatasetBasePath:
    """A data directory in a bucket of no warehouse, where the catalog lets tables keep their data."""
    bulk = f"bulk-{lab.home.bucket}"
    lab.make_bucket(bulk)
    monkeypatch.setenv("LANCE_MULTIBASE_DATA_BASES", f"s3://{bulk}")
    get_settings.cache_clear()
    return lance.DatasetBasePath(f"s3://{bulk}/wide", is_dataset_root=False, name="data")


def _registered(lab: _Lab, location: str, *, table: str = _AGAIN) -> Any:  # noqa: ANN401 — an httpx Response
    return lab.send("root", "POST", f"/v1/table/{table}/register", {"location": location})


def _lying(lab: _Lab) -> list[tuple[str, str]]:
    return [(one["kind"], one["id"]) for one in lab.send("maud", "GET", f"{LOCKS}/locks/pii", {}).json()["places"]]


def _shelved(lab: _Lab, place: dict[str, str]) -> None:
    """The files of `orders` at `shelf/orders`, registered in `RAW` with the lock at `place`. `root` may end the table."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.files("shelf/orders")
    assert _registered(lab, "shelf/orders", table=_SHELVED).status_code == 200
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", place).status_code == 200
    _manages(lab, "root", let=True)


def _taken_off(lab: _Lab) -> None:
    lab.catalog.ok(f"/v1/table/{_SHELVED}/deregister", "root", json={})


def _half_taken_off(lab: _Lab) -> None:
    _killed_after(retirement, "_deregister", lambda: lab.send("root", "POST", f"/v1/table/{_SHELVED}/deregister", {}))


def _stopped_while_taken_off(lab: _Lab, database: PostgresDatabase) -> None:
    _half_taken_off(lab)
    lab.finish_what_was_stopped(database)


def _dropped_with_its_namespace(lab: _Lab, _: PostgresDatabase) -> None:
    """The deregister that took its name away stopped, and a drop of the namespace ends what is left of it."""
    _half_taken_off(lab)
    lab.catalog.ok(f"/v1/namespace/{RAW}/drop", "root", json={})


def _found_gone(lab: _Lab, _: PostgresDatabase) -> None:
    """End the table as the grant census does, its rows first and its relations after them."""
    uuid = lab.catalog.uuid("table", _SHELVED, "root")

    async def _ends() -> None:
        request = Tick(app_of(lab.catalog.client), get_settings()).request
        database = app_wire(request, "database", Database)
        await object_endings.end_what_it_keeps(database, "table", uuid=uuid, files_stay=True)
        await ended_sources.revoke_relations(app_wire(request, "fga", OpenFgaClient), database, f"table:{uuid}", actor="census", origin="drift_repair")

    assert lab.catalog.client.portal is not None
    lab.catalog.client.portal.call(_ends)


_ITSELF, _ABOVE = {"kind": "table", "id": _SHELVED}, {"kind": "namespace", "id": RAW}


@pytest.mark.parametrize(
    ("place", "end", "location"),
    [
        pytest.param(_ITSELF, lambda lab, _: _taken_off(lab), "shelf/orders", id="a-lock-of-its-own"),
        pytest.param(_ABOVE, lambda lab, _: _taken_off(lab), "shelf/orders", id="a-lock-above-it"),
        pytest.param(_ITSELF, lambda lab, _: _taken_off(lab), "shelf", id="at-what-contains-it"),
        pytest.param(_ITSELF, lambda lab, _: _taken_off(lab), "shelf/orders/data", id="inside-it"),
        pytest.param(_ITSELF, _stopped_while_taken_off, "shelf/orders", id="the-timer-ended-it"),
        pytest.param(_ITSELF, _dropped_with_its_namespace, "shelf/orders", id="its-namespace-was-dropped"),
        pytest.param(_ITSELF, _found_gone, "shelf/orders", id="the-census-ended-it"),
    ],
)
def test_the_files_of_a_locked_table_that_ended_are_registered_by_its_lock_manager_alone_and_stay_locked(
    lab: _Lab, catalog_database: PostgresDatabase, place: dict[str, str], end: Callable[[_Lab, PostgresDatabase], None], location: str
) -> None:
    _shelved(lab, place)
    end(lab, catalog_database)

    _manages(lab, "root", let=False)
    refused = _registered(lab, location)
    assert (refused.status_code, refused.json().get("code")) == (403, 15), refused.text
    assert refused.json()["detail"] == f"a lock covers the files at register location {location!r}; a lock manager lifts the lock first"
    [files] = [where for kind, where in _lying(lab) if kind == "location"]
    assert files.endswith("/shelf/orders")

    _manages(lab, "root", let=True)
    assert _registered(lab, location).status_code == 200
    assert lab.send("rita", "POST", f"/v1/table/{_AGAIN}/count_rows", {}).status_code == 403
    assert (("location", files) in _lying(lab)) == location.endswith("/data")
    assert ("table", _AGAIN) in _lying(lab)
    assert lab.mend() == []


@pytest.mark.parametrize(
    ("place", "before"),
    [
        pytest.param(_ITSELF, lambda _: None, id="a-lock-of-its-own"),
        pytest.param(_ABOVE, _half_taken_off, id="a-lock-above-it-and-the-timer-ends-the-table"),
        pytest.param(_ITSELF, _taken_off, id="only-its-files-are-left"),
        pytest.param(_ABOVE, lambda lab: lab.catalog.ok(f"/v1/table/{_SHELVED}/drop", "root"), id="it-is-in-the-trash"),
    ],
)
def test_a_warehouse_that_holds_a_lock_is_deleted_by_a_lock_manager_alone_and_what_its_bucket_keeps_stays_locked(
    lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, place: dict[str, str], before: Callable[[_Lab], None]
) -> None:
    _shelved(lab, place)
    before(lab)
    _manages(lab, "root", let=False)
    delete = partial(lab.send, "root", "DELETE")
    warehouse = "/management/v1/warehouses/wh-acme"
    refused = delete(f"{warehouse}?cascade=true", {})
    assert (refused.status_code, refused.json().get("code"), refused.json().get("holds")) == (409, 3, ["pii"]), refused.text

    _manages(lab, "root", let=True)
    deleted = delete(f"{warehouse}?cascade=true", {})
    assert deleted.status_code == 200, deleted.text
    lab.finish_what_was_stopped(catalog_database)
    files = ("location", f"{lab.home.bucket}/shelf/orders")
    assert _lying(lab) == [files]
    assert [tup for tup in lab.catalog.store.tuples() if tup[1] == "lock"] == []

    _manages(lab, "root", let=False)
    lab.catalog.ok("/management/v1/warehouses", "root", json={"id": "wh-acme", "project": "acme", "bucket": lab.home.bucket})
    lab.catalog.ok(f"/v1/namespace/{LAB}/create", "root", json={})
    lab.catalog.ok(f"/management/v1/namespace/{LAB}/access/grant", "root", json={"user": "dex~rita", "relation": "reader"})
    taken = _registered(lab, "shelf/orders")
    assert (taken.status_code, taken.json().get("code")) == (403, 15), taken.text
    _manages(lab, "root", let=True)
    assert _registered(lab, "shelf/orders").status_code == 200
    assert (_lying(lab), lab.reads("again")) == ([("table", _AGAIN)], False)

    lab.files("wide", bases=[_directory_elsewhere(lab, monkeypatch)])
    lab.register("wide")
    lab.lock("wide")
    lab.deregister("wide")
    assert ("location", f"bulk-{lab.home.bucket}/wide") in _lying(lab)
    purged = delete(f"{warehouse}?cascade=true&purge_bucket=true", {})
    assert purged.status_code == 200, purged.text
    assert _lying(lab) == []


def test_a_clone_of_a_locked_table_that_ended_is_registered_only_once_its_source_is_back_and_locked(lab: _Lab) -> None:
    lab.write("orders")
    lab.copy("orders", "one")
    lab.lock("orders")
    _manages(lab, "root", let=True)
    lab.deregister("orders")

    refused = lab.send("root", "POST", f"/v1/table/{LAB}$one/register", {"location": "one"})
    assert refused.status_code == 403, refused.text

    lab.register("orders")
    cleared = lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"})
    assert cleared.status_code == 200, "who may then clone it"
    lab.register("one")
    assert [lab.reads(name) for name in ("orders", "one")] == [False, False]


def test_a_data_directory_of_a_locked_table_that_ended_is_read_by_no_other_table(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANCE_MULTIBASE_DATA_BASES", f"{lab.home.root_uri}/bulk")
    get_settings.cache_clear()
    for name in ("orders", "second"):
        lab.files(name, bases=[lance.DatasetBasePath(f"{lab.home.root_uri}/bulk/orders", is_dataset_root=False, name="data")])
    lab.register("orders")
    lab.lock("orders")
    _manages(lab, "root", let=True)
    lab.deregister("orders")

    refused = lab.send("root", "POST", f"/v1/table/{LAB}$second/register", {"location": "second"})
    assert (refused.status_code, refused.json().get("code")) == (400, 13), refused.text
    assert "a lock covers the data directory" in refused.json()["detail"]

    lab.register("orders")
    assert not lab.reads("orders")


def test_a_data_directory_whose_lock_went_with_its_project_is_taken_by_a_lock_manager_alone(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    lab.create("orders")
    lab.lock("orders")
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200
    _manages(lab, "root", let=True)
    _open_the_other_project(lab, OTHER)
    directory = _directory_elsewhere(lab, monkeypatch)
    lab.copy("orders", "left", at=OTHER, base=directory)
    lab.register("left")
    lab.deregister("orders")
    lab.deregister("left")
    for gone in ("/management/v1/warehouses/wh-acme?cascade=true&purge_bucket=true", LOCKS):
        deleted = lab.send("root", "DELETE", gone, {})
        assert deleted.status_code == 200, deleted.text

    lab.files("second", bases=[directory])
    second = partial(_registered, lab, "second", table=f"{OTHER}$second")
    assert (second().status_code, second().json().get("code")) == (403, 15)
    _manages_other(lab, let=True)
    assert second().status_code == 200, second().text


def test_a_blob_base_recorded_while_a_warehouse_is_made_on_its_bucket_gives_out_nothing_that_lies_there(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    """`mallory` writes in `lab`, owns the namespace of the locked table, and is cleared for nothing."""
    bucket, mine = f"late-{lab.home.bucket}", f"{LAB}$mine"
    lab.catalog.ok(f"/management/v1/namespace/{LAB}/access/grant", "root", json={"user": "dex~mallory", "relation": "writer"})
    who = lab.catalog.bearer("mallory")
    arrow = who | {"Content-Type": "application/vnd.apache.arrow.stream"}
    provision, staged = warehouses.provision_bucket, []

    def _points_at(uri: str) -> Any:  # noqa: ANN401 — an httpx Response
        rows = encode_arrow_stream(pa.table({"id": pa.array([1], pa.int64()), "payload": blob_array([Blob.from_uri(uri)])}))
        return lab.catalog.client.post(f"/v1/table/{mine}/insert?mode=append", content=rows, headers=arrow)

    def _reads(row: int) -> Any:  # noqa: ANN401 — an httpx Response
        return lab.catalog.client.get(f"/management/v1/table/{mine}/blobs", params={"column": "payload", "row": row}, headers=who)

    def _and_the_table_is_made(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the step's own arguments and answer
        provisioned = provision(*args, **kwargs)
        # The create has judged the bucket by now, on a replica that does not know the approval yet.
        monkeypatch.setenv("LANCE_EXTERNAL_BLOB_BASES", json.dumps({f"s3://{bucket}/": ["wh-acme"]}))
        get_settings.cache_clear()
        lab._s3().Bucket(bucket).put_object(Key="photo", Body=b"a photo")
        rows = encode_arrow_stream(pa.table({"id": pa.array([0], pa.int64()), "payload": blob_array([b"x"])}))
        made = lab.catalog.client.post(f"/v1/table/{mine}/create", params={"external_blob_base": f"s3://{bucket}/"}, content=rows, headers=arrow)
        assert made.status_code == 200, made.text
        assert _points_at(f"s3://{bucket}/photo").status_code == 200
        assert _reads(1).content == b"a photo"
        for clone in ("before", "after"):
            lab.copy("mine", clone)
        lab.register("before")
        staged.append(lab.staged_append(made.json()["location"].removeprefix(f"{lab.home.root_uri}/"), 2))
        return provisioned

    monkeypatch.setattr(warehouses, "provision_bucket", _and_the_table_is_made)
    lab.catalog.ok("/management/v1/warehouses", "root", json={"id": "wh-late", "project": "acme", "bucket": bucket})
    lab.catalog.ok("/v1/namespace/wh-late$vault/create", "root", json={})
    lab.catalog.ok("/management/v1/namespace/wh-late$vault/access/grant", "root", json={"user": "dex~mallory", "relation": "owner"})
    lab.catalog.create_table("root", "wh-late$vault$orders")
    placed = lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "table", "id": "wh-late$vault$orders"})
    assert placed.status_code == 200, placed.text
    location = lab.send("mallory", "POST", "/v1/table/wh-late$vault$orders/describe", {}).json()["location"]

    doors = {
        # First, since a commit that lands after it was staged is refused too.
        "staged commit": lab.send("mallory", "POST", f"/v1/table/{mine}/version/create", staged[0]),
        "insert": _points_at(f"{location}/_versions/{(1 << 64) - 2}.manifest"),
        "blob": _reads(1),
        "blob of the locked table": _reads(3),
        "key": lab.send("mallory", "POST", f"/management/v1/table/{mine}/credentials?tier=read", {}),
        "rows of a clone": lab.send("root", "POST", f"/v1/table/{LAB}$before/count_rows", {}),
    }
    answered = {door: (answer.status_code, None if answer.is_success else answer.json().get("code")) for door, answer in doors.items()}
    assert answered == dict.fromkeys(doors, (409, 19))
    refused = _registered(lab, "after", table=f"{LAB}$after")
    assert (refused.status_code, refused.json().get("code")) == (400, 13), refused.text


def test_a_registration_refused_once_it_holds_the_files_leaves_no_lock_on_its_table(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    lab.write("orders")
    lab.clone("orders", "one")
    lab.lock("one")
    _manages(lab, "root", let=True)
    with monkeypatch.context() as stopping:
        stopping.setattr(clone_endings, "clear_ending", Mock(side_effect=_Killed))
        assert lab.send("root", "POST", f"/v1/table/{LAB}$one/deregister", {}).status_code == 500

    refused = _registered(lab, "one", table=f"{LAB}$one")
    assert (refused.status_code, refused.json().get("code")) == (409, 14), refused.text
    assert lab.mend() == []


def test_an_undone_registration_leaves_the_files_as_locked_as_they_were(lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    lab.create("taken")
    lab.files("open", bases=[_directory_elsewhere(lab, monkeypatch)])
    _shelved(lab, _ITSELF)
    _taken_off(lab)
    lab.files("shelf/other")
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": LAB}).status_code == 200
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200
    before = _lying(lab)
    assert before == [("namespace", LAB), ("location", f"{lab.home.bucket}/shelf/orders")]

    for files in ("open", "shelf/orders"):
        assert _registered(lab, files, table=f"{LAB}$taken").status_code == 409
        assert _lying(lab) == before, "its name was taken"
        with monkeypatch.context() as failing:
            failing.setattr(table_claims, "record", Mock(side_effect=ServiceUnavailableError("the database did not answer")))
            assert _registered(lab, files).status_code == 503
        assert _lying(lab) == before, "its admission was released"
        _killed_after(registering, "claim_the_location", partial(_registered, lab, files))
        lab.finish_what_was_stopped(catalog_database)
        assert _lying(lab) == before, "the timer undid it"
    _killed_after(registering, "claim_the_location", partial(_registered, lab, "shelf"))
    lab.finish_what_was_stopped(catalog_database)

    _manages(lab, "root", let=False)
    for files in ("open", "shelf/other"):
        opened = _registered(lab, files, table=f"{RAW}${files.replace('/', '_')}")
        assert opened.status_code == 200, opened.text
    assert _registered(lab, "shelf/orders", table=f"{RAW}$kept").status_code == 403
    assert _lying(lab) == before, "one that holds the locked files and others was undone"


def test_a_table_whose_registration_is_unfinished_takes_neither_rows_nor_a_lock(lab: _Lab, catalog_database: PostgresDatabase) -> None:
    """Its registration may be undone, and then no lock stays on the files, which another namespace may take."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.catalog.ok(f"/management/v1/namespace/{RAW}/access/grant", "root", json={"user": "dex~rita", "relation": "reader"})
    lab.files("open")
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": LAB}).status_code == 200
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200
    _killed_after(registering, "require_registered_where_claimed", partial(_registered, lab, "open", table=f"{LAB}$open"))

    written = lab.insert(f"{LAB}$open", 4711)
    placed = lab.place("open")
    figures = lab.catalog.ok("/management/v1/tables/figures", "root", json={"tables": [f"{LAB}$open"]})["tables"]

    lab.finish_what_was_stopped(catalog_database)
    assert _registered(lab, "open", table=f"{RAW}$open").status_code == 200
    assert lab.send("rita", "POST", f"/v1/table/{RAW}$open/count_rows", {}).json() == 1, "the row written under the lock is not shown"
    for refused in (written, placed):
        assert (refused.status_code, refused.json().get("code")) == (409, 14), refused.text
        assert refused.json()["detail"].startswith(f"the register of table {LAB}$open is unfinished")
    assert figures == [{"name": f"{LAB}$open", "state": "not_found"}]


@pytest.mark.parametrize("stops", ["refused", "as-it-is-undone", "before-its-name-moves"])
def test_a_table_takes_no_rows_while_it_moves_to_another_namespace(
    lab: _Lab,
    catalog_database: PostgresDatabase,
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    monkeypatch: pytest.MonkeyPatch,
    stops: str,
) -> None:
    """Undone, the move would leave them where no lock of the destination reaches, and `rita` reads."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.catalog.ok(f"/management/v1/namespace/{RAW}/access/grant", "root", json={"user": "dex~rita", "relation": "reader"})
    lab.write("orders", at=RAW)
    for rung in ("reader", "maintainer"):
        lab.catalog.ok(f"/management/v1/table/{RAW}$orders/access/grant", "root", json={"user": "dex-client~tidy", "relation": rung})
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": LAB}).status_code == 200
    for role, principal in (("cleared", "dex~root"), ("upkeep", "dex-client~tidy")):
        assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": role, "principal": principal}).status_code == 200
    app_of(lab.catalog.client).dependency_overrides[get_vendor] = RecordingVendor
    tidy = {"Authorization": f"Bearer {dex_issuer.mint_client('tidy', audience='lance-catalog')}"}
    staged = lab.staged_append("orders", 4711)
    answers: dict[str, Any] = {}

    def _meanwhile(table: str) -> None:
        answers["append"] = lab.insert(table, 4711)
        answers["overwrite"] = lab.insert(table, 4711, mode="overwrite")
        answers["staged"] = lab.send("root", "POST", f"/v1/table/{table}/version/create", staged)
        answers["branch"] = lab.send("root", "POST", f"/v1/table/{table}/branches/create", {"name": "aside"})
        answers["credential"] = lab.send("root", "POST", f"/management/v1/table/{table}/credentials?tier=write", {})
        answers["described"] = lab.catalog.client.post(f"/v1/table/{table}/describe", json={"vend_credentials": True}, headers=tidy)
        answers["read"] = lab.send("root", "POST", f"/v1/table/{table}/count_rows", {})

    async def _refused(*_: Any, **__: Any) -> None:  # noqa: ANN401 — the step's own arguments
        if stops == "refused":
            await run_in_threadpool(_meanwhile, f"{LAB}$orders")
        raise ServiceUnavailableError("the database did not answer")

    def _ends_after(done: Callable[..., Any]) -> Callable[..., None]:
        def _dies(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — the step's own arguments
            done(*args, **kwargs)
            raise _Killed

        return _dies

    def _renamed(name: str, *, into: str) -> Any:  # noqa: ANN401 — an httpx Response
        return lab.send("root", "POST", f"/v1/table/{RAW}$orders/rename", {"new_table_name": name, "new_namespace_id": into.split("$")})

    with monkeypatch.context() as stopping:
        stopping.setattr(tables, "_require_destination_admits", _refused)
        if stops == "as-it-is-undone":
            stopping.setattr(table_claims, "record", _ends_after(table_claims.record))
        if stops == "before-its-name-moves":
            stopping.setattr(rename, "_move_inheritance_to_the_destination", _ends_after(rename._move_inheritance_to_the_destination))
        assert _renamed("orders", into=LAB).status_code == (503 if stops == "refused" else 500)
    if stops != "refused":
        _meanwhile(f"{RAW if stops == 'before-its-name-moves' else LAB}$orders")
        lab.finish_what_was_stopped(catalog_database)

    shown = lab.send("rita", "POST", f"/v1/table/{RAW}$orders/count_rows", {"predicate": "id = 4711"})
    assert shown.json() == 0, "a row written under the lock is shown"
    assert answers.pop("read").json() == 1, "reading goes on"
    for refused in answers.values():
        assert (refused.status_code, refused.json().get("code")) == (409, 14), refused.text
        assert refused.json()["detail"].startswith("the rename of table ")

    with monkeypatch.context() as stopping:
        stopping.setattr(table_claims, "settle", Mock(side_effect=_Killed))
        assert _renamed("renamed", into=RAW).status_code == 500
    within = lab.insert(f"{RAW}$renamed", 8)
    assert within.status_code == 200, f"a rename that stays in its namespace changes no lock: {within.text}"


@pytest.mark.parametrize("ends", ["undone", "undone-while-a-write-is-served"])
def test_a_clone_takes_no_rows_while_a_table_it_reads_moves_to_another_namespace(lab: _Lab, monkeypatch: pytest.MonkeyPatch, ends: str) -> None:
    """The clone is under the destination's lock only until the move is undone, and then `rita` reads it."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.catalog.ok(f"/management/v1/namespace/{RAW}/access/grant", "root", json={"user": "dex~rita", "relation": "reader"})
    lab.write("orders", at=RAW)
    lab.write("plain", at=RAW)
    lab.clone("orders", "one", at=RAW)
    lab.clone("one", "two", at=RAW)
    lab.copy("one", "late", at=RAW)
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": LAB}).status_code == 200
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", {"role": "cleared", "principal": "dex~root"}).status_code == 200
    _manages(lab, "root", let=True)
    two, late = f"{RAW}$two", f"{RAW}$late"
    staged = lab.staged_append("two", 4711)
    answers: dict[str, Any] = {}
    authorized, moved_back = threading.Event(), threading.Event()
    files = table_claims.DoorTable.file_pending_commit

    def _files_once_it_is_undone(table: table_claims.DoorTable) -> None:
        authorized.set()
        assert moved_back.wait(30)
        files(table)

    def _meanwhile() -> None:
        assert not lab.reads("two"), "the clone is under the lock of the destination"
        answers["append"] = lab.insert(two, 4711)
        answers["overwrite"] = lab.insert(two, 4711, mode="overwrite")
        answers["staged"] = lab.send("root", "POST", f"/v1/table/{two}/version/create", staged)
        answers["branch"] = lab.send("root", "POST", f"/v1/table/{two}/branches/create", {"name": "aside"})
        answers["credential"] = lab.send("root", "POST", f"/management/v1/table/{two}/credentials?tier=write", {})
        lab.register("late")
        answers["registered meanwhile"] = lab.insert(late, 4711)
        lab.deregister("late")
        assert lab.send("root", "POST", f"/v1/table/{two}/count_rows", {}).json() == 1, "reading goes on"
        assert lab.insert(f"{RAW}$plain", 8).status_code == 200, "a table that reads no other is written to"

    with ThreadPoolExecutor(1) as beside, monkeypatch.context() as stopping:

        def _begun() -> None:
            stopping.setattr(table_claims.DoorTable, "file_pending_commit", _files_once_it_is_undone)
            answers["begun"] = beside.submit(lab.insert, two, 4711)
            assert authorized.wait(30)

        async def _refused(*_: Any, **__: Any) -> None:  # noqa: ANN401 — the step's own arguments
            await run_in_threadpool(_meanwhile if ends == "undone" else _begun)
            raise ServiceUnavailableError("the database did not answer")

        stopping.setattr(tables, "_require_destination_admits", _refused)
        moving = {"new_table_name": "orders", "new_namespace_id": LAB.split("$")}
        assert lab.send("root", "POST", f"/v1/table/{RAW}$orders/rename", moving).status_code == 503
        moved_back.set()
        answers = {name: answer.result() if isinstance(answer, Future) else answer for name, answer in answers.items()}

    if ends == "undone":
        lab.register("late")
        assert lab.send("rita", "POST", f"/v1/table/{late}/count_rows", {"predicate": "id = 4711"}).json() == 0
    shown = lab.send("rita", "POST", f"/v1/table/{two}/count_rows", {"predicate": "id = 4711"})
    assert shown.json() == 0, "a row written under the lock is shown"
    for door, refused in answers.items():
        assert (refused.status_code, refused.json().get("code")) == (409, 14), f"{door}: {refused.text}"
        why = "reads is moving to another namespace" if ends == "undone" else "changed while"
        assert why in refused.json()["detail"], f"{door}: {refused.text}"
        assert "orders" not in refused.json()["detail"], "its caller may not see the table that moves"
    assert lab.insert(two, 8).status_code == 200, "the clone takes rows again"


def test_a_write_let_in_while_a_table_it_reads_moved_is_refused_once_that_table_has_ended(
    lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The move stopped while the table had no name, its warehouse was deleted, and the timer ended it under the write."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.create("orders", at=RAW)
    _open_the_other_project(lab, OTHER)
    lab.clone("orders", "one", at=OTHER)
    _manages(lab, "root", let=True)
    authorized, ended = threading.Event(), threading.Event()
    files = table_claims.DoorTable.file_pending_commit

    def _files_once_it_has_ended(table: table_claims.DoorTable) -> None:
        authorized.set()
        assert ended.wait(30)
        files(table)

    marks = warehouse_delete._start_delete

    async def _begun_as_the_timer_takes_the_step_over(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the step's own arguments
        """The step's lease begins again once the delete has found it passed, so the delete does not end the table itself."""
        run = await marks(*args, **kwargs)
        seeding.age_table_step(catalog_database.url, orders, by=-2 * LEASE)
        return run

    with ThreadPoolExecutor(1) as beside, monkeypatch.context() as stopping:
        stopping.setattr(rename, "_register_destination", Mock(side_effect=_Killed))
        moving = {"new_table_name": "orders", "new_namespace_id": LAB.split("$")}
        assert lab.send("root", "POST", f"/v1/table/{RAW}$orders/rename", moving).status_code == 500
        [orders] = seeding.owed_tables(catalog_database.url)
        seeding.age_table_step(catalog_database.url, orders, by=2 * LEASE)
        stopping.setattr(warehouse_delete, "_start_delete", _begun_as_the_timer_takes_the_step_over)
        gone = lab.send("root", "DELETE", "/management/v1/warehouses/wh-acme?cascade=true", {})
        assert gone.status_code == 200, gone.text
        stopping.setattr(table_claims.DoorTable, "file_pending_commit", _files_once_it_has_ended)
        write = beside.submit(lab.insert, f"{OTHER}$one", 4711)
        assert authorized.wait(30)
        lab.finish_what_was_stopped(catalog_database)
        ended.set()
        refused = write.result()
    assert (refused.status_code, refused.json().get("code")) == (409, 14), refused.text
    assert lab.insert(f"{OTHER}$one", 8).status_code == 200, "the clone takes rows again"


@pytest.mark.parametrize(
    ("place", "undone"),
    [
        pytest.param({"kind": "table", "id": f"{RAW}$orders"}, False, id="on-it"),
        pytest.param({"kind": "namespace", "id": RAW}, False, id="above-it"),
        pytest.param({"kind": "namespace", "id": RAW}, True, id="above-it-and-the-registration-is-undone"),
    ],
)
def test_a_clone_that_ended_keeps_the_locks_of_the_table_it_read(lab: _Lab, monkeypatch: pytest.MonkeyPatch, place: dict[str, str], undone: bool) -> None:
    """Rows written into the clone lie in its own files, and what is registered later where its source was may be under no lock."""
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.write("orders", at=RAW)
    lab.clone("orders", "one")
    lab.copy("one", "two")
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", place).status_code == 200
    root = {"role": "cleared", "principal": "dex~root"}
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/holders", root).status_code == 200
    _manages(lab, "root", let=True)

    def _written() -> None:
        written = lab.insert(f"{LAB}$two", 4711, mode="overwrite")
        assert written.status_code == 200, written.text

    records = table_claims.record

    def _its_answer_is_lost(*args: Any) -> None:  # noqa: ANN401 — the step's own arguments
        records(*args)
        _written()
        raise ServiceUnavailableError("the database did not answer")

    if undone:
        with monkeypatch.context() as failing:
            failing.setattr(table_claims, "record", _its_answer_is_lost)
            assert _registered(lab, "two", table=f"{LAB}$two").status_code == 503
    else:
        lab.register("two")
        _written()
        lab.deregister("two")
    for ended in ("one", "orders"):
        lab.deregister(ended)
    for opened in ("orders", "one"):
        lifted = lab.send("maud", "DELETE", f"{LOCKS}/locks/pii/places", {"kind": "location", "id": f"{lab.home.bucket}/{opened}"})
        assert lifted.status_code in (200, 404), lifted.text
        assert _registered(lab, opened, table=f"{LAB}${opened}").status_code == 200
    _manages(lab, "root", let=False)
    assert lab.send("maud", "DELETE", f"{LOCKS}/locks/pii/holders", root).status_code == 200

    again = _registered(lab, "two", table=f"{LAB}$two")
    shown = lab.send("rita", "POST", f"/v1/table/{LAB}$two/count_rows", {})
    assert shown.status_code in (403, 404), f"the row written under the lock is shown: {shown.text}"
    assert again.status_code == 403, again.text
    assert ("location", f"{lab.home.bucket}/two") in _lying(lab)


def test_only_a_lift_opens_the_files_of_a_locked_table_that_ended(lab: _Lab, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch) -> None:
    """A registration that holds the files while the lift is asked for, and is undone, does not lock them again."""
    _shelved(lab, _ITSELF)
    _taken_off(lab)
    [(kind, files)] = _lying(lab)

    assert lab.send("maud", "POST", f"{LOCKS}/labels/pii/delete", {}).status_code == 409
    there = {"kind": kind, "id": files}
    assert lab.send("maud", "DELETE", f"{LOCKS}/locks/pii/places", there | {"trashed": True}).status_code == 400
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", there).status_code in (400, 422)

    _killed_after(registering, "claim_the_location", lambda: _registered(lab, "shelf/orders"))
    with monkeypatch.context() as stopping:
        stopping.setattr(lock_steps, "settle_place", AsyncMock(side_effect=_Killed))
        assert lab.send("maud", "DELETE", f"{LOCKS}/locks/pii/places", there).status_code == 500
    lab.finish_what_was_stopped(catalog_database)
    meanwhile = _registered(lab, "shelf/orders")
    assert (meanwhile.status_code, meanwhile.json().get("code")) == (409, 14), meanwhile.text

    lab.age_places(catalog_database)
    lab.finish_what_was_stopped(catalog_database)
    assert _lying(lab) == []
    _manages(lab, "root", let=False)
    assert _registered(lab, "shelf/orders").status_code == 200
    assert lab.send("rita", "POST", f"/v1/table/{_AGAIN}/count_rows", {}).status_code == 200


def _reading(*inputs: str, version: int = 1) -> dict[str, str]:
    """The headers of a write whose run read the tables `inputs`."""
    read = json.dumps([{"table": table.split("$"), "version": version} for table in inputs])
    return {"x-sjobod-run-id": str(uuid4()), "x-sjobod-job-namespace": "jobs", "x-sjobod-job": "derive", "x-sjobod-inputs": read}


def _derived(lab: _Lab, who: dict[str, str], *inputs: str, into: str = f"{LAB}$copy", action: str = "insert", version: int = 1) -> tuple[int, str]:
    """Write one row at a door that takes Arrow as a run that read `inputs`, and answer the status and what the writer is told."""
    row = encode_arrow_stream(pa.table({"id": pa.array([1], pa.int64())}))
    headers = who | _reading(*inputs, version=version) | {"Content-Type": "application/vnd.apache.arrow.stream"}
    answer = lab.catalog.client.post(f"/v1/table/{into}/{action}", content=row, headers=headers)
    return answer.status_code, "" if answer.is_success else answer.json()["detail"]


def _clears(lab: _Lab, principal: str, *, lock: str = "pii") -> None:
    cleared = lab.send("maud", "PUT", f"{LOCKS}/locks/{lock}/holders", {"role": "cleared", "principal": principal})
    assert cleared.status_code == 200, cleared.text


def _refused(lock: str, *, table: str = "orders", into: str = f"{LAB}$copy") -> tuple[int, str]:
    """What the writer is told, with the lock named as `lock`."""
    said = f"commit refused: the input '{LAB}${table}' its run declares lies under {lock}, and {into!r} does not"
    return 403, f"{said}; lock it first, or have somebody who manages that lock write it"


def test_every_door_refuses_to_copy_a_locked_table_to_where_its_lock_is_not(lab: _Lab) -> None:
    lab.create("orders")
    lab.create("copy")
    lab.write("staged")
    lab.files("found")
    _clears(lab, "dex~root")
    lab.lock("orders")
    root, run = lab.catalog.bearer("root"), _reading(f"{LAB}$orders")
    staged = {name.removeprefix("x-").replace("-", ".", 1).replace("-", "_"): value for name, value in run.items()}

    def _sent(path: str, body: dict[str, Any], **headers: str) -> tuple[int, str]:
        answer = lab.catalog.client.post(path, json=body, headers=root | headers)
        return answer.status_code, "" if answer.is_success else answer.json()["detail"]

    told = {
        "insert": _derived(lab, root, f"{LAB}$orders"),
        "merge": _derived(lab, root, f"{LAB}$orders", action="merge_insert?on=id&when_not_matched_insert_all=true"),
        "overwrite": _derived(lab, root, f"{LAB}$orders", action="create?mode=overwrite"),
        "create": _derived(lab, root, f"{LAB}$orders", into=f"{LAB}$fresh", action="create"),
        "update": _sent(f"/v1/table/{LAB}$copy/update", {"updates": [["id", "id + 1"]]}, **run),
        "add_columns": _sent(f"/v1/table/{LAB}$copy/add_columns", {"new_columns": [{"name": "n", "expression": "id + 1"}]}, **run),
        "register": _sent(f"/v1/table/{LAB}$found/register", {"location": "found"}, **run),
        "a staged commit": _sent(f"/v1/table/{LAB}$staged/version/create", lab.staged_append("staged", 2, properties=staged)),
    }
    into = {"create": f"{LAB}$fresh", "register": f"{LAB}$found", "a staged commit": f"{LAB}$staged"}
    assert told == {door: _refused("the lock 'pii'", into=into.get(door, f"{LAB}$copy")) for door in told}
    assert _derived(lab, root, f"{LAB}$copy") == (200, ""), "its input lies under no lock"

    _manages(lab, "root", let=True)
    assert _derived(lab, root, f"{LAB}$orders") == (200, ""), "a manager could lift the lock"
    _manages(lab, "root", let=False)
    lab.lock("copy")
    assert _derived(lab, root, f"{LAB}$orders") == (200, ""), "whoever reads the copy is cleared for what it came from"


def test_a_write_is_refused_while_the_lock_of_its_input_passes_from_an_ending_source_to_the_input(
    two_connections: PostgresDatabase, lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`orders` ends after the locks on `one` itself were read and before those on what it reads are. `hr` lies on `one` and on
    `copy`, so a row records a lock on the input and OpenFGA is not asked."""
    _raw_orders_cloned(lab, LAB, {"kind": "table", "id": f"{RAW}$orders"})
    lab.create("copy")
    defined = lab.send("maud", "POST", f"{LOCKS}/labels/define", {"name": "hr", "scope": ["table", "namespace"], "kind": "marker", "locked": True})
    assert defined.status_code == 200, defined.text
    for lock in ("pii", "hr"):
        _clears(lab, "dex~root", lock=lock)
    for name in ("one", "copy"):
        placed = lab.send("maud", "PUT", f"{LOCKS}/locks/hr/places", {"kind": "table", "id": f"{LAB}${name}"})
        assert placed.status_code == 200, placed.text
    _manages(lab, "root", let=False)
    releases = _dropped_and_released(lab, two_connections, cascade=False)
    recorded_sources, released = source_edges.recorded_sources, []

    async def _ends_first(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the real one's
        if not released:
            released.append(await asyncio.get_running_loop().run_in_executor(None, releases))
        return await recorded_sources(*args, **kwargs)

    monkeypatch.setattr(source_edges, "recorded_sources", _ends_first)

    written = _derived(lab, lab.catalog.bearer("root"), f"{LAB}$one")

    assert [answer.status_code for answer in released] == [200], "the source did not end inside the write"
    assert written == _refused("the lock 'pii'", table="one")


def _drops_copy(lab: _Lab) -> None:
    lab.catalog.ok(f"/v1/table/{LAB}$copy/drop", "root", json={})


def _makes_copy_again(lab: _Lab) -> None:
    _drops_copy(lab)
    lab.create("copy")


def _puts_another_in_place_of_copy(lab: _Lab) -> None:
    lab.catalog.ok(f"/v1/table/{LAB}$copy/rename", "root", json={"new_table_name": "aside", "new_namespace_id": LAB.split("$")})
    lab.create("copy")


def _declares_fresh(lab: _Lab) -> None:
    lab.catalog.ok(f"/v1/table/{LAB}$fresh/declare", "root", json={})


def _registers_empty_again(lab: _Lab) -> None:
    _manages(lab, "root", let=True)
    lab.deregister("empty")
    lab.register("empty")


@pytest.mark.parametrize(
    ("action", "read", "into", "meanwhile"),
    [
        pytest.param("create", "orders", "copy", _drops_copy, id="create-dropped"),
        pytest.param("create?mode=ExistOk", "orders", "copy", _drops_copy, id="exist-ok-dropped"),
        pytest.param("create?mode=Overwrite", "orders", "copy", _drops_copy, id="overwrite-dropped"),
        pytest.param("create?mode=ExistOk", "copy", "copy", _drops_copy, id="dropped-and-itself-the-input"),
        pytest.param("create?mode=ExistOk", "orders", "copy", _makes_copy_again, id="exist-ok-made-again"),
        pytest.param("create?mode=Overwrite", "orders", "copy", _puts_another_in_place_of_copy, id="overwrite-another-under-the-name"),
        pytest.param("create", "orders", "fresh", _declares_fresh, id="create-declared-since"),
        pytest.param("create?mode=Overwrite", "orders", "fresh", _declares_fresh, id="overwrite-declared-since"),
        pytest.param("create", "orders", "empty", _registers_empty_again, id="create-registered-again-in-its-place"),
        pytest.param("register", "orders", "copy", _drops_copy, id="register-dropped"),
    ],
)
def test_a_create_that_names_a_locked_input_writes_no_table_but_the_one_whose_locks_were_judged(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch, action: str, read: str, into: str, meanwhile: Callable[[_Lab], None]
) -> None:
    lab.create("orders")
    lab.create("copy")
    lab.register("empty")
    _clears(lab, "dex~root")
    for name in ("orders", "copy", "empty"):
        lab.lock(name)
    if into == "fresh":
        _manages(lab, "root", let=True)
    lab.files("found")
    judged = write_doors.require_declared_inputs
    left: list[Any] = []

    def _stands() -> Any:  # noqa: ANN401 — a count, or the reason there is none
        answer = lab.send("root", "POST", f"/v1/table/{LAB}${into}/count_rows", {})
        return answer.json() if answer.is_success else answer.json()["detail"]

    async def _then(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the judgement's own arguments
        declared = await judged(*args, **kwargs)
        if not left:
            await asyncio.to_thread(meanwhile, lab)
            left.append(await asyncio.to_thread(_stands))
        return declared

    monkeypatch.setattr(write_doors, "require_declared_inputs", _then)
    row, sent_as = encode_arrow_stream(pa.table({"id": pa.array([1], pa.int64())})), "application/vnd.apache.arrow.stream"
    code = 14
    if action == "register":
        row, sent_as, code = b'{"location": "found"}', "application/json", 5
    headers = lab.catalog.bearer("root") | _reading(f"{LAB}${read}") | {"Content-Type": sent_as}
    answer = lab.catalog.client.post(f"/v1/table/{LAB}${into}/{action}", content=row, headers=headers)

    assert (answer.status_code, answer.json().get("code")) == (409, code), answer.text
    assert [_stands()] == left, "no row landed under the name"


@pytest.mark.parametrize(
    ("places", "read", "into", "lock"),
    [
        pytest.param({"pii": RAW}, "orders", f"{LAB}$copy", "pii", id="above-the-input"),
        pytest.param({"pii": RAW}, "one", f"{LAB}$copy", "pii", id="on-what-the-input-reads"),
        pytest.param({"pii": f"{RAW}$orders", "secret": f"{LAB}$copy"}, "orders", f"{LAB}$copy", "pii", id="another-lock-on-the-target"),
        pytest.param({"pii": RAW}, "orders", f"{RAW}$new", None, id="above-a-target-not-made-yet"),
        pytest.param({"pii": RAW}, "orders", f"{LAB}$one", None, id="on-what-the-target-reads"),
    ],
)
def test_a_lock_counts_wherever_it_reaches_the_input_or_the_target(lab: _Lab, places: dict[str, str], read: str, into: str, lock: str | None) -> None:
    lab.catalog.ok(f"/v1/namespace/{RAW}/create", "root", json={})
    lab.create("orders", at=RAW)
    lab.clone("orders", "one")
    lab.create("copy")
    secret = {"name": "secret", "scope": ["table", "namespace"], "kind": "marker", "locked": True}
    assert lab.send("maud", "POST", f"{LOCKS}/labels/define", secret).status_code == 200
    for name, place in places.items():
        _clears(lab, "dex~root", lock=name)
        where = {"kind": "table" if place.count("$") > 1 else "namespace", "id": place}
        assert lab.send("maud", "PUT", f"{LOCKS}/locks/{name}/places", where).status_code == 200

    status, said = _derived(lab, lab.catalog.bearer("root"), lab.path(read), into=into, action="insert" if into != f"{RAW}$new" else "create")
    assert (status, lock is None or f"the lock '{lock}'" in said) == (200 if lock is None else 403, True), said


def test_a_lock_that_does_not_stand_yet_counts_on_the_input_and_not_on_the_target(lab: _Lab, catalog_database: PostgresDatabase) -> None:
    for name in ("orders", "copy"):
        lab.create(name)
    _clears(lab, "dex~root")

    def _written_while_they_are_laid() -> tuple[int, str]:
        with psycopg.connect(catalog_database.url) as owner:
            owner.execute("UPDATE sjobod.lock_places SET state = 'locking', changed_at = clock_timestamp()")
        return _derived(lab, lab.catalog.bearer("root"), f"{LAB}$orders")

    assert lab.send("maud", "PUT", f"{LOCKS}/locks/pii/places", {"kind": "namespace", "id": LAB}).status_code == 200
    assert _written_while_they_are_laid() == (200, ""), "one place covers both"
    for name in ("orders", "copy"):
        lab.lock(name)
    assert _written_while_they_are_laid() == _refused("the lock 'pii'")


def _under_a_permit(lab: _Lab, dex_issuer: Any) -> dict[str, str]:  # noqa: ANN401 — the root conftest's DexIssuer
    """The headers of an account, cleared itself, that writes in the namespace for `root`."""
    agent = "dex-client~agent"
    lab.catalog.ok(f"/management/v1/namespace/{LAB}/access/grant", "root", json={"user": agent, "relation": "writer"})
    _clears(lab, agent)
    covered = {"account": agent, "objects": [{"kind": "namespace", "id": LAB, "rung": "writer"}]}
    permit = lab.catalog.ok("/management/v1/permits", "root", json=covered | {"ends_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()})
    return {"Authorization": f"Bearer {dex_issuer.mint_client('agent', audience='lance-catalog')}", "x-lance-permit": permit["id"]}


def test_the_refusal_names_a_lock_only_to_who_sees_the_projects_labels(
    lab: _Lab,
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    lab.create("orders")
    lab.create("copy")
    for writer in ("dex~wes", "dex~rita"):
        lab.catalog.ok(f"/management/v1/namespace/{LAB}/access/grant", "root", json={"user": writer, "relation": "writer"})
    for principal in ("dex~wes", "dex~root"):
        _clears(lab, principal)
    lab.lock("orders")
    under_it = _under_a_permit(lab, dex_issuer)

    absent, uncleared = (_derived(lab, lab.catalog.bearer("rita"), f"{LAB}${name}") for name in ("nothing", "orders"))
    assert (uncleared[0], uncleared[1].replace("orders", "nothing")) == absent == (400, absent[1]), "she is not told that it is there, or locked"

    caplog.clear()
    assert _derived(lab, lab.catalog.bearer("wes"), f"{LAB}$orders") == _refused("a lock")
    denied = [record.__dict__ for record in caplog.records if record.__dict__.get("audit.outcome") == "deny"]
    assert [(one["audit.action"], one.get("audit.relation"), one.get("audit.lock")) for one in denied] == [
        ("authz", "can_lift", "refused"),
        ("write_judge", None, None),
    ]

    _manages(lab, "root", let=True)
    assert _derived(lab, under_it, f"{LAB}$orders") == _refused("a lock"), "the person manages it and the account does not"
    managing = lab.send("root", "PUT", f"{LOCKS}/lock-managers", {"principal": "dex-client~agent"})
    assert managing.status_code == 200, managing.text
    assert _derived(lab, under_it, f"{LAB}$orders") == (200, "")
    _manages(lab, "root", let=False)
    assert _derived(lab, under_it, f"{LAB}$orders") == _refused("a lock"), "the account manages it and the person does not"

    _manages(lab, "root", let=True)
    judges = write_doors.refuse_to_leave_locks

    async def _judges_late(*args: Any, **kwargs: Any) -> set[str]:  # noqa: ANN401 — the real one's arguments
        await run_in_threadpool(Context().run, lab.deregister, "orders")
        return await judges(*args, **kwargs)

    monkeypatch.setattr(write_doors, "refuse_to_leave_locks", _judges_late)
    status, said = _derived(lab, lab.catalog.bearer("root"), f"{LAB}$orders")
    assert (status, said.replace("orders", "nothing")) == absent, "it ended after the right to read it was asked"


def test_an_input_locked_past_the_doors_is_copied_by_nobody(lab: _Lab, dex_issuer: Any) -> None:  # noqa: ANN401 — the root conftest's DexIssuer
    """No row says which lock it is, so nobody can be found to manage it."""
    lab.create("orders")
    lab.create("other")
    lab.create("copy")
    _clears(lab, "dex~root")
    _manages(lab, "root", let=True)
    under_it = _under_a_permit(lab, dex_issuer)
    lab.lock("other")
    lab.catalog.store.write(lab.edge("orders", "other"))
    for writer in (lab.catalog.bearer("root"), under_it):
        status, said = _derived(lab, writer, f"{LAB}$orders")
        assert (status, "a lock that was not placed at the catalog's doors" in said) == (403, True), said


def test_only_a_write_that_names_a_locked_input_pays_for_it(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    lab.create("orders")
    lab.create("plain")
    lab.create("copy")
    _clears(lab, "dex~root")
    lab.lock("orders")
    root = lab.catalog.bearer("root")
    asked: list[int] = []
    each = fga_reads.check_each

    async def _counted(client: OpenFgaClient, questions: Any, **kwargs: Any) -> dict[str, bool]:  # noqa: ANN401 — the real one's arguments
        asked.extend(1 for one in questions.values() if one.relation == "can_lift")
        return await each(client, questions, **kwargs)

    monkeypatch.setattr(fga_reads, "check_each", _counted)

    def _cost(*inputs: str) -> tuple[int, int]:
        asked.clear()
        with statements_naming("sjobod.lock_places") as ran:
            _derived(lab, root, *inputs)
        return len(ran), len(asked)

    assert [_cost(), _cost(f"{LAB}$plain"), _cost(f"{LAB}$plain", f"{LAB}$orders")] == [(0, 0), (1, 0), (1, 1)]

    lab.create("other")
    for clone in ("one", "two"):
        lab.clone("plain", clone)

    def _statements(*inputs: str) -> int:
        with statements_naming("sjobod.") as ran:
            assert _derived(lab, root, *(lab.path(name) for name in inputs)) == (200, "")
        return len(ran)

    for_one, for_two = _statements("one") - _statements("plain"), _statements("one", "two") - _statements("plain", "other")
    assert (for_one, for_two) == (3, 3), "however many of them are clones"


def _described(lab: _Lab, name: str, who: str = "root") -> Any:  # noqa: ANN401 — an httpx Response
    described = lab.send(who, "POST", f"/management/v1/table/{lab.path(name)}/labels/describe", {})
    assert described.status_code == 200, described.text
    return described


def test_a_clone_shows_each_lock_that_reaches_it_through_what_it_reads(lab: _Lab) -> None:
    _raw_orders_cloned(lab, LAB, {"kind": "namespace", "id": RAW})
    lab.lock("two")

    def _shown(answer: Any) -> list[tuple[str, str, str, str]]:  # noqa: ANN401 — an httpx Response
        return [(lock["name"], lock["project"], lock["lies"], lock["state"]) for lock in answer.json()["locks"]]

    through = ("pii", "acme", "source", "locked")
    assert [_shown(_described(lab, name)) for name in ("one", "two")] == [[through], [("pii", "acme", "own", "locked"), through]]
    removed = lab.send("root", "POST", f"/management/v1/table/{LAB}$one/labels/remove", {"name": "team"})
    assert _shown(removed) == [through], "the doors that change a label answer the same"


def test_a_lock_on_what_a_clone_reads_is_named_only_to_who_sees_the_labels_of_its_project(lab: _Lab) -> None:
    _raw_orders_cloned(lab, OTHER, {"kind": "table", "id": f"{RAW}$orders"})
    lab.catalog.ok(f"/management/v1/namespace/{OTHER}/access/grant", "root", json={"user": "dex~maud", "relation": "reader"})
    source = lab.catalog.uuid("table", f"{RAW}$orders", "root")

    named = _described(lab, "two", "maud").json()["locks"]
    assert [(lock.get("name"), lock.get("project"), lock["lies"]) for lock in named] == [("pii", "acme", "source")]
    unnamed = _described(lab, "two", "rita")
    assert unnamed.json()["locks"] == [{"lies": "source"}]
    assert [told for told in ("pii", "acme", "raw", "orders", named[0]["uuid"], source) if told in unnamed.text] == []


def test_a_lock_handed_on_from_another_project_is_named_only_to_who_sees_the_labels_there(lab: _Lab, catalog_database: PostgresDatabase) -> None:
    _raw_orders_cloned(lab, OTHER, {"kind": "table", "id": f"{RAW}$orders"})
    lab.catalog.ok(f"{LOCKS}/labels/define", "maud", json={"name": "vip", "scope": ["table", "namespace"], "kind": "marker", "locked": True})
    assert lab.send("maud", "PUT", f"{LOCKS}/locks/vip/places", {"kind": "table", "id": f"{RAW}$orders"}).status_code == 200
    of_other = "/management/v1/projects/other"
    assert lab.send("root", "PUT", f"{of_other}/lock-managers", {"principal": "dex~olga"}).status_code == 200
    for person in ("maud", "olga"):
        lab.catalog.ok(f"/management/v1/namespace/{OTHER}/access/grant", "root", json={"user": f"dex~{person}", "relation": "reader"})
    lab.catalog.ok(f"{of_other}/labels/define", "olga", json={"name": "hr", "scope": ["table", "namespace"], "kind": "marker", "locked": True})
    assert lab.send("olga", "PUT", f"{of_other}/locks/hr/places", {"kind": "table", "id": lab.path("one")}).status_code == 200
    source = lab.catalog.uuid("table", f"{RAW}$orders", "root")
    assert _ENDS["deregistered"](lab, catalog_database)().status_code == 200
    lab.age_places(catalog_database)
    lab.finish_what_was_stopped(catalog_database)

    def _shown(answer: Any) -> list[tuple[str | None, str | None, str]]:  # noqa: ANN401 — an httpx Response
        return [(lock.get("name"), lock.get("project"), lock["lies"]) for lock in answer.json()["locks"]]

    for clone, lies in (("one", "own"), ("two", "source")):
        managed = _described(lab, clone, "maud")
        assert _shown(managed) == [("hr", "other", lies), ("pii", "acme", lies), ("vip", "acme", lies)]
        uuids = [lock["uuid"] for lock in managed.json()["locks"][1:]]
        hidden = _described(lab, clone, "olga")
        assert _shown(hidden) == [("hr", "other", lies), (None, None, lies)], "one entry for both"
        assert hidden.json()["locks"][1] == {"lies": lies}
        assert [told for told in ("pii", "vip", "acme", "raw", "orders", *uuids, source) if told in hidden.text] == []


def test_only_a_clone_pays_for_the_locks_of_what_it_reads(lab: _Lab) -> None:
    _raw_orders_cloned(lab, LAB, {"kind": "table", "id": f"{RAW}$orders"})
    lab.create("plain")

    def _cost(name: str) -> int:
        with statements_naming("sjobod.") as ran:
            _described(lab, name)
        return len(ran)

    assert [_cost(name) for name in ("plain", "one", "two")] == [5, 8, 8], "a clone of a clone names both in its own record"

    lab.write("middle")
    lab.clone("middle", "three")
    lab.deregister("middle")
    lab.clone("plain", "middle")
    lab.lock("plain")
    assert _cost("three") == 9, "one more, since what lies there now reads a table that its record does not name"
    assert [lock["lies"] for lock in _described(lab, "three").json()["locks"]] == ["source"]

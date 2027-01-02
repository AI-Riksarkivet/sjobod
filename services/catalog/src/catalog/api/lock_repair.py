"""Bring what OpenFGA holds about locks back to what their rows say, and count each difference as an alarm.

A project is judged in one transaction that holds its row and its locks' rows, and OpenFGA is read inside it, so no door is
half way through a change of them. A row that owes a step is left to the step. A `lock` edge without a row is kept: after a
restore of the database it may be the last trace of a lock.

What is deleted follows from the rows, the settings and OpenFGA alone. What a bucket answers leads to writes only, so one that cannot be
read leaves its own places as they are and the others are mended.
"""

import asyncio
import logging
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Mapping
from functools import partial
from typing import Final

from lance_namespace import ConcurrentModificationError, LanceNamespaceError, ServiceUnavailableError
from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple
from opentelemetry import metrics
from pydantic import BaseModel, ConfigDict, Field, SkipValidation
from sqlalchemy import Text, cast
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from tenacity import retry, retry_if_exception_type, stop_after_attempt, stop_after_delay, wait_fixed

from catalog.api import ended_namespaces, gate_steps, lock_alarms, lock_steps
from catalog.api.authz import warehouse_grants
from catalog.api.authz.context import AuthzContext
from catalog.api.authz.link_repair import rebuild_links
from catalog.api.dependencies import Resolver, app_wire, get_fga_client
from catalog.api.lock_alarms import Cause
from catalog.api.ticks import Tick
from catalog.core.config import Settings
from catalog.core.identifiers import warehouse_of
from catalog.core.not_found import ProjectNotFoundError
from catalog.core.rows import LabelDefinitionRow, LockHolderRow, LockPlaceRow
from catalog.services import locks, project_gates, provenance, source_edges, table_rows, trashing
from catalog.services.grant_reconcile import minted_uuid
from catalog.services.row_locks import waiting_at_most
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_reads, fga_resilience, fga_writes
from lakehouse.lancekit.lance_session import fresh_session
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.process.log_handler import said
from lakehouse.process.own_threads import ThreadSet
from lakehouse.process.supervision import Work
from lakehouse.records import namespace_index, project_records, warehouse_records
from lakehouse.records import table_rows as recorded_tables
from lakehouse.storage.credential import StoreCredentialUnavailableError


log = logging.getLogger(__name__)

__all__ = ["LockRepairTick", "before_serving", "create_series", "forget_measured", "report_sources_by_hand", "tick"]

#: How long a relation changed past the doors may stand.
PERIOD_SECONDS: Final = 300.0
#: How long a starting pod judges before it serves. Its startup probe ends it after 300 s, and the start logs in to the secret
#: store, the object store and OpenFGA before this, each of which may have to wait for an answer.
_START_SECONDS: Final = 120.0
#: How much of that it may spend on reading buckets, which leaves as much to mend what was read.
_START_READS_SECONDS: Final = 60.0
#: How soon what a start left is judged again. Until then a lock lost there refuses nobody.
_RETRY_SECONDS: Final = 30.0
#: How many buckets are read at a time. One that never answers holds its thread for about 42 s (pylance 15.0.0).
_READS_AT_ONCE: Final = 8
_CLONES: Final = "the clones"

_CAUSE_OF: Final[frozendict[str, Cause]] = frozendict(
    {"lock_manager": "manager_by_hand", "cleared": "clearance_without_a_row", "upkeep": "clearance_without_a_row"}
)

_meter = metrics.get_meter("lance.catalog")
_buckets_unread = _meter.create_counter(
    "catalog.locks.buckets_unread",
    unit="{read}",
    description="Reads of a warehouse's bucket that failed while the lock repair judged the locks on its namespaces, which it then left as they were.",
)

# What the last tick counted, empty on a replica that did not run the last window, which then reports nothing.
_measured: list[locks.Measured] = []


def _observe(read: Callable[[locks.Measured], int]) -> Callable[[metrics.CallbackOptions], list[metrics.Observation]]:
    return lambda _options: [metrics.Observation(read(one)) for one in _measured]


def _create_gauges(meter: metrics.Meter) -> None:
    meter.create_observable_gauge(
        "catalog.locks.steps_owed",
        callbacks=[_observe(lambda measured: measured.steps_owed)],
        unit="{step}",
        description="Changes of a lock that a stopped request left unfinished, and projects where a lock could miss a clone in a chain that is too long.",
    )
    meter.create_observable_gauge(
        "catalog.locks.unmanaged_projects",
        callbacks=[_observe(lambda measured: measured.unmanaged_projects)],
        unit="{project}",
        description="Projects in which a lock lies and that have no lock manager.",
    )
    meter.create_observable_gauge(
        "catalog.locks.waiting_projects",
        callbacks=[_observe(lambda measured: measured.waiting_projects)],
        unit="{project}",
        description="Projects that wait for the locks they expect, and give out no row until every one stands.",
    )


_create_gauges(_meter)


def create_series() -> None:
    """Export every counter at 0, or an alert on the increase would miss the first one."""
    lock_alarms.create_series()
    _buckets_unread.add(0)


def forget_measured() -> None:
    """Stop reporting what this replica counted, for when another replica ran the window."""
    _measured.clear()


class LockRepairTick(BaseModel):
    """What one repair found."""

    alarms: Counter[Cause] = Field(default_factory=Counter)


class _Left(BaseModel):
    """What is still to be judged, by name. `None` until it is listed."""

    parts: list[str] | None = None
    #: The ERROR lines logged so far, each by its event, what it is about and the error's type. A round logs no line again.
    told: set[tuple[str, ...]] = Field(default_factory=set)


class _Judged(BaseModel):
    """What one project's rows and edges said while its locks were held."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    #: The warehouse and the name of each locked namespace.
    locked: set[tuple[str, str]]
    #: The lock and the namespace's name of each place, in whatever state.
    placed: set[tuple[str, str]]
    #: The edges to a namespace that no place accounts for, as far as the names read so far tell.
    unexplained: list[SkipValidation[ClientTuple]]


def _key(tup: ClientTuple) -> tuple[str, str, str]:
    return tup.user, tup.relation, tup.object


# A few tries, since until the next round a lock lost in what was not read refuses nobody.
@retry(
    retry=retry_if_exception_type((OSError, ValueError, RuntimeError)),
    wait=wait_fixed(1),
    stop=stop_after_attempt(3) | stop_after_delay(10),
    reraise=True,
)
def _recorded(root: str, settings: Settings) -> namespace_index.RecordedNamespaces:
    return namespace_index.recorded_namespaces([root], settings.storage_options(), session=fresh_session())


class _Repair(BaseModel):
    """One repair, and what it found so far."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    client: SkipValidation[OpenFgaClient]
    database: SkipValidation[Database]
    resolver: SkipValidation[Resolver]
    settings: Settings
    #: The threads on which buckets are read. One that hangs keeps its thread, so no other work may need them.
    threads: SkipValidation[ThreadSet]
    #: `_Left.told`, the same set and no copy of it.
    told: SkipValidation[set[tuple[str, ...]]]
    #: How long its reads of buckets may take in all, or `None`.
    reads_at_most: float | None = None
    standing: dict[str, warehouse_records.WarehouseRecord] = Field(default_factory=dict)
    #: The uuid of each namespace by name, by the warehouse, for each whose bucket was read.
    recorded: dict[str, dict[str, str]] = Field(default_factory=dict)
    unread: set[str] = Field(default_factory=set)
    found: LockRepairTick = Field(default_factory=LockRepairTick)
    #: Why something could not be judged, by its name.
    failed: dict[str, SkipValidation[Exception]] = Field(default_factory=dict)

    async def parts(self) -> list[str]:
        """What there is to judge, by name.

        The clones, each warehouse, each project, and each lock that refuses and that the database does not know.

        Raises:
            ServiceUnavailableError: OpenFGA or the database did not answer.
        """
        async with self.database.reading() as session:
            standing = await project_records.standing_projects(session)
            projects = [fga_ids.project_object(one.id) for one in standing]
            defined = {locks.lock_object(each) for each in (await session.exec(select(LabelDefinitionRow.id).where(col(LabelDefinitionRow.locked)))).all()}
            defined |= {locks.lock_object(one.gate) for one in standing if one.gate is not None}
            warehouses = {fga_ids.warehouse_object(one.id) for one in await warehouse_records.standing_warehouses(session)}
        # The estate's own has no record.
        warehouses.add(self.settings.fga_default_warehouse_object)
        refusing = [tup.object async for tup in fga_reads.every_tuple(self.client, user=fga_ids.USER_WILDCARD, obj="lock:")]
        return [_CLONES, *sorted(warehouses), *projects, *(lock for lock in refusing if lock not in defined)]

    async def apart(self, what: str) -> None:
        """Judge the part of that name, and keep its failure from the parts after it.

        Raises:
            ServiceUnavailableError: OpenFGA or the database did not answer, which the other parts would meet too.
        """
        kind, _, key = what.partition(":")
        try:
            match kind:
                case "project":
                    await self.project(key)
                case "warehouse":
                    await self.maintenance_on(what)
                case "lock":
                    await self.undefined(what)
                case _:
                    await self.clones()
        except Exception as exc:  # noqa: BLE001 — an outage is raised again
            self._keep(what, exc)

    def _keep(self, what: str, exc: Exception) -> None:
        """Keep `exc` as why the part `what` could not be judged.

        Raises:
            ServiceUnavailableError: `exc` itself, where OpenFGA or the database did not answer.
        """
        if isinstance(exc, ServiceUnavailableError) and not fga_resilience.is_refusal(exc):
            raise exc
        if isinstance(exc, ConcurrentModificationError):
            log.warning("lock_repair_project_busy", extra={"judged": what})
        else:
            self._tell("lock_repair_part_failed", exc, judged=what)
        self.failed[what] = exc

    def _tell(self, event: str, exc: Exception, **about: str) -> None:
        line = (event, *about.values(), type(exc).__name__)
        if line not in self.told:
            self.told.add(line)
            log.error(event, extra={**about, "error": said(exc)})

    def _alarm(self, cause: Cause, tup: ClientTuple, *, done: str) -> None:
        # At once, since a later read of the same repair may fail.
        lock_alarms.raise_alarm(cause, tup, done=done)
        self.found.alarms[cause] += 1

    def _unread(self, warehouse: str, exc: Exception) -> None:
        self._tell("lock_repair_bucket_unread", exc, warehouse=warehouse)
        _buckets_unread.add(1)
        self.unread.add(warehouse)

    async def _write(self, tup: ClientTuple) -> None:
        await fga_writes.write_tuples(self.client, [tup], actor=locks.THE_CLOCK, origin="lock_repair")  # noqa: TID251
        self._alarm("relation_changed", tup, done="written")

    async def _delete(self, tup: ClientTuple) -> None:
        await fga_writes.delete_tuples(self.client, [tup], actor=locks.THE_CLOCK, origin="lock_repair")  # noqa: TID251
        self._alarm(_CAUSE_OF.get(tup.relation, "relation_changed"), tup, done="deleted")

    async def clones(self) -> None:
        """Write each lost edge over which a lock on a table holds for its clones.

        Raises:
            ConcurrentModificationError: The row of a clone was held past the wait. The others were mended.
            ServiceUnavailableError: OpenFGA or the database did not answer.
        """
        await source_edges.mend(self.client, self.database, actor=locks.THE_CLOCK, changed=lambda tup, done: self._alarm("relation_changed", tup, done=done))

    async def maintenance_on(self, warehouse: str) -> None:
        """Take `maintenance`, which opens the files under every lock, from whoever the release does not name on `warehouse`.

        The release's own accounts are left to its start. While one release replaces another, the pods of both repair, and
        each would otherwise take from the other's maintainer what the other gives back.

        Raises:
            ServiceUnavailableError: OpenFGA did not answer.
        """
        named = {tup.user for tup in warehouse_grants.maintainer_tuples(self.settings, warehouse)} | warehouse_grants.own_users(self.settings)
        for tup in await fga_reads.read_all_tuples(self.client, obj=warehouse, relation="maintenance"):
            if tup.user not in named:
                await self._delete(tup)

    async def read_what_holds_places(self, parts: Collection[str]) -> None:
        """Read which namespaces stand in each warehouse that holds a locked one or something in the trash, for the projects among `parts`.

        A namespace that ended before what was dropped from it is put back into the trash, where the locks are then laid on it.
        Where that fails, its project counts as not judged, and everything else is judged all the same.

        Raises:
            ServiceUnavailableError: OpenFGA or the database did not answer.
        """
        async with self.database.reading() as session:
            holding = set((await session.exec(select(LockPlaceRow.warehouse).where(col(LockPlaceRow.namespace).is_not(None)))).all())
            self.standing = {one.id: one for one in await warehouse_records.standing_warehouses(session)}
            needed = await trashing.needed_namespaces(session)
        holding |= {warehouse_of(name) for name in needed.values()}
        await self._read([one.id for one in self.standing.values() if one.id in holding and fga_ids.project_object(one.project) in parts])
        for warehouse, recorded in self.recorded.items():
            here = {namespace: name for namespace, name in needed.items() if warehouse_of(name) == warehouse}
            try:
                await ended_namespaces.put_back(self.client, self.database, needed=here, standing=recorded)
            except Exception as exc:  # noqa: BLE001 — an outage is raised again
                self._keep(fga_ids.project_object(self.standing[warehouse].project), exc)

    async def _read(self, warehouses: Collection[str]) -> None:
        """Read which namespaces stand in each of the `warehouses`. One that did not answer, or not in time, is unread."""
        turns = asyncio.Semaphore(_READS_AT_ONCE)

        async def _one(warehouse: str) -> None:
            try:
                async with turns:
                    index = await self.threads.run(_recorded, self.standing[warehouse].root_uri, self.settings)
            except Exception as exc:  # noqa: BLE001 — only the store and its credential are asked, and whatever they raise is an unread bucket
                self._unread(warehouse, exc)
            else:
                self.recorded[warehouse] = {name: each for each, name in index.by_uuid.items()}

        try:
            async with asyncio.timeout(self.reads_at_most), asyncio.TaskGroup() as reads:
                for warehouse in warehouses:
                    reads.create_task(_one(warehouse))
        except TimeoutError:
            for warehouse in set(warehouses) - self.recorded.keys() - self.unread:
                self._unread(warehouse, TimeoutError("not read in the time a start has"))
        for warehouse in self.recorded.keys() & warehouses:
            # Resolved here, so that a lookup under a project's transaction opens no second one.
            await self.resolver.warehouse_root(warehouse)

    async def project(self, project: str) -> None:
        """Mend every relation of the project's locks.

        Raises:
            ServiceUnavailableError: OpenFGA or the database did not answer.
            ConcurrentModificationError: A change of the project's locks outlasted the wait.
        """
        async with self.database.writing() as session, waiting_at_most(session, what=f"the locks of project {project!r}"):
            if not await _hold(session, project):
                return
            judged = await self._judge(session, project)
            gated = await project_gates.gate_of(session, project) is not None
        if gated:
            for tup in await gate_steps.settle(self.client, self.database, project, by=locks.THE_CLOCK, origin="lock_repair"):
                # Whoever it lets in would pass the gate.
                await self._delete(tup)
        await self._report(project, judged)
        # With the locks free again: this reads everything beneath a place, and each link is judged on its own before it is written.
        unlinked: dict[str, set[str]] = {}
        for warehouse, place in judged.locked:
            if warehouse in self.recorded:
                unlinked.setdefault(warehouse, set()).update(await self._unlinked(place, self.recorded[warehouse]))
        for warehouse, objects in unlinked.items():
            await self._link(warehouse, sorted(objects))

    async def _judge(self, session: AsyncSession, project: str) -> _Judged:
        """Mend the project's own relations."""
        defined = select(LabelDefinitionRow.id).where(col(LabelDefinitionRow.project) == project, col(LabelDefinitionRow.locked))
        definitions = (await session.exec(defined)).all()
        holders = (await session.exec(select(LockHolderRow).where(col(LockHolderRow.project) == project).with_for_update())).all()
        # In the order of `locks.hold_places_at`, or this and a namespace that arrives could each wait for a row the other holds.
        of_it = select(LockPlaceRow).where(col(LockPlaceRow.project) == project)
        places = (await session.exec(of_it.order_by(col(LockPlaceRow.id)).with_for_update())).all()
        held = [tup async for tup in fga_reads.every_tuple(self.client, obj=fga_ids.project_object(project), relation="lock_manager")]
        await self._mend([], [row for row in holders if row.definition is None], held)
        unexplained: list[ClientTuple] = []
        for definition in definitions:
            held = [tup async for tup in fga_reads.every_tuple(self.client, obj=locks.lock_object(definition))]
            await self._mend(locks.switch_tuples(project, definition), [row for row in holders if row.definition == definition], held)
            unexplained += await self._mend_edges(session, definition, [row for row in places if row.definition == definition])
        return _Judged(
            locked={(row.warehouse, row.namespace) for row in places if row.state == "locked" and row.namespace is not None},
            placed={(locks.lock_object(row.of.definition), row.namespace) for row in places if row.namespace is not None},
            unexplained=unexplained,
        )

    async def _mend(self, always: list[ClientTuple], holders: list[LockHolderRow], held: list[fga_reads.StoredTuple]) -> None:
        """Make the tuples `held` on one object those of its rows."""
        wanted = {_key(tup): (tup, None) for tup in always}
        wanted |= {_key(tup := locks.holder_tuple(row)): (tup, row.ends_at) for row in holders if row.state == "held"}
        owing = {_key(locks.holder_tuple(row)) for row in holders if row.state != "held"}
        ends = {_key(tup): fga_reads.end_of(tup) for tup in held}
        for key, (tup, ends_at) in wanted.items():
            if key not in ends or ends[key] != ends_at:
                await self._write(tup)
        for tup in held:
            if _key(tup) not in wanted and _key(tup) not in owing:
                await self._delete(tup)

    async def _mend_edges(self, session: AsyncSession, definition: uuid.UUID, places: list[LockPlaceRow]) -> list[ClientTuple]:
        """Write the edges the places lack, and keep the ones no place accounts for. Answers those of them to a namespace."""
        held = {_key(tup) for tup in await _edges_of(self.client, locks.lock_object(definition))}
        accounted: set[tuple[str, str, str]] = set()
        for row in places:
            trashed = [] if row.namespace is None else await locks.trashed_at(session, row.namespace)
            wanted = locks.edges(row, namespaces=trashed)
            accounted |= {_key(edge) for edge in wanted}
            for edge in wanted:
                if row.state == "locked" and _key(edge) not in held and await source_edges.hold_relations(session, edge.object):
                    await self._write(edge)
            if row.namespace is not None and (standing := self.recorded.get(row.warehouse, {}).get(row.namespace)) is not None:
                [by_index] = locks.edges(row, namespaces=[standing])
                accounted.add(_key(by_index))
                lacking = row.state == "locked" and _key(by_index) not in held
                if lacking and await self._stands(row.warehouse, row.namespace, standing):
                    await self._write(by_index)
        unexplained: list[ClientTuple] = []
        left = sorted(held - accounted)
        ended = await _ended_tables(session, {obj for _, _, obj in left})
        for user, relation, obj in left:
            edge = ClientTuple(user=user, relation=relation, object=obj)
            if obj.startswith("namespace:") and minted_uuid(obj) is not None:
                unexplained.append(edge)
            elif obj not in ended:
                self._alarm("relation_changed", edge, done="kept")
        return unexplained

    async def _report(self, project: str, judged: _Judged) -> None:
        """Report each unexplained edge, unless the namespace has the name of a place or a name that could not be read."""
        if not judged.unexplained:
            return
        # A lock may have been written past the doors where the project has no place, so these were not read yet.
        await self._read([one.id for one in self.standing.values() if one.project == project and one.id not in self.recorded.keys() | self.unread])
        names = {fga_ids.namespace_object(each): name for read in self.recorded.values() for name, each in read.items()}
        for edge in judged.unexplained:
            if (name := names.get(edge.object)) is not None and (edge.user, name) not in judged.placed:
                self._alarm("relation_changed", edge, done="kept")

    async def _stands(self, warehouse: str, namespace: str, uuid_read: str) -> bool:
        """Whether the namespace of that name is still the one the index had. It was read before the rows were held."""
        try:
            return await self.resolver.namespace_uuid_now(namespace.split(CATALOG_DELIMITER)) == uuid_read
        except (LanceNamespaceError, OSError, ValueError, RuntimeError) as exc:
            self._unread(warehouse, exc)
            return False

    async def _unlinked(self, place: str, namespaces: dict[str, str]) -> set[str]:
        """What lies in a locked namespace without the `parent` edge through which the lock reaches it."""
        inside: dict[str, set[str]] = {name: set() for name in namespaces if name == place or name.startswith(place + CATALOG_DELIMITER)}
        for name in inside.keys() - {place}:
            if (beside := inside.get(name.rpartition(CATALOG_DELIMITER)[0])) is not None:
                beside.add(fga_ids.namespace_object(namespaces[name]))
        async with self.database.reading() as session:
            for table in await table_rows.standing_beneath(session, place):
                if (beside := inside.get(CATALOG_DELIMITER.join(table.segments[:-1]))) is not None:
                    beside.add(fga_ids.table_object(table.uuid))
        for name, children in inside.items():
            for kind in ("table", "namespace"):
                async for link in fga_reads.every_tuple(self.client, user=fga_ids.namespace_object(namespaces[name]), obj=f"{kind}:"):
                    children.discard(link.object)
        return {obj for children in inside.values() for obj in children}

    async def _link(self, warehouse: str, objects: list[str]) -> None:
        """Write the lost link of each of `objects`, in transactions of their own."""
        if not objects:
            return
        context = AuthzContext(client=self.client, settings=self.settings, token=None)
        root = self.standing[warehouse].root_uri

        def _linked(obj: str, container: str) -> None:
            self._alarm("relation_changed", ClientTuple(user=container, relation="parent", object=obj), done="written")

        try:
            answer = await rebuild_links(context, objects, resolver=self.resolver, database=self.database, for_a_lock_at=root, linked=_linked)
        except (LanceNamespaceError, OSError, ValueError, RuntimeError) as exc:
            if isinstance(exc, ServiceUnavailableError | ConcurrentModificationError) and not isinstance(exc, StoreCredentialUnavailableError):
                raise
            self._unread(warehouse, exc)
            return
        for obj, reason in answer.refused.items():
            log.error("lock_repair_link_not_written", extra={"object": obj, "reason": reason})

    async def undefined(self, lock: str) -> None:
        """End a lock that has no definition where it lies nowhere. Where it lies somewhere, keep it and take its clearances."""
        async with self.database.writing() as session, waiting_at_most(session, what="a lock without a definition"):
            held = [tup async for tup in fga_reads.every_tuple(self.client, obj=lock)]
            for owner in sorted({tup.user for tup in held if tup.relation == "project"}):
                # A define writes its tuples before its row, and holds this while it does.
                await _hold(session, owner.partition(":")[2])
            # Compared as text, since whoever wrote the lock past the doors may have given it an id that is no uuid.
            if (await session.exec(select(LabelDefinitionRow.id).where(cast(LabelDefinitionRow.id, Text) == lock.partition(":")[2]))).first() is not None:
                return
            # A gate that came since the parts were listed, or one of a project that is being deleted.
            if await project_gates.is_a_gate(session, lock):
                return
            edges = await _edges_of(self.client, lock)
            if not edges:
                # A delete that stopped before its last step leaves this, so it is no alarm.
                await fga_writes.delete_tuples(self.client, held, actor=locks.THE_CLOCK, origin="lock_repair")  # noqa: TID251
                return
            for tup in held:
                if tup.relation in _CAUSE_OF:
                    await self._delete(tup)
        for edge in edges:
            self._alarm("relation_changed", edge, done="kept")


async def _hold(session: AsyncSession, project: str) -> bool:
    """Hold the project's locks. False where there is no such project, or it is being deleted."""
    try:
        await locks.hold_project(session, project)
    except ProjectNotFoundError:
        return False
    return True


async def _edges_of(client: OpenFgaClient, lock: str) -> list[fga_reads.StoredTuple]:
    return [tup for kind in ("table", "namespace", "warehouse") async for tup in fga_reads.every_tuple(client, user=lock, obj=f"{kind}:")]


async def _ended_tables(session: AsyncSession, objects: Collection[str]) -> set[str]:
    """Those of `objects` that were tables of the catalog and have ended.

    A table's places go with its row, before its relations do, and a request that stops in between leaves those.
    """
    uuids = {each: obj for obj in objects if obj.startswith("table:") and (each := minted_uuid(obj)) is not None}
    if not uuids:
        return set()
    standing = await recorded_tables.of_uuids(session, uuids)
    seen = await provenance.seen(session, [uuid.UUID(each) for each in uuids])
    return {obj for each, obj in uuids.items() if each not in standing and uuid.UUID(each) in seen}


async def tick(ctx: Tick) -> LockRepairTick:
    """Count what waits for somebody, then judge every project once.

    The count comes first, so that an OpenFGA that does not answer does not hide it. It is this timer's, because no
    read-only window holds it.

    Raises:
        ServiceUnavailableError: OpenFGA or the database did not answer. What was mended before that stands.
        Exception: What failed first in judging one project or another part. The others are judged.
    """
    forget_measured()
    async with app_wire(ctx.request, "database", Database).reading() as session:
        _measured.append(await locks.measure(session, older_than=lock_steps.STOPPED_AFTER))
    if (repair := await _judge(ctx, _Left())) is None:
        return LockRepairTick()
    if repair.failed:
        raise next(iter(repair.failed.values()))
    return repair.found


async def _judge(ctx: Tick, left: _Left, *, reads_at_most: float | None = None) -> _Repair | None:
    """Judge each part in `left`, or every part where none is listed yet, and take out what is done.

    `None` without authorization, where no lock refuses anything.

    Raises:
        ServiceUnavailableError: OpenFGA or the database did not answer. What was mended before that stands.
    """
    if (client := await get_fga_client(ctx.request)) is None:
        left.parts = []
        return None
    repair = _Repair(
        client=client,
        database=app_wire(ctx.request, "database", Database),
        resolver=Resolver(ctx.request, ctx.settings),
        settings=ctx.settings,
        threads=app_wire(ctx.request, "lock_reads", ThreadSet),
        told=left.told,
        reads_at_most=reads_at_most,
    )
    if left.parts is None:
        left.parts = await repair.parts()
    await repair.read_what_holds_places(left.parts)
    for what in tuple(left.parts):
        await repair.apart(what)
        if what not in repair.failed and what not in {fga_ids.project_object(repair.standing[one].project) for one in repair.unread}:
            left.parts.remove(what)
    return repair


async def before_serving(ctx: Tick) -> Work:
    """Judge what can be judged in the time a start has, and answer the work that judges the rest.

    The pod serves without the rest, whatever keeps it: a bucket that is away, a project that is busy or that fails, or an
    estate too large for the time. Waiting for it would keep every pod from serving the others. It counts nothing, since a
    pod that runs no timer would report the count for as long as it lives.

    Raises:
        ServiceUnavailableError: OpenFGA or the database did not answer, so no lock is known to stand.
    """
    left = _Left()
    first = asyncio.create_task(_judge(ctx, left, reads_at_most=_START_READS_SECONDS))
    # It goes on past the time, in what the caller starts: what it is at would otherwise begin again.
    await asyncio.wait({first}, timeout=_START_SECONDS)
    if first.done():
        first.result()
    if left.parts != []:
        log.error("locks_left_by_the_start", extra={"left": "everything" if left.parts is None else list(left.parts)})
    return partial(_until_judged, ctx, left, first)


async def _until_judged(started: Tick, left: _Left, first: Awaitable[object]) -> None:
    """Judge what the start left again and again, until nothing is left."""
    if left.parts == []:
        return
    judging = first
    while True:
        try:
            await judging
        except Exception as exc:  # noqa: BLE001 — a failure would end the process, and the next round asks again
            log.warning("locks_left_not_judged", extra={"error": said(exc)})
        if left.parts == []:
            log.warning("locks_left_by_the_start_judged")
            return
        await asyncio.sleep(_RETRY_SECONDS)
        judging = _judge(Tick(started.app, started.settings), left)


async def report_sources_by_hand(database: Database, sources: Mapping[str, Collection[str]]) -> None:
    """Raise the alarm for each `source` relation on a table that is no clone, which the repair never reads, and keep it.

    `sources` is what the store holds, by table. Such a relation refuses people and lets nobody in.

    Raises:
        ServiceUnavailableError: The database did not answer.
    """
    for edge in await source_edges.on_no_clone(database, sources):
        lock_alarms.raise_alarm("relation_changed", edge, done="kept")

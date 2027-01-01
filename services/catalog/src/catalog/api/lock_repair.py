"""Bring what OpenFGA holds about locks back to what their rows say, and count each difference as an alarm.

A project is judged in one transaction that holds its row and its locks' rows, and OpenFGA is read inside it, so no door is
half way through a change of them. A row that owes a step is left to the step. A `lock` edge without a row is kept: after a
restore of the database it may be the last trace of a lock.

What is deleted follows from the rows and OpenFGA alone. What a bucket answers leads to writes only, so one that cannot be
read leaves its own places as they are and the others are mended.
"""

import asyncio
import logging
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Mapping
from time import monotonic
from typing import Final

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from lance_namespace import ConcurrentModificationError, LanceNamespaceError, ServiceUnavailableError
from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple
from opentelemetry import metrics
from pydantic import BaseModel, ConfigDict, Field, SkipValidation
from sqlalchemy import Text, and_, cast, func, not_, or_
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from tenacity import retry, retry_if_exception_type, stop_after_attempt, stop_after_delay, wait_fixed

from catalog.api import lock_alarms, lock_steps
from catalog.api.authz.context import AuthzContext
from catalog.api.authz.link_repair import rebuild_links
from catalog.api.dependencies import Resolver, app_wire, get_fga_client
from catalog.api.lock_alarms import Cause
from catalog.api.ticks import Tick
from catalog.core.config import Settings
from catalog.core.not_found import ProjectNotFoundError
from catalog.core.rows import LabelDefinitionRow, LockHolderRow, LockPlaceRow
from catalog.services import locks, source_edges, table_rows
from catalog.services.grant_reconcile import minted_uuid
from catalog.services.row_locks import waiting_at_most
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_reads, fga_resilience, fga_writes
from lakehouse.lancekit.lance_session import fresh_session
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.process.log_handler import said
from lakehouse.records import namespace_index, project_records, warehouse_records
from lakehouse.records.base_registry import BaseEntryRow, BaseRole
from lakehouse.records.governed_objects import GovernedObjectRow


log = logging.getLogger(__name__)

__all__ = ["LockRepairTick", "before_serving", "create_series", "forget_measured", "report_sources_by_hand", "tick", "until_read"]

#: How long a relation changed past the doors may stand.
PERIOD_SECONDS: Final = 300.0
#: How long a starting pod waits before it tries a busy project again. Each try waits for the project itself too.
_BUSY_RETRY_SECONDS: Final = 1.0
#: How long it tries. One that is busy for longer is left to the timer, or a change that hangs would keep every pod from starting.
_BUSY_AT_MOST_SECONDS: Final = 60.0
#: How soon a bucket that a starting pod could not read is read again. Until then a lock lost in it refuses nobody.
_UNREAD_RETRY_SECONDS: Final = 30.0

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


_create_gauges(_meter)


def create_series() -> None:
    """Export every counter at 0, or an alert on the increase would miss the first one."""
    lock_alarms.create_series()
    _buckets_unread.add(0)


def forget_measured() -> None:
    """Stop reporting what this replica counted, for when another replica ran the window."""
    _measured.clear()


class LockRepairTick(BaseModel):
    """What one repair found, and the warehouses whose bucket it could not read."""

    alarms: Counter[Cause] = Field(default_factory=Counter)
    unread: set[str] = Field(default_factory=set)


class _Warehouse(BaseModel):
    """A warehouse whose bucket was read: its root, and the uuid of each namespace its index records, by name."""

    root: str
    namespaces: dict[str, str]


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


# A few tries, since a starting pod serves without what it could not read.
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
    #: By id, without those whose bucket could not be read.
    warehouses: dict[str, _Warehouse] = Field(default_factory=dict)
    found: LockRepairTick = Field(default_factory=LockRepairTick)
    #: Why something could not be judged, by its name.
    failed: dict[str, SkipValidation[Exception]] = Field(default_factory=dict)

    @property
    def busy(self) -> dict[str, Exception]:
        """What another change held for longer than the wait, which as a rule ends by itself."""
        return {what: failure for what, failure in self.failed.items() if isinstance(failure, ConcurrentModificationError)}

    async def apart(self, judged: Awaitable[None], *, what: str) -> None:
        """Await what judges one project or another part of the estate, and keep its failure from the parts after it.

        Raises:
            ServiceUnavailableError: OpenFGA or the database did not answer, which the other parts would meet too.
        """
        try:
            await judged
        except ConcurrentModificationError as exc:
            log.warning("lock_repair_project_busy", extra={"judged": what})
            self.failed[what] = exc
        except Exception as exc:
            if isinstance(exc, ServiceUnavailableError) and not fga_resilience.is_refusal(exc):
                raise
            log.error("lock_repair_part_failed", extra={"judged": what, "error": said(exc)})
            self.failed[what] = exc

    def _alarm(self, cause: Cause, tup: ClientTuple, *, done: str) -> None:
        # At once, since a later read of the same repair may fail.
        lock_alarms.raise_alarm(cause, tup, done=done)
        self.found.alarms[cause] += 1

    def _unread(self, warehouse: str, exc: Exception) -> None:
        log.error("lock_repair_bucket_unread", extra={"warehouse": warehouse, "error": said(exc)})
        _buckets_unread.add(1)
        self.found.unread.add(warehouse)

    async def _write(self, tup: ClientTuple) -> None:
        await fga_writes.write_tuples(self.client, [tup], actor=locks.THE_CLOCK, origin="lock_repair")  # noqa: TID251
        self._alarm("relation_changed", tup, done="written")

    async def _delete(self, tup: ClientTuple) -> None:
        await fga_writes.delete_tuples(self.client, [tup], actor=locks.THE_CLOCK, origin="lock_repair")  # noqa: TID251
        self._alarm(_CAUSE_OF.get(tup.relation, "relation_changed"), tup, done="deleted")

    async def clones(self) -> None:
        """Write each lost edge over which a lock on a table holds for its clones.

        Raises:
            ServiceUnavailableError: OpenFGA or the database did not answer.
        """
        await source_edges.mend(self.client, self.database, actor=locks.THE_CLOCK, changed=lambda tup, done: self._alarm("relation_changed", tup, done=done))

    async def read_warehouses(self, *, only: Collection[str] | None = None) -> None:
        """Read which namespaces stand in each warehouse that holds a locked one, or in those of them that `only` names."""
        async with self.database.reading() as session:
            holding = set((await session.exec(select(LockPlaceRow.warehouse).where(col(LockPlaceRow.namespace).is_not(None)))).all())
            if only is not None:
                holding.intersection_update(only)
            roots = {one.id: one.root_uri for one in await warehouse_records.standing_warehouses(session) if one.id in holding}
        for warehouse, root in roots.items():
            await self._read(warehouse, root)

    async def _read(self, warehouse: str, root: str) -> None:
        try:
            recorded = await run_in_threadpool(_recorded, root, self.settings)
        except (OSError, ValueError, RuntimeError) as exc:
            self._unread(warehouse, exc)
            return
        self.warehouses[warehouse] = _Warehouse(root=root, namespaces={name: each for each, name in recorded.by_uuid.items()})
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
        await self._report(project, judged)
        # With the locks free again: this reads everything beneath a place, and each link is judged on its own before it is written.
        unlinked: dict[str, set[str]] = {}
        for warehouse, place in judged.locked:
            if (read := self.warehouses.get(warehouse)) is not None:
                unlinked.setdefault(warehouse, set()).update(await self._unlinked(place, read.namespaces))
        for warehouse, objects in unlinked.items():
            await self._link(warehouse, sorted(objects))

    async def _judge(self, session: AsyncSession, project: str) -> _Judged:
        """Mend the project's own relations."""
        defined = select(LabelDefinitionRow.id).where(col(LabelDefinitionRow.project) == project, col(LabelDefinitionRow.locked))
        definitions = (await session.exec(defined)).all()
        holders = (await session.exec(select(LockHolderRow).where(col(LockHolderRow.project) == project).with_for_update())).all()
        places = (await session.exec(select(LockPlaceRow).where(col(LockPlaceRow.project) == project).with_for_update())).all()
        held = [tup async for tup in fga_reads.every_tuple(self.client, obj=fga_ids.project_object(project), relation="lock_manager")]
        await self._mend([], [row for row in holders if row.definition is None], held)
        unexplained: list[ClientTuple] = []
        for definition in definitions:
            held = [tup async for tup in fga_reads.every_tuple(self.client, obj=locks.lock_object(definition))]
            await self._mend(locks.switch_tuples(project, definition), [row for row in holders if row.definition == definition], held)
            unexplained += await self._mend_edges(session, definition, [row for row in places if row.definition == definition])
        return _Judged(
            locked={(row.warehouse, row.namespace) for row in places if row.state == "locked" and row.namespace is not None},
            placed={(locks.lock_object(row.definition), row.namespace) for row in places if row.namespace is not None},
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
                if row.state == "locked" and _key(edge) not in held and await _keeps_its_relations(session, edge.object):
                    await self._write(edge)
            read = self.warehouses.get(row.warehouse)
            if row.namespace is not None and read is not None and (standing := read.namespaces.get(row.namespace)) is not None:
                [by_index] = locks.edges(row, namespaces=[standing])
                accounted.add(_key(by_index))
                lacking = row.state == "locked" and _key(by_index) not in held
                if lacking and await self._stands(row.warehouse, row.namespace, standing):
                    await self._write(by_index)
        unexplained: list[ClientTuple] = []
        for user, relation, obj in sorted(held - accounted):
            edge = ClientTuple(user=user, relation=relation, object=obj)
            if obj.startswith("namespace:") and minted_uuid(obj) is not None:
                unexplained.append(edge)
            else:
                self._alarm("relation_changed", edge, done="kept")
        return unexplained

    async def _report(self, project: str, judged: _Judged) -> None:
        """Report each unexplained edge, unless the namespace has the name of a place or a name that could not be read."""
        if not judged.unexplained:
            return
        async with self.database.reading() as session:
            # A lock may have been written past the doors where the project has no place, so these were not read yet.
            others = [one for one in await warehouse_records.standing_warehouses(session) if one.project == project and one.id not in self.warehouses]
        for one in others:
            if one.id not in self.found.unread:
                await self._read(one.id, one.root_uri)
        names = {fga_ids.namespace_object(each): name for read in self.warehouses.values() for name, each in read.namespaces.items()}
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
        root = self.warehouses[warehouse].root
        try:
            answer = await rebuild_links(context, objects, resolver=self.resolver, database=self.database, for_a_lock_at=root)
        except ServiceUnavailableError, ConcurrentModificationError:
            raise
        except (LanceNamespaceError, OSError, ValueError, RuntimeError) as exc:
            self._unread(warehouse, exc)
            return
        for obj, edges in answer.written.items():
            self._alarm("relation_changed", ClientTuple(user=edges[0].split(" ")[0], relation="parent", object=obj), done="written")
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


async def _keeps_its_relations(session: AsyncSession, obj: str) -> bool:
    """Whether the object's relations stay for now, which holds until the transaction ends.

    What ends an object marks its row first, deletes its relations next, and nobody deletes one that is written after that.
    """
    ending = or_(
        col(GovernedObjectRow.released_at).is_not(None),
        func.coalesce(col(GovernedObjectRow.owed_step), "").in_(("release", "deregister")),
        and_(col(GovernedObjectRow.residue), func.coalesce(col(GovernedObjectRow.owed_step), "") == "drop"),
    )
    row = select(GovernedObjectRow.object_uuid).where(col(GovernedObjectRow.object_uuid) == uuid.UUID(obj.partition(":")[2]), not_(ending))
    # `FOR SHARE`, for which the mark waits, as it would not for a key share.
    return (await session.exec(row.with_for_update(read=True))).first() is not None


async def _edges_of(client: OpenFgaClient, lock: str) -> list[fga_reads.StoredTuple]:
    return [tup for kind in ("table", "namespace", "warehouse") async for tup in fga_reads.every_tuple(client, user=lock, obj=f"{kind}:")]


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
    if (repair := await _judge_every_project(ctx)) is None:
        return LockRepairTick()
    if repair.failed:
        raise next(iter(repair.failed.values()))
    return repair.found


async def _begin(ctx: Tick) -> _Repair | None:
    if (client := await get_fga_client(ctx.request)) is None:
        return None
    database = app_wire(ctx.request, "database", Database)
    return _Repair(client=client, database=database, resolver=Resolver(ctx.request, ctx.settings), settings=ctx.settings)


async def _judge_every_project(ctx: Tick) -> _Repair | None:
    """Judge every project once. `None` without authorization, where no lock refuses anything.

    Raises:
        ServiceUnavailableError: OpenFGA or the database did not answer. What was mended before that stands.
    """
    if (repair := await _begin(ctx)) is None:
        return None
    await repair.apart(repair.clones(), what="the clones")
    await repair.read_warehouses()
    async with repair.database.reading() as session:
        projects = [one.id for one in await project_records.standing_projects(session)]
        defined = {locks.lock_object(each) for each in (await session.exec(select(LabelDefinitionRow.id).where(col(LabelDefinitionRow.locked)))).all()}
    for project in projects:
        await repair.apart(repair.project(project), what=fga_ids.project_object(project))
    # A lock that refuses and that the database does not know.
    async for tup in fga_reads.every_tuple(repair.client, user=fga_ids.USER_WILDCARD, obj="lock:"):
        if tup.object not in defined:
            await repair.apart(repair.undefined(tup.object), what=tup.object)
    return repair


async def before_serving(ctx: Tick) -> set[str]:
    """Judge every project, and again for a while where one is busy: pods that start together judge the same ones.

    Answers the warehouses whose bucket did not answer, for `until_read`. The pod serves without them, since a bucket that is
    away for good would otherwise keep every other one from being served.

    What fails for a reason of its own, or is busy for too long, is logged and not waited for: no pod would start until
    somebody had seen to it, and the timer's repairs go on failing. It counts nothing, since a pod that runs no timer would
    report the count for as long as it lives.

    Raises:
        ServiceUnavailableError: OpenFGA or the database did not answer, so no lock is known to stand.
    """
    last_try = monotonic() + _BUSY_AT_MOST_SECONDS - _BUSY_RETRY_SECONDS
    while (repair := await _judge_every_project(ctx)) is not None:
        if not repair.busy:
            return repair.found.unread
        if monotonic() > last_try:
            for what, failure in repair.busy.items():
                log.error("lock_repair_part_failed", extra={"judged": what, "error": said(failure)})
            return repair.found.unread
        await asyncio.sleep(_BUSY_RETRY_SECONDS)
    return set()


async def report_sources_by_hand(database: Database, sources: Mapping[str, Collection[str]]) -> None:
    """Raise the alarm for each `source` relation on a table that is no clone, which the repair never reads, and keep it.

    `sources` is what the store holds, by table. Such a relation refuses people and lets nobody in.

    Raises:
        ServiceUnavailableError: The database did not answer.
    """
    async with database.reading() as session:
        derived = select(BaseEntryRow.location).where(col(BaseEntryRow.role) == BaseRole.DERIVED_FROM)
        clones = (await session.exec(select(GovernedObjectRow.object_uuid).where(col(GovernedObjectRow.claimed_path).in_(derived)))).all()
    for table in sources.keys() - {fga_ids.table_object(str(clone)) for clone in clones}:
        for source in sources[table]:
            edge = ClientTuple(user=source, relation="source", object=table)
            try:
                stays = await source_edges.has_to_stay(database, edge)
            except ConcurrentModificationError:
                # One of the two is at a step, such as the clone's registration. The next caller judges it.
                continue
            if not stays:
                lock_alarms.raise_alarm("relation_changed", edge, done="kept")


async def until_read(app: FastAPI, settings: Settings, unread: set[str]) -> None:
    """Judge the projects with a locked namespace in the `unread` warehouses, again and again until each bucket has answered."""
    while unread:
        await asyncio.sleep(_UNREAD_RETRY_SECONDS)
        try:
            unread = await _judge_what_was_unread(Tick(app, settings), unread)
        except Exception as exc:  # noqa: BLE001 — a failure would end the process, and the next round asks again
            log.warning("lock_repair_unread_not_judged", extra={"warehouses": sorted(unread), "error": said(exc)})


async def _judge_what_was_unread(ctx: Tick, unread: set[str]) -> set[str]:
    """Judge them once. Answers the warehouses that have to be judged again."""
    if (repair := await _begin(ctx)) is None:
        return set()
    await repair.read_warehouses(only=unread)
    async with repair.database.reading() as session:
        projects = (await session.exec(select(LockPlaceRow.project).where(col(LockPlaceRow.warehouse).in_(unread)).distinct())).all()
    for project in projects:
        await repair.apart(repair.project(project), what=fga_ids.project_object(project))
    return unread if repair.busy else repair.found.unread

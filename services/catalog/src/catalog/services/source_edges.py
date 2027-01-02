"""The `source` edges between a shallow clone and the tables whose files it reads, by which a lock on a table holds for its clones.

The edges that should stand follow from the base records alone. Every table that a clone's record names is reachable from the
clone. An edge to one of them is left out where another of them, which reads it too, leads to it.

A record is kept when its location is used again, so it can name a table that the clone there does not read. Such an edge
locks more than it must, and no lock is missed.
"""

import logging
import uuid
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Mapping
from collections.abc import Set as AbstractSet
from contextlib import asynccontextmanager
from functools import partial
from itertools import batched, pairwise
from typing import Final, Literal, cast

from lance_namespace import ConcurrentModificationError
from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple
from pydantic import BaseModel, ConfigDict
from sqlalchemy import ColumnElement, Text, Uuid, and_, any_, exists, false, func, literal, not_, or_, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import SelectOfScalar

from catalog.core.identifiers import warehouse_of
from catalog.core.rows import LockPlaceRow, ProvenanceTableRow
from catalog.core.waves import in_waves
from catalog.services.grant_reconcile import minted_uuid
from catalog.services.row_locks import hold_key, share_keys, waiting_at_most
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_reads, fga_writes
from lakehouse.governed.fga_writes import TupleOrigin
from lakehouse.lancekit.base_refs import decoded_path
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records import table_rows
from lakehouse.records.base_registry import BaseEntryRow, BaseRole
from lakehouse.records.governed_objects import GovernedObjectRow, hold_standing
from lakehouse.records.project_records import ProjectRow
from lakehouse.records.table_rows import TableRow
from lakehouse.records.warehouse_records import WarehouseRow


log = logging.getLogger(__name__)

__all__ = [
    "LONGEST_CHAIN",
    "READS",
    "delete_unaccounted",
    "every_reader",
    "go_around",
    "has_to_stay",
    "hold_direct_readers",
    "hold_relations",
    "mend",
    "name_what_it_reads",
    "on_no_clone",
    "projects_with_a_lock",
    "reads_a_moving_table",
    "recorded_readers",
    "recorded_sources",
    "refuse_while_one_ends",
    "stand",
    "table_at",
    "tables_out_of_reach",
]

#: The most edges a check may follow one after another. OpenFGA ends a check that takes more than 25 steps with an error,
#: and each edge takes some of them.
LONGEST_CHAIN: Final = 8
#: What a registration's owed step holds the uuids of the tables it reads under, until its record names them.
READS: Final = "reads"
#: How many clones' stored edges are read at a time.
_READS_AT_ONCE: Final = 10
#: How many clones are mended in one transaction. Registrations of clones and ends of tables wait for it.
_MENDED_AT_ONCE: Final = 100
#: The name of the lock that whoever judges and writes edges holds.
_THE_EDGES: Final = "sjobod.source-edges"
#: What `waiting_at_most` names when that lock is held too long.
_WHAT_IS_HELD: Final = "the edges of the shallow clones"

#: Tables by their objects. They are compared as OpenFGA does, as text: another spelling of a uuid is another object there.
type _Reads = Mapping[str, set[str]]
#: Where a clone lies, and the paths at one of which a table lies that it reads.
type _Base = tuple[str, list[str]]
type _AtPlaces = Mapping[str | None, GovernedObjectRow]
type _Changed = Callable[[ClientTuple, Literal["written", "kept"]], None]
#: The query for those of some tables on which an edge may be written.
type _Judge = Callable[[Collection[str]], SelectOfScalar[uuid.UUID]]


class _Clones(BaseModel):
    """What the clones of the estate read, by the tables' objects in OpenFGA."""

    model_config = ConfigDict(frozen=True)

    #: The name of each table that is a clone or is read by one.
    names: dict[str, str]
    #: Every table that a clone's record names, whether the clone still reads it or not.
    recorded: dict[str, set[str]]
    #: The edges that should stand, a clone after every clone it reads.
    edges: dict[str, set[str]]
    #: The clones with a longer way than `LONGEST_CHAIN`, which get no edge. A ring has no longest way.
    too_long: set[str]
    #: The tables that are being registered. Their edges are written before their record names the sources.
    registering: set[str]
    #: The bases at which no table is. A lock lies on a table, so none can lie there.
    without_a_table: int


def _object(row: GovernedObjectRow) -> str:
    return fga_ids.table_object(str(row.object_uuid))


def _reached(starts: Collection[str], reads: _Reads) -> set[str]:
    """Every table that the edges lead to from `starts`."""
    found: set[str] = set()
    ahead = list(starts)
    while ahead:
        table = ahead.pop()
        if table in reads:
            fresh = reads[table] - found
            found.update(fresh)
            ahead.extend(fresh)
    return found


def _at_one_of(places: Collection[str]) -> ColumnElement[bool]:
    """A table lies at exactly one of `places`."""
    # One array, since a statement carries at most 65,535 parameters.
    return col(GovernedObjectRow.claimed_path) == any_(literal(list(places), ARRAY(Text)))


def _is_one_of(tables: Collection[uuid.UUID]) -> ColumnElement[bool]:
    return col(GovernedObjectRow.object_uuid) == any_(literal(list(tables), ARRAY(Uuid)))


def _at_or_above_source(path: str, source_table: str | None) -> list[str]:
    """The paths at one of which the table lies that a clone's base entry names."""
    return table_rows.prefixes(decoded_path(source_table or path))


def _named_by(bases: Collection[_Base], tables: _AtPlaces) -> tuple[dict[str, set[str]], int]:
    """What each clone among `tables` reads by its `bases`, and the number of bases at which no table is."""
    recorded: dict[str, set[str]] = {}
    without_a_table = 0
    for location, at_or_above in bases:
        clone = tables.get(location)
        # A released table gives nobody anything and does not come back, and its edges went with its grants.
        if clone is None or clone.released_at is not None:
            continue
        # A branch lies beneath its table. Claimed places never overlap, so there is one table at most.
        source = next((tables[path] for path in at_or_above if path in tables), None)
        if source is None:
            without_a_table += 1
        elif source is not clone:
            recorded.setdefault(_object(clone), set()).add(_object(source))
    return recorded, without_a_table


async def _clones(session: AsyncSession, *, arriving: str | None = None, reads: Collection[str] = ()) -> _Clones:
    """The clones of every base record, and the table `arriving`, whose record may not yet name the tables it `reads`.

    It costs by the clones of the estate, and the event loop waits for it. `recorded_sources` answers for a few tables.
    """
    derived = select(BaseEntryRow.location, BaseEntryRow.path, BaseEntryRow.source_table).where(col(BaseEntryRow.role) == BaseRole.DERIVED_FROM)
    bases = [(location, _at_or_above_source(path, source)) for location, path, source in (await session.exec(derived)).all()]
    wanted = _at_one_of({location for location, _ in bases}.union(*(at_or_above for _, at_or_above in bases)))
    sources_of_arriving = {uuid.UUID(each) for each in reads}
    if arriving is not None:
        wanted = or_(wanted, _is_one_of({uuid.UUID(arriving), *sources_of_arriving}))
    tables = {row.claimed_path: row for row in (await session.exec(select(GovernedObjectRow).where(wanted))).all()}

    recorded, without_a_table = _named_by(bases, tables)
    if named := {_object(row) for row in tables.values() if row.object_uuid in sources_of_arriving}:
        recorded.setdefault(fga_ids.table_object(str(arriving)), set()).update(named)

    levels = [set(recorded)]
    for _ in range(LONGEST_CHAIN):
        levels.append({clone for clone in levels[-1] if recorded[clone] & levels[-1]})
    # A dropped or unfinished table can lose its edges with its end, and a way through it then leads nowhere.
    lasting = {_object(row) for row in tables.values() if row.dropped_at is None and row.owed_step is None}
    edges: dict[str, set[str]] = {}
    ways: dict[str, set[str]] = {}
    for shorter, longer in pairwise(levels):
        for clone in shorter - longer:
            sources = recorded[clone]
            edges[clone] = sources - _reached(sources, ways)
            if clone in lasting:
                ways[clone] = edges[clone]
    return _Clones(
        names={_object(row): row.name or "" for row in tables.values()},
        recorded=recorded,
        edges=edges,
        too_long=levels[-1],
        registering={_object(row) for row in tables.values() if row.owed_step == "register"},
        without_a_table=without_a_table,
    )


async def tables_out_of_reach(session: AsyncSession, projects: Collection[str]) -> dict[str, str]:
    """By project, a table in a chain of clones that is too long for a lock to follow. A project without one is left out.

    It is one whose end shortens the chain, where the project has such a one.
    """
    clones = await _clones(session)
    if not clones.too_long:
        return {}
    project_of = await _project_of(session, projects)
    chained = clones.too_long | _reached(clones.too_long, clones.recorded)
    found: dict[str, str] = {}
    for _, name in sorted((table not in clones.too_long, clones.names[table]) for table in chained):
        if (project := project_of.get(warehouse_of(name))) is not None:
            found.setdefault(project, name)
    return found


async def refuse_while_one_ends(session: AsyncSession, project: str) -> None:
    """Refuse a new lock or a gate while the catalog deletes the relations of a table of the project.

    A clone no longer reaches a lock through that table, and is handed those that lie on it only as the table's row ends. What the
    table itself reads, in this project or another, its clones reach by then over edges of their own (`go_around`).

    Raises:
        ConcurrentModificationError: There is such a table.
    """
    named = func.coalesce(col(GovernedObjectRow.name), col(GovernedObjectRow.dropped_as))
    ending = (
        select(GovernedObjectRow.object_uuid)
        .join(WarehouseRow, func.split_part(named, CATALOG_DELIMITER, 1) == col(WarehouseRow.id))
        .where(
            col(WarehouseRow.project) == project,
            col(GovernedObjectRow.owed_detail).contains({table_rows.REVOKING: True}),
        )
    )
    if (await session.exec(ending.limit(1))).first() is not None:
        raise ConcurrentModificationError(
            f"a table of project {project!r} is being ended, and a clone of it could be missed; retry in a minute. Where a catalog pod was "
            "stopped meanwhile it can take 15 minutes, and where the table is in the trash until the next release or delete ends it"
        )


async def projects_with_a_lock(session: AsyncSession) -> set[str]:
    """The projects that wait for their locks, and those that own a warehouse in which a lock lies, maybe one of another project."""
    places = select(WarehouseRow.project).join(LockPlaceRow, col(LockPlaceRow.warehouse) == col(WarehouseRow.id)).distinct()
    waiting = select(ProjectRow.id).where(col(ProjectRow.gate_shut))
    return {*(await session.exec(places)).all(), *(await session.exec(waiting)).all()}


async def _project_of(session: AsyncSession, projects: Collection[str]) -> dict[str, str]:
    """The project of each warehouse that one of `projects` owns."""
    owned = (await session.exec(select(WarehouseRow).where(col(WarehouseRow.project).in_(projects)))).all()
    return {warehouse.id: warehouse.project for warehouse in owned}


async def _in_a_record(session: AsyncSession, location: str) -> bool:
    """Whether a clone's record is kept for `location`, or names a table there as one it reads."""
    place = table_rows.claimed_path(location)
    source = func.coalesce(col(BaseEntryRow.source_table), col(BaseEntryRow.path))
    # A record may spell its source with escapes, which SQL does not decode.
    near = or_(col(BaseEntryRow.location) == place, source == place, table_rows.beneath(source, place), func.strpos(source, "%") > 0)
    found = (await session.exec(select(BaseEntryRow.location, source).where(col(BaseEntryRow.role) == BaseRole.DERIVED_FROM, near))).all()
    return any(place in (at, *table_rows.prefixes(decoded_path(read))) for at, read in found)


async def stand(session: AsyncSession, client: OpenFgaClient | None, table_uuid: str, *, location: str, reads: Collection[str], actor: str) -> None:
    """Write the edges that the registration of a table calls for, in the transaction that writes its row or its record.

    They are the table's own, to the tables `reads` and to those its record names, and the ones of each clone whose record names
    the table's `location`. Without an OpenFGA client this does nothing.

    The transaction keeps others from claiming `location`, and one that writes a record first waits for the claims of the places
    it names (`catalog.services.table_rows.hold_off_claims`). So a table that reads nothing and is in no record needs no edge: a
    record written later sees its row.

    Raises:
        ConcurrentModificationError: A chain of clones would be too long for a lock to follow, and nothing was written. Or
            another request held the edges past the wait.
        ServiceUnavailableError: OpenFGA did not answer. Some edges may be written.
    """
    if client is None or not (reads or await _in_a_record(session, location)):
        return
    table = fga_ids.table_object(table_uuid)
    async with _alone_with_the_edges(session):
        clones = await _clones(session, arriving=table_uuid, reads=reads)
        if table in clones.too_long | _reached(clones.too_long, clones.recorded):
            raise ConcurrentModificationError(
                f"with this table a chain of shallow clones would be longer than {LONGEST_CHAIN}, or lead back to itself, so a lock could "
                "miss a clone; end a clone of the chain first"
            )
        for clone, edges in clones.edges.items():
            if clone == table or table in clones.recorded[clone]:
                await _lay(session, client, clone, edges=edges, actor=actor)


async def name_what_it_reads(session: AsyncSession, table_uuid: str, *, reads: Collection[str]) -> None:
    """Keep what a table that is being registered `reads` on its row, and let none of it end before the transaction does.

    A table that ends finds the clone by it until the clone's record names its sources.
    """
    if not reads:
        return
    for source in sorted(reads):
        await hold_standing(session, uuid.UUID(source))
    registering = (col(GovernedObjectRow.object_uuid) == uuid.UUID(table_uuid), col(GovernedObjectRow.owed_step) == "register")
    await session.exec(update(GovernedObjectRow).where(*registering).values(owed_detail={READS: sorted(reads)}))


async def recorded_sources(session: AsyncSession, tables: Collection[uuid.UUID]) -> dict[uuid.UUID, set[uuid.UUID]]:
    """Every table whose files each of `tables` reads, at any distance, by the records and by what its registration named.

    One statement for the tables and one for each link of the longest chain, however many tables are asked about.
    """
    with_bases = select(GovernedObjectRow, GovernedObjectRow.owed_detail, BaseEntryRow.path, BaseEntryRow.source_table).outerjoin(
        BaseEntryRow, and_(col(BaseEntryRow.location) == col(GovernedObjectRow.claimed_path), col(BaseEntryRow.role) == BaseRole.DERIVED_FROM)
    )
    at_places: dict[str | None, GovernedObjectRow] = {}
    bases: list[_Base] = []
    named: dict[uuid.UUID, set[uuid.UUID]] = {}
    uuids, places, looked_at = set(tables), set[str](), set[str]()
    while uuids or places:
        rows = (await session.exec(with_bases.where(or_(_is_one_of(uuids), _at_one_of(places))))).all()
        looked_at |= places
        uuids, places = set(), set()
        for row, detail, path, source in rows:
            at_places[row.claimed_path] = row
            # Only what was asked about is followed by what it named. The sources of the others are those of their records.
            if row.object_uuid in tables and row.object_uuid not in named:
                named[row.object_uuid] = {uuid.UUID(each) for each in (detail or {}).get(READS, ())}
                uuids |= named[row.object_uuid]
            # The outer join answers no base where the table reads none, which the columns' own types do not say.
            if row.claimed_path is not None and cast("str | None", path) is not None:
                at_or_above = _at_or_above_source(path, source)
                bases.append((row.claimed_path, at_or_above))
                places |= set(at_or_above) - looked_at

    recorded, _ = _named_by(bases, at_places)
    standing = {row.object_uuid: _object(row) for row in at_places.values()}
    found: dict[uuid.UUID, set[uuid.UUID]] = {}
    for asked in tables:
        table = fga_ids.table_object(str(asked))
        own = recorded.get(table, set()) | {standing[each] for each in named.get(asked, ()) if each in standing}
        found[asked] = {uuid.UUID(source.partition(":")[2]) for source in _reached([table], {**recorded, table: own}) - {table}}
    return found


async def table_at(session: AsyncSession, location: str) -> tuple[TableRow | None, bool]:
    """The table at exactly `location`, dropped or not, and whether its record names another that it reads. One statement."""
    path = table_rows.claimed_path(location)
    reads = exists().where(col(BaseEntryRow.location) == path, col(BaseEntryRow.role) == BaseRole.DERIVED_FROM)
    found = (await session.exec(select(GovernedObjectRow, reads).where(col(GovernedObjectRow.claimed_path) == path))).first()
    return (None, False) if found is None else (table_rows.table_row(found[0]), found[1])


async def reads_a_moving_table(session: AsyncSession, location: str) -> bool:
    """Whether a table that the one at `location` reads, at any distance, is moving to another namespace. One statement.

    It answers no row while nothing in the catalog moves. It follows the records through a table that has ended too.
    """
    moving = and_(col(GovernedObjectRow.owed_step) == "rename", col(GovernedObjectRow.owed_detail)[table_rows.ENTERED].astext.is_not(None))
    named = select(BaseEntryRow.location, BaseEntryRow.path, BaseEntryRow.source_table, GovernedObjectRow.claimed_path).join(GovernedObjectRow, moving)
    reads: dict[str, set[str]] = {}
    moved: set[str | None] = set()
    for clone, path, source, moves in (await session.exec(named.where(col(BaseEntryRow.role) == BaseRole.DERIVED_FROM))).all():
        reads.setdefault(clone, set()).update(table_rows.prefixes(decoded_path(source or path)))
        moved.add(moves)
    return not moved.isdisjoint(_reached([table_rows.claimed_path(location)], reads))


async def every_reader(session: AsyncSession, table_uuid: str) -> list[uuid.UUID]:
    """The clones that read the table at any distance, by the records."""
    table, recorded = fga_ids.table_object(table_uuid), (await _clones(session)).recorded
    return [uuid.UUID(clone.partition(":")[2]) for clone in recorded if table in _reached([clone], recorded)]


async def recorded_readers(session: AsyncSession, table_uuid: str) -> list[uuid.UUID]:
    """The clones whose record names the table, which may read it through another clone."""
    table = fga_ids.table_object(table_uuid)
    return [uuid.UUID(clone.partition(":")[2]) for clone, sources in (await _clones(session)).recorded.items() if table in sources]


async def hold_direct_readers(session: AsyncSession, table_uuid: str) -> dict[uuid.UUID, str]:
    """The names of the clones that read the table with no other clone between, which none of them can change until this ends.

    The table still has its row. One that is being registered is always among them, since its record may not say yet what
    lies between. So is one in the trash, or one that owes its deregister, which can still be withdrawn.

    Raises:
        DBAPIError: The row of a clone was held past the lock timeout.
    """
    table = fga_ids.table_object(table_uuid)
    recorded = await recorded_readers(session, table_uuid)
    arriving = and_(col(GovernedObjectRow.owed_step) == "register", col(GovernedObjectRow.owed_detail).contains({READS: [table_uuid]}))
    held = await session.exec(
        select(GovernedObjectRow.object_uuid, func.coalesce(col(GovernedObjectRow.name), col(GovernedObjectRow.dropped_as)), func.coalesce(arriving, false()))
        .where(or_(col(GovernedObjectRow.object_uuid) == any_(literal(recorded, ARRAY(Uuid))), arriving), col(GovernedObjectRow.released_at).is_(None))
        .order_by(col(GovernedObjectRow.object_uuid))
        .with_for_update(read=True)
    )
    found = held.all()
    if not found:
        return {}
    # Judged again under the rows: one that led others to the table may have been marked before its own was held.
    clones = await _clones(session)
    direct = {clone for clone, sources in clones.edges.items() if table in sources}
    direct |= {clone for clone in clones.too_long if table in clones.recorded[clone]}
    return {each: name for each, name, arrives in found if arrives or fga_ids.table_object(str(each)) in direct}


async def go_around(client: OpenFgaClient, database: Database, table: str, *, actor: str) -> set[str]:
    """Write for each clone that reads `table` the edges it needs once the edges of `table` itself are gone. Returns those clones.

    Call it when the row of `table` is marked or has ended, so that no clone is led through it any more.

    Raises:
        ConcurrentModificationError: Another request held the edges, or the row of a clone, past the wait.
        ServiceUnavailableError: OpenFGA or the database did not answer. Some edges may be written.
    """
    # A registration that judged before the row was marked may still be writing an edge to it, so this waits for that one, and
    # not for other ends, which only read here too.
    async with database.reading() as session, waiting_at_most(session, what=_WHAT_IS_HELD):
        await share_keys(session, [_THE_EDGES])
        readers = {tup.object async for tup in fga_reads.every_tuple(client, user=table, relation="source", obj="table:")}
    clones = {clone for clone in readers if minted_uuid(clone) is not None}
    await _mend_each(client, database, clones, of_these=_keeping_edges, actor=actor, changed=_untold)
    return clones


async def mend(client: OpenFgaClient, database: Database, *, actor: str, changed: _Changed) -> None:
    """Write each edge that should stand and does not. None is deleted, since an edge can only refuse.

    `changed` is told of each edge that somebody must have changed past the doors: one that no record accounts for, and one
    that this call wrote while a lock lay somewhere and whose source the clone did not reach another way. Before the first lock
    lies, a lacking edge may never have been written.

    Raises:
        ConcurrentModificationError: Another request held the edges, or the row of a clone, past the wait. The other clones were
            mended.
        ServiceUnavailableError: OpenFGA or the database did not answer. What was written stays, and a repeated call goes on.
    """
    busy: ConcurrentModificationError | None = None
    async with database.reading() as session:
        clones = await _clones(session)
        locked = await projects_with_a_lock(session)
        project_of = await _project_of(session, locked)
    for clone in clones.too_long:
        chain = {clone} | _reached([clone], clones.recorded)
        a_lock_could_miss_it = any(warehouse_of(clones.names[table]) in project_of for table in chain)
        level = logging.WARNING if a_lock_could_miss_it else logging.INFO
        log.log(level, "clone_chain_too_long_for_locks", extra={"table": clones.names[clone], "object": clone, "longest": LONGEST_CHAIN})
    if clones.without_a_table:
        log.info("clone_bases_without_a_table", extra={"bases": clones.without_a_table})

    found = await in_waves(clones.recorded, partial(_stored, client), at_once=_READS_AT_ONCE)
    stored = dict(zip(clones.recorded, found, strict=True))
    lacking = [clone for clone, edges in clones.edges.items() if edges - stored[clone]]
    try:
        # A deregister that stopped may have deleted the edges of its table already, which is no alarm.
        await _mend_each(client, database, lacking, of_these=_staying, actor=actor, changed=changed if locked else _untold)
    except ConcurrentModificationError as exc:
        busy = exc
    unaccounted = [(clone, source) for clone, sources in stored.items() if clone not in clones.registering for source in sources - clones.recorded[clone]]
    if unaccounted:
        # An edge to a table that ended stays on the clone, and nobody changed it.
        uuids = {source: minted_uuid(source) for _, source in unaccounted}
        async with database.reading() as session:
            standing = await table_rows.of_uuids(session, [each for each in uuids.values() if each is not None])
        for clone, source in unaccounted:
            if uuids[source] is None or uuids[source] in standing:
                changed(_edge(clone, source), "kept")
    if busy is not None:
        raise busy


async def on_no_clone(database: Database, stored: Mapping[str, Collection[str]]) -> list[ClientTuple]:
    """The edges on tables that are no clone, which `mend` does not read, without those that `has_to_stay` keeps.

    `stored` is the sources that OpenFGA holds, by table. An edge whose table owes a step is left out, since a registration
    writes its record under that step.

    Raises:
        ServiceUnavailableError: The database did not answer.
    """
    async with database.reading() as session:
        # Every statement reads one moment, so a registration is seen with its step or with its record.
        await (await session.connection()).execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        recorded = (await _clones(session)).recorded
        edges = [_edge(table, source) for table, sources in stored.items() if table not in recorded for source in sources]
        uuids = {end: uuid.UUID(each) for edge in edges for end in (edge.object, edge.user) if (each := minted_uuid(end)) is not None}
        at_uuids = col(GovernedObjectRow.object_uuid) == any_(literal(list(uuids.values()), ARRAY(Uuid)))
        rows = (await session.exec(select(GovernedObjectRow).where(at_uuids, col(GovernedObjectRow.released_at).is_(None)))).all()
    standing = {_object(row) for row in rows}
    at_rest = {_object(row) for row in rows if row.owed_step is None}
    return [edge for edge in edges if not {edge.object, edge.user} <= uuids.keys() or (edge.object in at_rest and edge.user in standing)]


async def has_to_stay(database: Database, edge: ClientTuple) -> bool:
    """Whether a lock may need the stored edge: the clone's record names the source, or one of the two has ended.

    A clone may still read the files of an ended source, and no record can say so any more. An edge with an end that is no
    uuid as the catalog spells them never has to stay: no table had that id, so no lock was placed there.

    Raises:
        ConcurrentModificationError: The clone owes a step, such as its registration, which writes its record. Or one of the two
            is ending.
        ServiceUnavailableError: The database did not answer.
    """
    async with _judged(database, edge) as stays:
        return stays


async def delete_unaccounted(
    database: Database, client: OpenFgaClient, edges: list[ClientTuple], /, *, alarm: Callable[[ClientTuple], None], actor: str, origin: TupleOrigin
) -> list[ClientTuple]:
    """Delete each edge while neither of its tables can end, and return the ones that were there.

    `alarm` is called with each of those as soon as OpenFGA has deleted it: where something fails after that, a repeat finds
    nothing to tell of.

    Raises:
        ConcurrentModificationError: An edge has to stay by now, or `has_to_stay` raises it. That edge was not deleted.
        ServiceUnavailableError: OpenFGA or the database did not answer.
    """
    deleted: list[ClientTuple] = []
    for edge in edges:
        async with _judged(database, edge) as stays:
            if stays:
                raise ConcurrentModificationError(f"one of the tables of {edge.object}'s source relation changed meanwhile; read it again")
            gone = await fga_writes.delete_tuples(client, [edge], actor=actor, origin=origin)  # noqa: TID251
            for each in gone:
                alarm(each)
            deleted += gone
    return deleted


@asynccontextmanager
async def _judged(database: Database, edge: ClientTuple) -> AsyncGenerator[bool]:
    """Yield whether the edge has to stay, and let neither of its tables end during the block."""
    ends = [uuid.UUID(each) for end in (edge.object, edge.user) if (each := minted_uuid(end)) is not None]
    if len(ends) < 2:
        yield False
        return
    clone, source = ends
    async with database.writing() as session, waiting_at_most(session, what="one of the two tables"):
        for table in sorted({clone, source}):
            await hold_standing(session, table)
        # The records are read after these rows. A table gets its record while it owes its registration and never again.
        rows = (await session.exec(select(GovernedObjectRow).where(col(GovernedObjectRow.object_uuid).in_([clone, source])))).all()
        standing = {row.object_uuid: row for row in rows if row.released_at is None}
        if standing.keys() != {clone, source}:
            yield True
            return
        if standing[clone].owed_step is not None:
            raise ConcurrentModificationError(f"{edge.object} has a step to finish first; retry")
        yield edge.user in (await _clones(session)).recorded.get(edge.object, set())


def _edge(clone: str, source: str) -> ClientTuple:
    return ClientTuple(user=source, relation="source", object=clone)


async def _stored(client: OpenFgaClient, clone: str) -> set[str]:
    return {tup.user async for tup in fga_reads.every_tuple(client, obj=clone, relation="source")}


@asynccontextmanager
async def _alone_with_the_edges(session: AsyncSession) -> AsyncGenerator[None]:
    """Judge and write edges while nobody else does, until `session`'s transaction ends.

    Without it the registration of a clone and the end of the table it reads could each miss the other, and no edge would lead
    around that table.
    """
    async with waiting_at_most(session, what=_WHAT_IS_HELD):
        await hold_key(session, _THE_EDGES)
        yield


async def _lay(session: AsyncSession, client: OpenFgaClient, clone: str, *, edges: Collection[str], actor: str) -> None:
    """Write the edges the clone lacks, unless it is ending."""
    # The end of a table deletes what is stored on it, and waits for this.
    if (await session.exec(_keeping_edges([clone]).with_for_update(read=True))).first() is not None:
        lacking = set(edges) - await _stored(client, clone)
        await fga_writes.write_in_turn(client, [_edge(clone, source) for source in lacking], actor=actor, origin="lock")  # noqa: TID251


def _untold(_: ClientTuple, _done: Literal["written", "kept"]) -> None:
    """Stands in for `changed` where an edge that was lacking is nobody's doing."""


async def _mend_each(client: OpenFgaClient, database: Database, clones: Collection[str], *, of_these: _Judge, actor: str, changed: _Changed) -> None:
    """Write what the clones still lack, `_MENDED_AT_ONCE` in a transaction, and tell `changed` as `_mend_some` does.

    Raises:
        ConcurrentModificationError: Another request held the edges, or the row of a clone, past the wait. The others were mended.
        ServiceUnavailableError: OpenFGA or the database did not answer. What was written stays.
    """
    busy: ConcurrentModificationError | None = None
    together: deque[tuple[str, ...]] = deque(batched(clones, _MENDED_AT_ONCE, strict=False))
    while together:
        try:
            left = await _mend_some(client, database, together.popleft(), of_these=of_these, actor=actor, changed=changed)
        except ConcurrentModificationError as exc:
            busy = exc
        else:
            together.extend((clone,) for clone in left)
    if busy is not None:
        raise busy


async def _mend_some(client: OpenFgaClient, database: Database, some: Collection[str], *, of_these: _Judge, actor: str, changed: _Changed) -> list[str]:
    """Write in one transaction what those of `some` clones still lack that `of_these` keeps, and return those whose row another request holds.

    It waits for the row of a clone that is alone in `some`. `changed` is told at once of each edge to a table that its clone did
    not reach another way: the edge stays in OpenFGA if this transaction then fails, and the next call would find it there.
    """
    async with database.writing() as session, _alone_with_the_edges(session):
        clones = await _clones(session)
        # A cascade marks many rows in one transaction. Waiting for one of them while holding another, the two could block each other.
        staying = await session.exec(of_these(some).with_for_update(read=True, skip_locked=len(some) > 1))
        held = {fga_ids.table_object(str(each)) for each in staying.all()}
        stored = dict(zip(held, await in_waves(held, partial(_stored, client), at_once=_READS_AT_ONCE), strict=True))

        async def _sources(table: str) -> set[str]:
            if table not in stored:
                stored[table] = await _stored(client, table)
            return stored[table]

        lacking: list[tuple[str, str]] = []
        unreached: set[tuple[str, str]] = set()
        for clone in [clone for clone in some if clone in held]:
            lacks = clones.edges.get(clone, set()) - stored[clone]
            led_to = await _led_to(session, clone, sources=_sources, known=clones.names.keys()) if lacks else set()
            stored[clone] = stored[clone] | lacks
            lacking += [(clone, source) for source in lacks]
            unreached |= {(clone, source) for source in lacks - led_to}
        for batch in batched(lacking, fga_writes.TUPLES_PER_WRITE, strict=False):
            await fga_writes.write_tuples(client, [_edge(*ends) for ends in batch], actor=actor, origin="lock")  # noqa: TID251
            for ends in unreached.intersection(batch):
                changed(_edge(*ends), "written")
    return [clone for clone in some if clone in clones.edges and clone not in held] if len(some) > 1 else []


async def _led_to(session: AsyncSession, clone: str, *, sources: Callable[[str], Awaitable[set[str]]], known: AbstractSet[str]) -> set[str]:
    """Every table the stored edges lead to from `clone`, through the tables `known` and those that ended.

    The relations of a table that ended stand until its door has led its clones around it. An id no table had stands for nothing.
    `sources` answers the stored edges of a table.
    """
    found: set[str] = set()
    ahead = {clone}
    while ahead:
        fresh: set[str] = {source for table in ahead for source in await sources(table)} - found
        found.update(fresh)
        unknown = [uuid.UUID(each) for table in fresh - known if (each := minted_uuid(table)) is not None]
        seen = select(ProvenanceTableRow.table_uuid).where(col(ProvenanceTableRow.table_uuid).in_(unknown))
        ended = {fga_ids.table_object(str(each)) for each in (await session.exec(seen)).all()} if unknown else set()
        ahead = (fresh & known) | ended
    return found


async def hold_relations(session: AsyncSession, obj: str) -> bool:
    """Whether the relations of a table or a namespace stay for now, which holds until the transaction ends.

    What ends an object marks its row first, deletes its relations next, and nobody deletes one that is written after that.
    """
    # `FOR SHARE`, for which the mark waits, as it would not for a key share.
    return (await session.exec(_staying([obj]).with_for_update(read=True))).first() is not None


def _staying(objs: Collection[str]) -> SelectOfScalar[uuid.UUID]:
    """The uuids of those tables and namespaces that are not ending."""
    return _keeping_edges(objs).where(col(GovernedObjectRow.owed_step).is_distinct_from("deregister"))


def _keeping_edges(objs: Collection[str]) -> SelectOfScalar[uuid.UUID]:
    """The uuids of those tables and namespaces on which an edge written now stays, or goes with the object.

    A table that owes its deregister is among them: the request may fail and give it back, and if not, its relations are deleted
    once more after its row.
    """
    ending = or_(
        col(GovernedObjectRow.released_at).is_not(None),
        func.coalesce(col(GovernedObjectRow.owed_step), "") == "release",
        and_(col(GovernedObjectRow.residue), func.coalesce(col(GovernedObjectRow.owed_step), "") == "drop"),
    )
    return select(GovernedObjectRow.object_uuid).where(col(GovernedObjectRow.object_uuid).in_([uuid.UUID(obj.partition(":")[2]) for obj in objs]), not_(ending))

"""The `source` edges between a shallow clone and the tables whose files it reads, by which a lock on a table holds for its clones.

The edges that should stand follow from the base records alone. Every table that a clone's record names is reachable from the
clone. An edge to one of them is left out where another of them, which reads it too, leads to it.

A record is kept when its location is used again, so it can name a table that the clone there does not read. Such an edge
locks more than it must, and no lock is missed.
"""

import logging
import uuid
from collections.abc import AsyncGenerator, Callable, Collection, Mapping
from contextlib import asynccontextmanager
from functools import partial
from itertools import pairwise
from typing import Final, Literal

from lance_namespace import ConcurrentModificationError
from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Text, any_, literal
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.identifiers import warehouse_of
from catalog.core.rows import LockPlaceRow
from catalog.core.waves import in_waves
from catalog.services.grant_reconcile import minted_uuid
from catalog.services.row_locks import waiting_at_most
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_reads, fga_writes
from lakehouse.governed.fga_writes import TupleOrigin
from lakehouse.lancekit.base_refs import decoded_path
from lakehouse.records import table_rows
from lakehouse.records.base_registry import BaseEntryRow, BaseRole
from lakehouse.records.governed_objects import GovernedObjectRow, hold_standing
from lakehouse.records.warehouse_records import WarehouseRow


log = logging.getLogger(__name__)

__all__ = ["LONGEST_CHAIN", "delete_unaccounted", "has_to_stay", "mend", "tables_out_of_reach"]

#: The most edges a check may follow one after another. OpenFGA ends a check that takes more than 25 steps with an error,
#: and each edge takes some of them.
LONGEST_CHAIN: Final = 8
#: How many clones' stored edges are read at a time.
_READS_AT_ONCE: Final = 10

#: Tables by their objects. They are compared as OpenFGA does, as text: another spelling of a uuid is another object there.
type _Reads = Mapping[str, set[str]]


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


async def _clones(session: AsyncSession) -> _Clones:
    derived = select(BaseEntryRow.location, BaseEntryRow.path, BaseEntryRow.source_table).where(col(BaseEntryRow.role) == BaseRole.DERIVED_FROM)
    bases = [(location, table_rows.prefixes(decoded_path(source or path))) for location, path, source in (await session.exec(derived)).all()]
    places = {location for location, _ in bases}.union(*(at_or_above for _, at_or_above in bases))
    # One array, since a statement carries at most 65,535 parameters.
    at_places = col(GovernedObjectRow.claimed_path) == any_(literal(list(places), ARRAY(Text)))
    tables = {row.claimed_path: row for row in (await session.exec(select(GovernedObjectRow).where(at_places))).all()}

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
        without_a_table=without_a_table,
    )


async def tables_out_of_reach(session: AsyncSession, projects: Collection[str]) -> dict[str, str]:
    """By project, a table in a chain of clones that is too long for a lock to follow. A project without one is left out.

    It is one whose end shortens the chain, where the project has such a one.
    """
    clones = await _clones(session)
    if not clones.too_long:
        return {}
    owned = (await session.exec(select(WarehouseRow).where(col(WarehouseRow.project).in_(projects)))).all()
    project_of = {warehouse.id: warehouse.project for warehouse in owned}
    chained = clones.too_long | _reached(clones.too_long, clones.recorded)
    found: dict[str, str] = {}
    for _, name in sorted((table not in clones.too_long, clones.names[table]) for table in chained):
        if (project := project_of.get(warehouse_of(name))) is not None:
            found.setdefault(project, name)
    return found


async def mend(client: OpenFgaClient, database: Database, *, actor: str, changed: Callable[[ClientTuple, Literal["written", "kept"]], None]) -> None:
    """Write each edge that should stand and does not. None is deleted, since an edge can only refuse.

    `changed` is told of each edge that somebody must have changed past the doors: one that no record accounts for, and one
    that was lacking while a lock lay somewhere and whose source the clone did not reach another way. Before the first lock
    lies, a lacking edge was never written.

    Raises:
        ServiceUnavailableError: OpenFGA or the database did not answer. What was written stays, and a repeated call goes on.
    """
    async with database.reading() as session:
        clones = await _clones(session)
        a_lock_lies = (await session.exec(select(LockPlaceRow.id).limit(1))).first() is not None
    for clone in clones.too_long:
        log.warning("clone_chain_too_long_for_locks", extra={"object": clone, "longest": LONGEST_CHAIN})
    if clones.without_a_table:
        log.info("clone_bases_without_a_table", extra={"bases": clones.without_a_table})

    found = await in_waves(clones.recorded, partial(_stored, client), at_once=_READS_AT_ONCE)
    stored = dict(zip(clones.recorded, found, strict=True))
    for clone, sources in clones.edges.items():
        if lacking := sources - stored[clone]:
            unreached = lacking - _reached([clone], stored)
            await _write(client, database, clone, sources=lacking, actor=actor)
            for source in unreached if a_lock_lies else ():
                changed(_edge(clone, source), "written")
    unaccounted = [(clone, source) for clone, sources in stored.items() for source in sources - clones.recorded[clone]]
    if unaccounted:
        # An edge to a table that ended stays on the clone, and nobody changed it.
        uuids = {source: minted_uuid(source) for _, source in unaccounted}
        async with database.reading() as session:
            standing = await table_rows.of_uuids(session, [each for each in uuids.values() if each is not None])
        for clone, source in unaccounted:
            if uuids[source] is None or uuids[source] in standing:
                changed(_edge(clone, source), "kept")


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


async def delete_unaccounted(database: Database, client: OpenFgaClient, edges: list[ClientTuple], /, *, actor: str, origin: TupleOrigin) -> list[ClientTuple]:
    """Delete each edge while neither of its tables can end, and return the ones that were there.

    Raises:
        ConcurrentModificationError: An edge has to stay by now, or `has_to_stay` raises it. That edge was not deleted.
        ServiceUnavailableError: OpenFGA or the database did not answer.
    """
    deleted: list[ClientTuple] = []
    for edge in edges:
        async with _judged(database, edge) as stays:
            if stays:
                raise ConcurrentModificationError(f"one of the tables of {edge.object}'s source relation changed meanwhile; read it again")
            deleted += await fga_writes.delete_tuples(client, [edge], actor=actor, origin=origin)  # noqa: TID251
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
    return {tup.user for tup in await fga_reads.read_all_tuples(client, obj=clone, relation="source")}


async def _write(client: OpenFgaClient, database: Database, clone: str, *, sources: Collection[str], actor: str) -> None:
    async with database.writing() as session:
        # The end of a table deletes what is stored on it, and waits for this.
        if await hold_standing(session, uuid.UUID(clone.removeprefix("table:"))):
            edges = [_edge(clone, source) for source in sources]
            for start in range(0, len(edges), fga_writes.TUPLES_PER_WRITE):
                await fga_writes.write_tuples(client, edges[start : start + fga_writes.TUPLES_PER_WRITE], actor=actor, origin="lock")  # noqa: TID251

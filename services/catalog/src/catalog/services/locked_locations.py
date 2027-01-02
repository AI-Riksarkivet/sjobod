"""The locks of a table that ended, kept on the files it left, until they are lifted or a table takes them up again.

A lock lies on a table by its uuid, and whoever registers the files again gets another uuid. So an ending that may leave the
files writes each lock that held on the table at its location and its data directories. OpenFGA has no edge for these places;
the registration of files there reads them. They outlast the warehouse and the lock's project, as the files may.
"""

import logging
import uuid
from collections.abc import Collection
from typing import Any, Final

from lance_namespace import ConcurrentModificationError, InvalidInputError, PermissionDeniedError
from sqlalchemy import CompoundSelect, Subquery, and_, delete, func, literal, or_, true, union_all
from sqlalchemy import select as core_select
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import SelectOfScalar

from catalog.core.identifiers import warehouse_of
from catalog.core.rows import LockPlaceRow
from catalog.services import locks, source_edges, warehouses
from catalog.services.row_locks import waiting_at_most
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records.governed_objects import GovernedObjectRow
from lakehouse.records.table_rows import ADMITTED, DataDirectoryRow, beneath, claimed_path, overlapping


log = logging.getLogger(__name__)

_THE_PLACES: Final = "a lock on the files there"


class LocationLockedError(ConcurrentModificationError):
    """Locks of projects that nobody asked about lie on the files. Nothing was changed."""

    def __init__(self, projects: Collection[str]) -> None:
        super().__init__("the locks on the files there changed while they were being registered; retry")
        self.projects = frozenset(projects)


async def remember(session: AsyncSession, table_uuid: str) -> None:
    """Keep each lock that holds on the table on the files it leaves: its own, those above it, and those of every table it reads.

    A lock being lifted is not kept.

    For `ended_sources` alone, which holds the places and the table's row.
    """
    await _keep(session, table_uuid, left=files_of(table_uuid).subquery())


async def remember_directories(session: AsyncSession, table_uuid: str, directories: Collection[str]) -> None:
    """Keep the table's locks on those of its data `directories` that it is about to give back.

    The caller holds the places there (`hold_within`), from before it locked a path or the table's row.
    """
    paths = sorted(map(claimed_path, directories))
    await _keep(session, table_uuid, left=_directories_of(table_uuid).where(col(DataDirectoryRow.path).in_(paths)).subquery())


def files_of(table_uuid: str) -> CompoundSelect[Any]:
    """The paths a table has files at: its location and its data directories."""
    location = core_select(col(GovernedObjectRow.claimed_path).label("path")).where(col(GovernedObjectRow.object_uuid) == uuid.UUID(table_uuid))
    return union_all(location, _directories_of(table_uuid))


def _directories_of(table_uuid: str) -> SelectOfScalar[str]:
    return select(DataDirectoryRow.path).where(col(DataDirectoryRow.object_uuid) == uuid.UUID(table_uuid))


async def _keep(session: AsyncSession, table_uuid: str, *, left: Subquery) -> None:
    """Write each lock that holds on the table at every path in `left`. One that is being lifted from there stays instead.

    The locks of the tables it reads are among them: rows written into a clone lie in its own files. A released one has handed its
    locks on to its clones already, and its name says nothing any more.

    A table whose registration was never admitted leaves none. What covered the files before it still lies there, and it took no
    rows that would need more.
    """
    ending = uuid.UUID(table_uuid)
    table = col(GovernedObjectRow.object_uuid) == ending
    read = col(GovernedObjectRow.object_uuid).in_((await source_edges.recorded_sources(session, [ending]))[ending])
    lying = locks.holding_on(or_(table, and_(read, col(GovernedObjectRow.released_at).is_(None)))).subquery()
    name = func.coalesce(col(GovernedObjectRow.name), col(GovernedObjectRow.dropped_as))
    admitted = or_(col(GovernedObjectRow.owed_step).is_distinct_from("register"), col(GovernedObjectRow.owed_detail).contains({ADMITTED: True}))
    places = (
        core_select(
            func.gen_random_uuid(),
            lying.c.definition,
            lying.c.project,
            func.split_part(name, CATALOG_DELIMITER, 1),
            left.c.path,
            literal("locked"),
            literal(locks.THE_CLOCK),
        )
        .select_from(GovernedObjectRow)
        .join(lying, true())
        .join(left, left.c.path.is_not(None))
        .where(table, col(GovernedObjectRow.kind) == "table", admitted)
    )
    keeping = insert(LockPlaceRow).from_select(["id", "definition", "project", "warehouse", "location", "state", "changed_by"], places)
    again = {"state": "locked", "changed_by": locks.THE_CLOCK, "changed_at": func.clock_timestamp()}
    lifting = col(LockPlaceRow.state) == "unlocking"
    keeping = keeping.on_conflict_do_update(constraint="lock_places_location_once", set_=again, where=lifting)
    kept = await session.exec(keeping.returning(col(LockPlaceRow.location)))
    if locations := sorted(set(kept.scalars().all())):
        log.info("lock_kept_on_the_files_of_an_ended_table", extra={"uuid": table_uuid, "locations": locations})


async def take_up(session: AsyncSession, table_uuid: str, *, table: str, location: str, asked: Collection[str]) -> None:
    """Lay the locks kept on the files at `location` on the table that has just claimed it. Their edges are still to be written.

    Call it in the transaction that claims the location, after the claim: an ending of the table that held it has committed by
    then, so its places are seen. `asked` are the projects at which the caller was found to hold `can_register_at_place`.
    The places stay, and keep the files locked should the registration be undone. Where the lock went with its project, the
    project the table is registered in decides, and the table is then under no lock.

    Raises:
        LocationLockedError: A lock of a project that is not in `asked` covers the files.
        PermissionDeniedError: The lock went with its project, and the table's warehouse belongs to none.
        ConcurrentModificationError: A lock is being lifted from there, or another transaction holds one that `hold` missed.
    """
    async with waiting_at_most(session, what=_THE_PLACES):
        kept = await _covering(session, [claimed_path(location)], wait=False)
    deciding = {place.project for place in kept if place.project is not None}
    if any(place.project is None for place in kept):
        deciding.add(await _registering_project(session, table))
    if unasked := deciding - set(asked):
        raise LocationLockedError(unasked)
    of_a_lock = {place.definition: place.project for place in kept if place.definition is not None and place.project is not None}
    session.add_all(
        LockPlaceRow(
            id=uuid.uuid4(),
            definition=definition,
            project=project,
            warehouse=warehouse_of(table),
            table_uuid=uuid.UUID(table_uuid),
            state="locking",
            changed_by=locks.THE_CLOCK,
        )
        for definition, project in of_a_lock.items()
    )


async def take_up_directories(session: AsyncSession, table_uuid: str, directories: Collection[str], *, table: str, asked: Collection[str]) -> None:
    """Let the table have the data `directories` it has just claimed, if each lock kept on them lies on the table itself.

    For a place whose lock went with its project, see `take_up`.

    Raises:
        InvalidInputError: A lock covers one of them and does not lie on the table itself.
        LocationLockedError: Such a lock went with its project, and the one the table is registered in is not in `asked`.
        PermissionDeniedError: As `take_up`.
        ConcurrentModificationError: As `take_up`.
    """
    async with waiting_at_most(session, what=_THE_PLACES):
        kept = await _covering(session, sorted(map(claimed_path, directories)), wait=False)
    on_it = select(LockPlaceRow.definition).where(col(LockPlaceRow.table_uuid) == uuid.UUID(table_uuid), col(LockPlaceRow.state) != "unlocking")
    if {place.definition for place in kept if place.definition is not None} - set((await session.exec(on_it)).all()):
        raise InvalidInputError("a lock covers the data directory of a table that ended, and does not lie on this table; a lock manager lifts the lock first")
    if any(place.definition is None for place in kept) and (registering := await _registering_project(session, table)) not in asked:
        raise LocationLockedError([registering])


async def _registering_project(session: AsyncSession, table: str) -> str:
    """The project that decides over files whose lock went with its own project: the one they are registered in."""
    if (registering := await warehouses.project_of(session, warehouse_of(table))) is None:
        raise PermissionDeniedError("a lock covers the files there, and only a lock manager of the project they are registered in may take them")
    return registering


async def hold(session: AsyncSession, paths: Collection[str]) -> None:
    """Hold the places that cover `paths`, before the transaction claims any of those or holds the row of a table.

    Raises:
        ConcurrentModificationError: A lock is being lifted from there, or another transaction held one past the wait.
    """
    async with waiting_at_most(session, what=_THE_PLACES):
        await _covering(session, sorted(map(claimed_path, paths)), wait=True)


async def _covering(session: AsyncSession, paths: Collection[str], *, wait: bool) -> list[LockPlaceRow]:
    """The places that cover `paths`, held. After the claim only without a wait, since their holder may wait for the claim."""
    covering = or_(*(overlapping(col(LockPlaceRow.location), path) for path in paths))
    kept = (await session.exec(select(LockPlaceRow).where(covering).order_by(col(LockPlaceRow.id)).with_for_update(nowait=not wait))).all()
    if any(place.state == "unlocking" for place in kept):
        raise ConcurrentModificationError("a lock is being lifted from the files there; retry shortly")
    return list(kept)


async def hold_those_of(session: AsyncSession, table_uuid: str) -> list[uuid.UUID]:
    """Hold the places on the files of a table, as `hold_within` does."""
    found = await (await session.connection()).execute(files_of(table_uuid))
    return await hold_within(session, [path for path in found.scalars().all() if path is not None])


async def hold_on_directories_of(session: AsyncSession, table_uuid: str) -> list[uuid.UUID]:
    """Hold the places on the data directories of a table and not those at its location, as `hold_within` does."""
    return await hold_within(session, (await session.exec(_directories_of(table_uuid))).all())


async def hold_within(session: AsyncSession, paths: Collection[str]) -> list[uuid.UUID]:
    """Hold the places at or beneath `paths`, one being lifted among them, and answer their ids, for `forget`."""
    if not paths:
        return []
    within = or_(*(or_(col(LockPlaceRow.location) == path, beneath(col(LockPlaceRow.location), path)) for path in paths))
    async with waiting_at_most(session, what=_THE_PLACES):
        return list((await session.exec(select(LockPlaceRow.id).where(within).order_by(col(LockPlaceRow.id)).with_for_update())).all())


async def forget(session: AsyncSession, held: Collection[uuid.UUID]) -> None:
    """End places on files that are gone, or that a table under the same locks has taken for good."""
    if held:
        await session.exec(delete(LockPlaceRow).where(col(LockPlaceRow.id).in_(held)))


__all__ = [
    "LocationLockedError",
    "files_of",
    "forget",
    "hold",
    "hold_on_directories_of",
    "hold_those_of",
    "hold_within",
    "remember",
    "remember_directories",
    "take_up",
    "take_up_directories",
]

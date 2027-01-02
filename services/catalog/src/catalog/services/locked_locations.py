"""The locks of a table that ended, kept on the files it left, until they are lifted or a table takes them up again.

A lock lies on a table by its uuid, and whoever registers the files again gets another uuid. So an ending that may leave the
files writes each lock that held on the table at its location and its data directories. OpenFGA has no edge for these places;
the registration of files there reads them. They outlast the warehouse and the lock's project, as the files may.
"""

import logging
import uuid
from collections.abc import Collection
from typing import Final

from lance_namespace import ConcurrentModificationError, InvalidInputError, PermissionDeniedError
from openfga_sdk import OpenFgaClient
from sqlalchemy import ColumnElement, Subquery, and_, delete, func, literal, or_, union_all
from sqlalchemy import select as core_select
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.identifiers import warehouse_of
from catalog.core.rows import LockPlaceRow
from catalog.services import locks, warehouses
from catalog.services.row_locks import waiting_at_most
from lakehouse.governed import fga_writes
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records.governed_objects import GovernedObjectRow
from lakehouse.records.table_rows import DataDirectoryRow, beneath, claimed_path, overlapping


log = logging.getLogger(__name__)

_THE_PLACES: Final = "a lock on the files there"


class LocationLockedError(ConcurrentModificationError):
    """Locks of projects that nobody asked about lie on the files. Nothing was changed."""

    def __init__(self, projects: Collection[str]) -> None:
        super().__init__("the locks on the files there changed while they were being registered; retry")
        self.projects = frozenset(projects)


async def remember(session: AsyncSession, table_uuid: str) -> None:
    """Keep each lock that holds on the table, its own or one above it, on the files it leaves. A lock being lifted is not kept.

    For `ended_sources` alone, which holds the places and the table's row.
    """
    key = uuid.UUID(table_uuid)
    left = union_all(
        core_select(col(GovernedObjectRow.claimed_path).label("path")).where(col(GovernedObjectRow.object_uuid) == key),
        core_select(col(DataDirectoryRow.path)).where(col(DataDirectoryRow.object_uuid) == key),
    )
    await _keep(session, table_uuid, left=left.subquery())


async def remember_directories(session: AsyncSession, table_uuid: str, directories: Collection[str]) -> None:
    """Keep the table's locks on those of its data `directories` that it is about to give back."""
    given = col(DataDirectoryRow.path).in_(sorted(map(claimed_path, directories)))
    left = core_select(col(DataDirectoryRow.path).label("path")).where(col(DataDirectoryRow.object_uuid) == uuid.UUID(table_uuid), given)
    await _keep(session, table_uuid, left=left.subquery())


async def _keep(session: AsyncSession, table_uuid: str, *, left: Subquery) -> None:
    """Write each lock on or above the table at every path in `left`."""
    name = func.coalesce(col(GovernedObjectRow.name), col(GovernedObjectRow.dropped_as))
    above = and_(
        col(LockPlaceRow.warehouse) == func.split_part(name, CATALOG_DELIMITER, 1),
        func.starts_with(name, col(LockPlaceRow.namespace).concat(CATALOG_DELIMITER)),
    )
    ending = and_(col(GovernedObjectRow.object_uuid) == uuid.UUID(table_uuid), col(GovernedObjectRow.kind) == "table")
    places = (
        core_select(
            func.gen_random_uuid(),
            col(LockPlaceRow.definition),
            col(LockPlaceRow.project),
            func.split_part(name, CATALOG_DELIMITER, 1),
            left.c.path,
            literal("locked"),
            literal(locks.THE_CLOCK),
        )
        .join(GovernedObjectRow, or_(col(LockPlaceRow.table_uuid) == col(GovernedObjectRow.object_uuid), above))
        .join(left, left.c.path.is_not(None))
        .where(ending, col(LockPlaceRow.state) != "unlocking")
        .distinct(col(LockPlaceRow.definition), left.c.path)
    )
    columns = ["id", "definition", "project", "warehouse", "location", "state", "changed_by"]
    kept = await session.exec(insert(LockPlaceRow).from_select(columns, places).on_conflict_do_nothing().returning(col(LockPlaceRow.location)))
    if locations := sorted(set(kept.scalars().all())):
        log.info("lock_kept_on_the_files_of_an_ended_table", extra={"uuid": table_uuid, "locations": locations})


async def take_up(
    session: AsyncSession, client: OpenFgaClient | None, table_uuid: str, *, table: str, location: str, asked: Collection[str], actor: str
) -> None:
    """Lay the locks kept on the files at `location` on the table that has just claimed it, before anybody holds a grant on it.

    Call it in the transaction that claims the location, after the claim: an ending of the table that held it has committed by
    then, so its places are seen. `asked` are the projects at which the caller was found to hold `can_register_at_place`.
    A place that contains `location` stays, since it covers other files too. Where the lock went with its project, the project
    the table is registered in decides, and the table is then under no lock.

    Raises:
        LocationLockedError: A lock of a project that is not in `asked` covers the files.
        PermissionDeniedError: The lock went with its project, and the table's warehouse belongs to none.
        ConcurrentModificationError: A lock is being lifted from there, or another transaction held one past the wait.
    """
    path = claimed_path(location)
    async with waiting_at_most(session, what=_THE_PLACES):
        kept = await _hold(session, [path])
    if not kept:
        return
    deciding = {place.project for place in kept if place.project is not None}
    if any(place.project is None for place in kept):
        if (registering := await warehouses.project_of(session, warehouse_of(table))) is None:
            raise PermissionDeniedError("a lock covers the files there, and only a lock manager of the project they are registered in may take them")
        deciding.add(registering)
    if unasked := deciding - set(asked):
        raise LocationLockedError(unasked)
    of_a_lock = {place.definition: place.project for place in kept if place.definition is not None and place.project is not None}
    laid = [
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
    ]
    session.add_all(laid)
    await _let_go(session, [path])
    if client is not None:
        switches = [each for definition, project in of_a_lock.items() for each in locks.switch_tuples(project, definition)]
        tuples = [*switches, *(edge for row in laid for edge in locks.edges(row, namespaces=()))]
        await fga_writes.write_in_turn(client, tuples, actor=actor, origin="lock")  # noqa: TID251


async def hold_directories(session: AsyncSession, directories: Collection[str]) -> None:
    """Hold the locks kept on the `directories`, before the rows of a table that adds them."""
    async with waiting_at_most(session, what=_THE_PLACES):
        await _hold(session, sorted(map(claimed_path, directories)))


async def take_up_directories(session: AsyncSession, table_uuid: str, directories: Collection[str]) -> None:
    """Let the table have the data `directories` it has just claimed, if each lock kept on them lies on the table itself.

    Raises:
        InvalidInputError: A lock covers one of them and does not lie on the table itself.
    """
    paths = sorted(map(claimed_path, directories))
    its_own = select(LockPlaceRow.definition).where(col(LockPlaceRow.table_uuid) == uuid.UUID(table_uuid), col(LockPlaceRow.state) != "unlocking")
    another = or_(col(LockPlaceRow.definition).is_(None), col(LockPlaceRow.definition).not_in(its_own))
    covering = (await session.exec(select(LockPlaceRow.location).where(_covering(paths), another))).first()
    if covering is not None:
        raise InvalidInputError("a lock covers the data directory of a table that ended, and does not lie on this table; a lock manager lifts the lock first")
    await _let_go(session, paths)


def _covering(paths: Collection[str]) -> ColumnElement[bool]:
    return or_(*(overlapping(col(LockPlaceRow.location), path) for path in paths))


async def _hold(session: AsyncSession, paths: Collection[str]) -> list[LockPlaceRow]:
    """The places that cover `paths`, held until the transaction ends."""
    kept = (await session.exec(select(LockPlaceRow).where(_covering(paths)).order_by(col(LockPlaceRow.id)).with_for_update())).all()
    if any(place.state == "unlocking" for place in kept):
        raise ConcurrentModificationError("a lock is being lifted from the files there; retry shortly")
    return list(kept)


async def _let_go(session: AsyncSession, paths: Collection[str]) -> None:
    within = or_(*(or_(col(LockPlaceRow.location) == path, beneath(col(LockPlaceRow.location), path)) for path in paths))
    await session.exec(delete(LockPlaceRow).where(within))


__all__ = ["LocationLockedError", "hold_directories", "remember", "remember_directories", "take_up", "take_up_directories"]

"""The locks of a table that ends go to the shallow clones that read its files.

A lock reaches a clone over its `source` edge to the table, and with the table's relations every lock on it or above it would
be gone from there. So before they are, each such lock gets a place of its own on each clone that reads the table directly. The
clones of those follow over their own edges.

The places are written before the row of the table is deleted, since its own places go with that row. So `end_table_row` is the
only way a table's row is deleted, and `revoke_relations` the only way its relations are.
"""

import uuid
from collections.abc import Collection
from typing import Final

from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple
from sqlalchemy import ColumnElement, and_, delete, func, or_, true
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.identifiers import warehouse_of
from catalog.core.rows import LockPlaceRow
from catalog.services import locked_locations, locks, project_gates, source_edges
from catalog.services.grant_reconcile import minted_uuid
from catalog.services.row_locks import waiting_at_most
from lakehouse.database import Database
from lakehouse.governed import fga_writes
from lakehouse.governed.fga_writes import TupleOrigin
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records.governed_objects import GovernedObjectRow, hold_standing


__all__ = ["end_table_row", "hand_on", "has_row", "keep_its_locks", "lay", "revoke_relations", "still_in"]

_THE_CLONES: Final = "the clones of the table"


async def end_table_row(session: AsyncSession, table_uuid: str, *, files_stay: bool, owed: ColumnElement[bool] | None = None) -> bool:
    """Delete the row of a table that ends, and what hangs on it, once its locks are handed on to the clones that read it.

    With `files_stay` the locks are kept on its files too, for whoever registers them again. Say false only where they are gone.

    Answers whether it did: not where the uuid has no row or is a namespace's, or where `owed` does not hold for the row.

    Raises:
        ConcurrentModificationError: As `hand_on`. Nothing was deleted.
    """
    if not await hand_on(session, table_uuid, owed=owed):
        return False
    if files_stay:
        await locked_locations.remember(session, table_uuid)
    await session.exec(delete(GovernedObjectRow).where(col(GovernedObjectRow.object_uuid) == uuid.UUID(table_uuid)))
    return True


async def keep_its_locks(session: AsyncSession, table_uuid: str) -> None:
    """Keep the locks of a table that ends later on its clones and its files, before those above it are lifted.

    Raises:
        ConcurrentModificationError: As `hand_on`.
    """
    if await hand_on(session, table_uuid):
        await locked_locations.remember(session, table_uuid)


async def has_row(session: AsyncSession, table_uuid: str) -> bool:
    """Whether the table still has its row. One without it never gets another, and its locks were handed on as that went."""
    found = select(GovernedObjectRow.object_uuid).where(col(GovernedObjectRow.object_uuid) == uuid.UUID(table_uuid))
    return (await session.exec(found)).first() is not None


async def still_in(session: AsyncSession, warehouse: str) -> list[str]:
    """The uuids of the tables with a row whose name is, or was when they were dropped, in the warehouse."""
    name = func.coalesce(col(GovernedObjectRow.name), col(GovernedObjectRow.dropped_as))
    in_it = (col(GovernedObjectRow.kind) == "table", func.split_part(name, CATALOG_DELIMITER, 1) == warehouse)
    found = await session.exec(select(GovernedObjectRow.object_uuid).where(*in_it).order_by(col(GovernedObjectRow.object_uuid)))
    return [str(table_uuid) for table_uuid in found.all()]


async def hand_on(session: AsyncSession, table_uuid: str, *, owed: ColumnElement[bool] | None = None) -> bool:
    """Place each lock that holds on a table that ends on the clones that read it. Call it while the table still has its row.

    Answers whether the table has a row, for which `owed` holds where it is given. If not, nothing is placed. Nor is it for
    a table released from the trash, whose locks were handed on before.

    The rows are left `locking`, and the catalog's timer settles them. Until the table's relations are deleted the locks
    reach the clones over them.

    Call it before the transaction holds the row of any table: the repair of the locks holds places while it waits for one.

    Raises:
        ProjectWaitsError: The table's project waits for the locks it expects.
        ConcurrentModificationError: Another request held a place, or the row of the project, the table or a clone, past the wait.
    """
    table = uuid.UUID(table_uuid)
    ending = and_(col(GovernedObjectRow.object_uuid) == table, col(GovernedObjectRow.kind) == "table")
    lying = locks.holding_on(and_(ending, col(GovernedObjectRow.released_at).is_(None)))
    async with waiting_at_most(session, what=_THE_CLONES):
        await project_gates.refuse_an_end(session, table_uuid)
        involved = [table]
        if (await session.exec(lying)).first() is not None:
            involved += await source_edges.recorded_readers(session, table_uuid)
        # Those on the clones and the files too, which an insert would lock on its own, out of order. Those on the files also
        # where no lock lies here: `locked_locations.remember` writes the locks of the tables this one reads there.
        on_its_files = col(LockPlaceRow.location).in_(locked_locations.files_of(table_uuid))
        places = (
            select(LockPlaceRow.id)
            .join(GovernedObjectRow, ending)
            .where(or_(col(LockPlaceRow.table_uuid).in_(involved), locks.above_the_table(), on_its_files))
            .order_by(col(LockPlaceRow.id))
            .with_for_update(of=LockPlaceRow)
        )
        await session.exec(places)
        # Against a registration that holds the row for a clone.
        row = select(GovernedObjectRow.object_uuid).where(ending, true() if owed is None else owed)
        if (await session.exec(row.with_for_update())).first() is None:
            return False
        if found := {(definition, project) for definition, project in (await session.exec(lying)).all()}:
            await _place_on_the_clones(session, table_uuid, found)
    return True


async def _place_on_the_clones(session: AsyncSession, table_uuid: str, found: Collection[tuple[uuid.UUID, str]]) -> None:
    readers = await source_edges.hold_direct_readers(session, table_uuid)
    wanted = [
        {
            "id": uuid.uuid4(),
            "definition": definition,
            "project": project,
            "warehouse": warehouse_of(name),
            "table_uuid": clone,
            "state": "locking",
            "changed_by": locks.THE_CLOCK,
        }
        for clone, name in sorted(readers.items())
        for definition, project in sorted(found)
    ]
    if not wanted:
        return
    placing = insert(LockPlaceRow).values(wanted)
    # A lift from the clone was asked for while the lock still held there through the table.
    again = {"state": "locking", "changed_by": locks.THE_CLOCK, "changed_at": func.clock_timestamp()}
    await session.exec(placing.on_conflict_do_update(constraint="lock_places_table_once", set_=again, where=col(LockPlaceRow.state) == "unlocking"))


async def revoke_relations(
    client: OpenFgaClient, database: Database, obj: str, *, actor: str, origin: TupleOrigin, ending: Collection[str] = ()
) -> list[ClientTuple]:
    """Delete every tuple on an object that ends, and return them, without opening a clone that a lock reaches through it.

    Raises:
        ProjectWaitsError: The object is a table whose project waits for the locks it expects, and nothing was deleted.
        ConcurrentModificationError: Another request held the edges or the row of a clone past the wait, and nothing was deleted.
        ServiceUnavailableError: OpenFGA or the database did not answer before anything was deleted.
        RevokeInterruptedError: OpenFGA stopped answering. It has the tuples deleted until then.
    """
    if obj.startswith("table:"):
        ended = minted_uuid(obj)
        # Before `go_around`, which takes the table out of the chain that leads its clones to the gate.
        stands = ended is not None and await _stands_and_may_end(database, ended)
        readers = await source_edges.go_around(client, database, obj, actor=actor)
        # Also where no edge leads to the table: one that is released keeps its row, and nothing else would hand its locks on.
        # It asks about the gate again, since nothing held that while the edges were written.
        if ended is not None and stands:
            async with database.writing() as session:
                await hand_on(session, ended)
        if readers:
            await lay(client, database, readers)
    return await fga_writes.revoke_object_tuples(client, obj, actor=actor, origin=origin, ending=ending)  # noqa: TID251


async def _stands_and_may_end(database: Database, table_uuid: str) -> bool:
    """Whether the table still has its row; `ProjectWaitsError` where it has one and its project waits."""
    async with database.writing() as session:
        if not await has_row(session, table_uuid):
            return False
        async with waiting_at_most(session, what=_THE_CLONES):
            await project_gates.refuse_an_end(session, table_uuid)
    return True


async def lay(client: OpenFgaClient, database: Database, clones: Collection[str]) -> None:
    """Write the edges of the locks that were handed on to `clones`, or to a table just registered, which the timer would write too late.

    Raises:
        ConcurrentModificationError: Another request held a place past the wait.
        ServiceUnavailableError: OpenFGA or the database did not answer.
    """
    uuids = [uuid.UUID(each) for clone in clones if (each := minted_uuid(clone)) is not None]
    owed = (col(LockPlaceRow.table_uuid).in_(uuids), col(LockPlaceRow.state) == "locking")
    async with database.reading() as session:
        handed = (await session.exec(select(LockPlaceRow.table_uuid).where(*owed).distinct())).all()
    for clone in filter(None, handed):
        # A transaction for each: a cascade marks many rows in one, and two that wait for each other would block.
        async with database.writing() as session, waiting_at_most(session, what=_THE_CLONES):
            # Before the clone's row, as `hand_on` takes the two when the clone ends.
            at_it = (col(LockPlaceRow.table_uuid) == clone, col(LockPlaceRow.state) == "locking")
            rows = (await session.exec(select(LockPlaceRow).where(*at_it).order_by(col(LockPlaceRow.id)).with_for_update(read=True))).all()
            # Also where the clone is ending, since a deregister that fails is withdrawn.
            if not await hold_standing(session, clone):
                continue
            tuples = [tup for row in rows for tup in (*locks.switch_tuples(row.of.project, row.of.definition), *locks.edges(row, namespaces=()))]
            await fga_writes.write_in_turn(client, tuples, actor=locks.THE_CLOCK, origin="lock")  # noqa: TID251

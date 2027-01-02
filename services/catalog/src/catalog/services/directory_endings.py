"""Decides which data directories go with a table that ends, by the rule of `lakehouse.records.data_directories`.

Call it only once the table cannot come back: a directory it leaves to another table is struck from this table's record.
"""

import logging
from collections.abc import Callable
from functools import partial

from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.services import locked_locations, table_rows
from lakehouse.database import Database
from lakehouse.records import base_registry, data_directories
from lakehouse.records.base_registry import RecordedBase
from lakehouse.records.data_directories import Deleted
from lakehouse.records.table_rows import claimed_path
from lakehouse.storage.options import StorageOptions


__all__ = ["decide", "decide_and_delete", "hold_places"]


log = logging.getLogger(__name__)


async def hold_places(session: AsyncSession, location: str) -> None:
    """Hold the locks on the data directories of the table at `location`. Call it before the transaction locks the table's row."""
    record = await base_registry.record_at(session, location)
    await locked_locations.hold_within(session, [claimed_path(each.path) for each in data_directories.recorded_directories(record)])


async def decide(session: AsyncSession, location: str, *, table_uuid: str) -> list[RecordedBase]:
    """Decide which data directories go with the table at `location`, and return them.

    The row first claims each one that the record names and no other table holds, since nothing would delete it later. The
    others, and those that another record needs, are struck from the record. Otherwise two tables that end at the same
    moment would each leave a directory to the other, and its files would stay.

    The answer holds until the row ends: no other table can claim a directory that this row holds, and no record names one
    before its table has claimed it.

    Raises:
        ConcurrentModificationError: Another claim held an overlapping lock past the wait, or the table's row is gone.
    """
    await hold_places(session, location)
    record = await base_registry.record_at(session, location)
    named = data_directories.recorded_directories(record)
    if record is None or not named:
        return []
    held = await table_rows.add_free_directories(session, table_uuid, [each.path for each in named])
    left = [each for each in named if claimed_path(each.path) not in held or await base_registry.needed_elsewhere(session, each.path, location=location)]
    if left:
        paths = [each.path for each in left]
        await locked_locations.remember_directories(session, table_uuid, paths)
        await table_rows.remove_directories(session, table_uuid, paths)
        await base_registry.strike(session, record.location, left)
        log.warning("data_directory_left_to_its_holder", extra={"location": location, "uuid": table_uuid, "directories": paths})
    return [each for each in named if each not in left]


def decide_and_delete(
    database: Database, location: str, *, table_uuid: str, storage_options: StorageOptions, before_each_delete: Callable[[], None] | None = None
) -> Deleted:
    """Decide which data directories go with the table, then delete those. Blocks. It may be called again after a failure.

    `before_each_delete` is called before each request that deletes, and can stop the delete by raising. Without one, the
    delete stops once the table's row is gone.

    Raises:
        ConcurrentModificationError: Another claim held an overlapping lock past the wait, or the table's row is gone;
            nothing was deleted.
        OSError: The store refused a delete.
        StorageError: The store refused a listing, or did not answer it.
        TableAlreadyEndedError: The table's row ended before a request to delete.
        ServiceUnavailableError: The catalog's database did not answer.
        CommitOutcomeUnknownError: The commit may have applied; nothing was deleted.
    """
    directories = database.write_blocking(partial(decide, location=location, table_uuid=table_uuid))
    still_standing = partial(data_directories.require_standing, database, uuid=table_uuid)
    return data_directories.delete_directories(directories, storage_options, before_each_delete=before_each_delete or still_standing)

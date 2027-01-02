"""Ends the base records a purged bucket still has, and the data directories that go with them.

A table that ended with its bytes kept, as a deregister ends one, has no row and leaves its base record. Its data
directories lie outside its warehouse's bucket, so emptying the bucket does not reach them.
"""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import suppress
from functools import partial
from uuid import uuid4

from anyio import from_thread
from fastapi.concurrency import run_in_threadpool
from lance_namespace import ConcurrentModificationError, LanceNamespaceError, ServiceUnavailableError
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.config import CatalogStore
from catalog.services import directory_endings, locked_locations, table_rows
from catalog.services.request_lease import LEASE
from lakehouse.database import Database
from lakehouse.lancekit.base_refs import key_uri
from lakehouse.records import base_registry, data_directories
from lakehouse.records.table_rows import TableRow, at_path


async def end_all(
    settings: CatalogStore, database: Database, bucket: str, *, warehouse_id: str, before_each_change: Callable[[], Awaitable[None]]
) -> AsyncGenerator[int]:
    """End each base record in `bucket` with its data directories. Yields once per record, with the number of files deleted.

    A call that failed can be made again. One that was cancelled, or whose process stopped, may leave its row at the
    location of the record it was at. The catalog ends that row once its lease has passed and keeps the record, and until
    then a new call is refused.

    Raises:
        ConcurrentModificationError: A row stands at the location of a record that names data directories, or another claim
            held an overlapping place past the wait.
        OSError: The store refused a delete.
        StorageError: The store refused a listing, or did not answer it.
        ValueError: A clone's source exists and could not be opened, or its tag could not be deleted.
        AttemptTakenOverError: `before_each_change` found that another delete took this one over.
        ServiceUnavailableError: The catalog's database did not answer, or one request to the store outlasted the lease of
            the row.
    """
    so = settings.storage_options()
    async with database.reading() as session:
        keys = await base_registry.locations_in(session, bucket)
    for key in keys:
        location = key_uri("s3", key)
        await before_each_change()
        async with database.writing() as session:
            named = data_directories.recorded_directories(await base_registry.record_at(session, location))
            held = await _hold(session, location, warehouse_id=warehouse_id) if named else None
            # The row of a table whose change is unfinished does not keep the record: the table's bytes go with the bucket.
            standing = held or await at_path(session, location)
        forget = partial(base_registry.forget_base_record, database, location, uuid=standing.uuid if standing else None, storage_options=so)
        if held is None:
            if await run_in_threadpool(forget):
                yield 0
            continue
        still_held = partial(from_thread.run, _keep_holding, database, held, before_each_change)
        ending = partial(directory_endings.decide_and_delete, database, location, table_uuid=held.uuid, storage_options=so, before_each_delete=still_held)
        try:
            yield (await run_in_threadpool(ending)).files
            async with database.writing() as session:
                # Those at the location stay until the bucket is emptied.
                await locked_locations.forget(session, await locked_locations.hold_on_directories_of(session, held.uuid))
            await run_in_threadpool(forget)
            await _give_back(database, held)
        except Exception:
            with suppress(LanceNamespaceError):
                await _give_back(database, held)
            raise


async def _keep_holding(database: Database, held: TableRow, before_each_change: Callable[[], Awaitable[None]]) -> None:
    """Restart the lease of the row, or stop the delete of its directories when the catalog has ended it.

    Raises:
        ServiceUnavailableError: The row is gone, so another table may hold the directories now. Or the catalog's database
            did not answer.
        AttemptTakenOverError: `before_each_change` found that another delete took this one over.
    """
    await before_each_change()
    async with database.writing() as session:
        if not await table_rows.renew(session, table_uuid=held.uuid, step="deregister", by=str(held.owed_by)):
            raise ServiceUnavailableError(f"one step of the delete at {held.path!r} outlasted {LEASE}, so its hold there ended; delete the warehouse again")


async def _give_back(database: Database, held: TableRow) -> None:
    async with database.writing() as session:
        await table_rows.end(session, table_uuid=held.uuid, step="deregister", by=str(held.owed_by))


async def _hold(session: AsyncSession, location: str, *, warehouse_id: str) -> TableRow:
    """Give the record at `location` a row to hold its data directories with, while they are ended.

    The row owes a deregister, so the catalog ends it and keeps the record if this request stops.

    Raises:
        ConcurrentModificationError: A row stands there already, or another claim held an overlapping place past the wait.
    """
    table_uuid = str(uuid4())
    held = await table_rows.hold_unidentified(session, location, table_uuid=table_uuid, name=f"{warehouse_id}${table_uuid}", by=uuid4().hex)
    if held is None:
        raise ConcurrentModificationError(
            f"a change of a table in warehouse {warehouse_id!r} is not finished, and the table has data in another bucket. The catalog finishes "
            "the change on its own; delete the warehouse again after that"
        )
    return held

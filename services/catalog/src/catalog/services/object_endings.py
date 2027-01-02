"""Deletes what the catalog's database keeps for an object that has ended.

A table's contract, commit turns, history holds and commit records go with its row, through their foreign keys. A
maintenance policy has no foreign key, so it is deleted here, after the row and in the same transaction: a request that is
setting a policy holds the row until it commits, and this order makes the delete wait for it and then find the policy.
"""

from functools import partial
from typing import TYPE_CHECKING, Literal

from fastapi.concurrency import run_in_threadpool

from catalog.services import ended_sources, namespace_judgements, protections
from catalog.services import maintenance_policies as kept_policies
from lakehouse.events.owed_rows import owe_event
from lakehouse.records import trash
from lakehouse.records.base_registry import forget_base_record


if TYPE_CHECKING:
    from sqlmodel.ext.asyncio.session import AsyncSession

    from catalog.core.config import CatalogStore
    from lakehouse.database import Database
    from lakehouse.events.cloud_events import CloudEvent


async def end_what_it_keeps(database: Database, kind: Literal["table", "namespace"], *, uuid: str, files_stay: bool) -> None:
    """Delete the object's rows, in a transaction of their own. The locks that hold on a table get places on its clones first.

    `files_stay` is false only where a table's files are known to be gone. Otherwise its locks are kept on them.

    A caller that holds the table's history may keep holding it: the hold goes with the table's row.

    Raises:
        ConcurrentModificationError: Another request held a lock's place or the row of a clone past the wait; no row was
            deleted.
        ServiceUnavailableError: The catalog's database did not answer; no row was deleted.
        CommitOutcomeUnknownError: The rows' delete may have applied.
    """
    async with database.writing() as session:
        await _end_rows(session, kind, uuid=uuid, files_stay=files_stay)


async def end_judged_namespace(database: Database, *, uuid: str, by: str) -> bool:
    """Delete the rows of a namespace the drift repair found gone, while the repair's claim on it still holds.

    Returns:
        False where the claim of `by` was withdrawn, and nothing was deleted. The namespace may have been renamed since.

    Raises:
        ServiceUnavailableError: The catalog's database did not answer; nothing was deleted.
        CommitOutcomeUnknownError: The row's delete may have applied.
    """
    async with database.writing() as session:
        if not await namespace_judgements.end_claimed(session, uuid, by=by):
            return False
        await kept_policies.forget_policy(session, "namespace", uuid)
    return True


async def end_trashed(
    settings: CatalogStore, database: Database, record: trash.TrashRecord, *, kind: trash.TrashKind, uuid: str, announced: CloudEvent | None = None
) -> None:
    """Delete a trashed object's base record and then its rows. It may be called again after a failure.

    `announced` is owed to the bus in the transaction that deletes the rows, so the two happen together or not at all.

    A caller that deletes the object's bytes does so before this call, since the rows name the directories.

    Raises:
        ConcurrentModificationError: As `end_what_it_keeps`; the row stands.
        ServiceUnavailableError: The catalog's database did not answer; the row stands.
        CommitOutcomeUnknownError: A delete of rows may have applied.
        StorageError: The store refused a read or a write, or did not answer it.
    """
    if record.location:
        # Before the row, which keeps the location taken. This deletes the tag a clone holds on each source table, and if
        # that fails, a clone registered at the same location would share the old tag's name.
        await run_in_threadpool(partial(forget_base_record, database, record.location, uuid=uuid, storage_options=settings.storage_options()))
    async with database.writing() as session:
        ended = await _end_rows(session, kind, uuid=uuid, files_stay=False)
        # Of two endings of one object only the one that deletes its row tells of it.
        if ended and announced is not None:
            await owe_event(session, announced, topic="control")


async def _end_rows(session: AsyncSession, kind: Literal["table", "namespace"], *, uuid: str, files_stay: bool) -> bool:
    """Delete the object's row and its policy; whether there was a row."""
    if kind == "table":
        # A deregister has deleted the row with its step by now, and only the policy is left.
        ended = await ended_sources.has_row(session, uuid) and await ended_sources.end_table_row(session, uuid, files_stay=files_stay)
    else:
        ended = await protections.forget_namespace(session, uuid)
    await kept_policies.forget_policy(session, kind, uuid)
    return ended

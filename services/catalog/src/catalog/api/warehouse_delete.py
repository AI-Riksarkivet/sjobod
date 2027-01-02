"""The delete of a warehouse, once its caller may change it: the checks, the removal of what it holds step by step, and the events."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from functools import partial

from anyio import from_thread
from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from lance_namespace import (
    ConcurrentModificationError,
    DropNamespaceRequest,
    InternalError,
    LanceNamespace,
    LanceNamespaceError,
    NamespaceNotEmptyError,
    NamespaceNotFoundError,
    TableNotFoundError,
)
from pydantic import BaseModel, ConfigDict, SkipValidation
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.api import lock_release, lock_steps
from catalog.api.announcing import Announcer, Filing
from catalog.api.authz import hierarchy, object_grants, objects
from catalog.api.authz.context import AuthzContext
from catalog.api.dependencies import ObjectUuids, namespace_for_root
from catalog.api.security import Caller, actor_of
from catalog.core import native
from catalog.core.identifiers import parse_identifier
from catalog.core.lineage_emit import DEREGISTER_TABLE
from catalog.core.store_endpoint import names_the_estate_store, require_estate_store
from catalog.schemas import DeleteWarehouseResponse
from catalog.services import (
    declaration,
    delete_runs,
    ended_sources,
    kept_directories,
    locked_locations,
    locks,
    namespace_subtrees,
    project_gates,
    protections,
    request_lease,
    table_rows,
    trashing,
    warehouse_removal,
    warehouses,
)
from catalog.services.announcement_intents import Announcement, ControlMessage, Unregistered, WarehouseEnded, unidentified_table_deregistered
from catalog.services.events_owed import OwedEvent
from catalog.services.governed_object import GovernedObject
from catalog.services.owed_control import CatalogControl
from catalog.services.registries import GIT
from catalog.services.row_holds import AttemptTakenOverError, DeleteRun
from catalog.services.row_locks import waiting_at_most
from lakehouse.database import Database
from lakehouse.events.control_events import CatalogControlEvent
from lakehouse.events.lineage_events import DatasetUuids
from lakehouse.governed import fga_ids, fga_writes
from lakehouse.governed.door_caller import caller_subject
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.problems.ns_errors import PartiallyAppliedError, status_for
from lakehouse.records.table_rows import TableRow
from lakehouse.records.trash import TrashRecord
from lakehouse.records.warehouse_records import WarehouseRecord, WarehouseStatus
from lakehouse.storage.options import StorageOptions


log = logging.getLogger(__name__)


class DeleteAsked(BaseModel):
    """What a warehouse delete request asks for."""

    model_config = ConfigDict(frozen=True)

    warehouse_id: str
    cascade: bool
    purge_bucket: bool
    force: bool


class _WarehouseDelete(BaseModel):
    """A delete that passed every check: what it removes, and the attempt that runs it."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    warehouse_id: str
    project: str
    bucket: str
    #: As it was when the delete was planned.
    status: WarehouseStatus
    purge_bucket: bool
    force: bool
    so: StorageOptions
    run: DeleteRun
    subtrees: list[warehouse_removal.NamespaceSubtree]
    trashed: list[TrashRecord]
    lost: list[TableRow]
    bucket_missing: bool
    in_estate_store: bool
    #: `None` where no lock lies in the warehouse.
    lifting: SkipValidation[lock_steps.Settling | None]

    @property
    def database(self) -> Database:
        """The database that holds the rows of the warehouse and its objects."""
        return self.run.database


#: A table's name and uuid, `None` for one that has none. A lost table and one made after it can share the name.
type _TableKey = tuple[tuple[str, ...], str | None]


class _DeleteAnnouncements(BaseModel):
    """The events a delete files before it changes anything."""

    model_config = ConfigDict(frozen=True)

    #: One per table the delete means to detach.
    detached: dict[_TableKey, Announcement]
    planned: CatalogControlEvent
    deleted: Announcement


class _Landed(BaseModel):
    """What a delete has removed so far."""

    model_config = ConfigDict(frozen=True)

    namespaces_dropped: list[str] = []
    tables_removed: list[str] = []
    trash_ended: list[str] = []
    revoked: int = 0
    #: Whether the warehouse's own entry left its index. No namespace can be created in it without one.
    entry_removed: bool = False
    #: Whether the end of a trashed table, or of a base record in the bucket, has begun. The other fields need not show it.
    ending_begun: bool = False
    bucket_purged: bool = False
    purged: int = 0

    def added(self, step: _Landed) -> _Landed:
        """This and what the step removed."""
        return _Landed(
            namespaces_dropped=[*self.namespaces_dropped, *step.namespaces_dropped],
            tables_removed=[*self.tables_removed, *step.tables_removed],
            trash_ended=[*self.trash_ended, *step.trash_ended],
            revoked=self.revoked + step.revoked,
            entry_removed=self.entry_removed or step.entry_removed,
            ending_begun=self.ending_begun or step.ending_begun,
            bucket_purged=self.bucket_purged or step.bucket_purged,
            purged=self.purged + step.purged,
        )


class _Step(BaseModel):
    """One step of a delete that landed, with the table it detached, to be announced."""

    model_config = ConfigDict(frozen=True)

    landed: _Landed
    detached: _TableKey | None = None
    #: The event of the warehouse's end, on the last step.
    owed: OwedEvent | None = None


class _DeletePlan(BaseModel):
    """What a delete removes. `ns_conn` is `None` for a warehouse in another store, which is never opened."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    ns_conn: SkipValidation[LanceNamespace | None]
    subtrees: list[warehouse_removal.NamespaceSubtree]
    trashed: list[TrashRecord]
    #: The tables the catalog has rows for and the warehouse's index does not name: all of them when `bucket_missing`.
    lost: list[TableRow]
    #: The store said that the warehouse's bucket does not exist.
    bucket_missing: bool
    #: The warehouse is in the estate's own store.
    in_estate_store: bool


async def carry_out(
    record: WarehouseRecord,
    asked: DeleteAsked,
    *,
    request: Request,
    context: AuthzContext,
    database: Database,
    announcer: Announcer,
    uuids: ObjectUuids,
    control: CatalogControl,
) -> DeleteWarehouseResponse:
    """Delete the warehouse as asked, for a caller who may change it.

    Raises:
        PartiallyAppliedError: The delete failed half way. The error lists what was removed.
        ConcurrentModificationError: The warehouse or something in it changed meanwhile, or another request creates or deletes it.
        LanceNamespaceError: The warehouse is protected or holds something the request does not remove, and nothing changed.
    """
    so = context.settings.storage_options()
    warehouse_id = asked.warehouse_id
    # Planned once before the mark, for its refusals alone: a process that dies leaves its mark, and creates are refused under it.
    planned = await _planned(record, asked, request=request, context=context, database=database)
    lifting = None
    # No lock can be shown to hold for a table without a uuid, nor its files be kept under one.
    if not any(subtree.unidentified for subtree in planned.subtrees):
        lifting = await _what_lifts_its_locks(record, context=context, database=database, control=control)
    run = await _start_delete(database, record, by=caller_subject(context.token), purging=asked.purge_bucket, released=lifting is not None)
    async with run.handed_back_on_failure():
        # Planned again, since a create or a rename may have finished before the mark kept them out.
        plan = await _planned(record, asked, request=request, context=context, database=database, run=run)
        delete = _WarehouseDelete(
            warehouse_id=warehouse_id,
            project=record.project,
            bucket=record.bucket,
            status=record.status,
            purge_bucket=asked.purge_bucket,
            force=asked.force,
            so=so,
            run=run,
            subtrees=plan.subtrees,
            trashed=plan.trashed,
            lost=plan.lost,
            bucket_missing=plan.bucket_missing,
            in_estate_store=plan.in_estate_store,
            lifting=lifting,
        )
        announced = await _what_the_delete_announces(delete, announcer=announcer, token=context.token, uuids=uuids)
        async with announcer.announcing(
            door="delete_warehouse", target=fga_ids.warehouse_object(warehouse_id), announcements=[*announced.detached.values(), announced.deleted]
        ) as filing:
            steps = _cascade_the_delete(delete, plan.ns_conn, context=context, owe=partial(_owe_the_end, filing=filing, announced=announced))
            landed, owed = await _run_the_cascade(steps, delete, announced=announced, filing=filing)

            log.info(
                "warehouse_deleted",
                extra={
                    "warehouse": warehouse_id,
                    "project": delete.project,
                    "bucket": delete.bucket,
                    "namespaces_dropped": landed.namespaces_dropped,
                    "tables_removed": landed.tables_removed,
                    "trash_ended": landed.trash_ended,
                    "tuples_revoked": landed.revoked,
                    "bucket_missing": delete.bucket_missing,
                    "bucket_purged": asked.purge_bucket,
                    "objects_purged": landed.purged,
                    "forced": asked.force,
                },
            )
            await filing.sent(owed)
    return DeleteWarehouseResponse(
        id=warehouse_id,
        bucket=delete.bucket,
        namespaces_dropped=landed.namespaces_dropped,
        tables_removed=landed.tables_removed,
        tuples_revoked=landed.revoked,
        bucket_missing=delete.bucket_missing,
        bucket_purged=asked.purge_bucket,
        objects_purged=landed.purged,
    )


async def _what_lifts_its_locks(record: WarehouseRecord, *, context: AuthzContext, database: Database, control: CatalogControl) -> lock_steps.Settling | None:
    """What the delete lifts the locks in the warehouse with. `None` where none lies there, or the caller may not release them."""
    async with database.reading() as session:
        if not await locks.names_in_or_left_in(session, record.id, project=record.project, bucket=record.bucket):
            return None
    # The warehouse has the right from its project alone, and loses that link when it is deleted, or before a delete that
    # stopped is sent again.
    begun = record.deleted_at is not None or record.deleting_by is not None
    container = fga_ids.project_object(record.project) if begun else fga_ids.warehouse_object(record.id)
    return await lock_release.released_by(context, database, control, container=container)


async def _start_delete(database: Database, record: WarehouseRecord, *, by: str, purging: bool, released: bool) -> DeleteRun:
    """Mark the warehouse as being deleted, before anything is removed, so that no create or other delete touches it.

    A table that is being renamed has neither of its names for a moment, so the delete would miss it, and would remove the
    namespace that the rename needs if it is undone. The mark waits for a rename that is being recorded, and is then not set.

    Raises:
        ConcurrentModificationError: The warehouse changed since it was read, another request is creating or deleting it, or a
            table in it is being renamed.
        ContainerHoldsError: The locks are not `released`, and one lies in the warehouse, the trash included, or on files in
            its bucket.
    """
    attempt = delete_runs.new_attempt()
    async with database.writing() as session, waiting_at_most(session, what=f"warehouse {record.id!r}"):
        if await warehouses.mark_deleting(session, record, by=by, purging=purging, attempt=attempt) is None:
            raise ConcurrentModificationError(
                f"warehouse {record.id!r} changed while it was deleted, a create of it is under way, or another delete of it runs; retry"
            )
        # One that a stopped request left is no obstacle after its lease: `lost_tables` finds the table by it.
        if (renaming := await table_rows.renaming_beneath(session, record.id, within=request_lease.LEASE)) is not None:
            raise ConcurrentModificationError(
                f"cannot delete warehouse {record.id!r}: the rename of table {renaming} is unfinished; retry, and if its request stopped, the delete "
                "goes through after about 15 minutes"
            )
        # The locks are named and not their places, whose names a lock may hide from the caller.
        if not released and (lying := await locks.names_in_or_left_in(session, record.id, project=record.project, bucket=record.bucket)):
            raise hierarchy.ContainerHoldsError(
                f"cannot delete warehouse {record.id!r}: locks lie in it ({', '.join(lying)}); a manager of each lock lifts it first", holds=lying
            )
    return DeleteRun(kind="warehouse", object_id=record.id, attempt=attempt, database=database, set_the_mark=record.deleting_by is None)


async def _owe_the_end(session: AsyncSession, landed: _Landed, *, filing: Filing, announced: _DeleteAnnouncements) -> OwedEvent | None:
    """Record the event of the warehouse's end, with what was really dropped and purged, under the planned event's id."""
    planned = announced.planned
    actual = planned.model_copy(update={"extra": {**planned.extra, "namespaces_dropped": landed.namespaces_dropped, "objects_purged": landed.purged}})
    return await filing.owe(session, announced.deleted.model_copy(update={"message": ControlMessage(event=actual)}))


async def _run_the_cascade(
    steps: AsyncGenerator[_Step], delete: _WarehouseDelete, *, announced: _DeleteAnnouncements, filing: Filing
) -> tuple[_Landed, OwedEvent | None]:
    """Run the steps of a delete and announce each table it detaches. Answers what landed and the event owed for the end.

    Raises:
        PartiallyAppliedError: A step failed after others landed, or in a way that may have landed itself.
        AttemptTakenOverError: Another request runs the delete now.
        LanceNamespaceError: A check refused the first step, and nothing changed.
    """
    landed = _Landed()
    owed: OwedEvent | None = None
    try:
        async with aclosing(steps):
            async for step in steps:
                landed = landed.added(step.landed)
                owed = step.owed or owed
                await _announce_a_detached_table(step, announced=announced, filing=filing)
    except Exception as exc:
        if isinstance(exc, fga_writes.RevokeInterruptedError):
            landed = landed.added(_Landed(revoked=len(exc.removed)))
        if isinstance(exc, AttemptTakenOverError):
            log.warning("warehouse_delete_taken_over", extra={"warehouse": delete.warehouse_id, "landed": landed.model_dump()})
            raise
        if _a_refusal(exc) and landed == _Landed():
            delete.run.changed_nothing()
            raise
        raise _partially_deleted(landed, delete, exc) from exc
    return landed, owed


def _a_refusal(exc: BaseException) -> bool:
    """Whether a check refused the step before it changed anything, and no store or landed step failed."""
    return isinstance(exc, LanceNamespaceError) and not isinstance(exc, request_lease.ChangeLanded) and status_for(int(exc.code)) < 500


async def _announce_a_detached_table(step: _Step, *, announced: _DeleteAnnouncements, filing: Filing) -> None:
    """Announce the table the step detached, if it detached one."""
    if step.detached is not None:
        await filing.send(announced.detached[step.detached])


async def _planned(
    record: WarehouseRecord, asked: DeleteAsked, *, request: Request, context: AuthzContext, database: Database, run: DeleteRun | None = None
) -> _DeletePlan:
    """Plan the delete, telling the caller to retry when another request removes what is being read. `run` is this delete's own attempt.

    Another delete may remove a listed table before it is described, or a manifest or the bucket itself before it is read.
    The last two look like a failure of the store (`InternalError` or `OSError`), so the warehouse's row decides which it was.

    Raises:
        ConcurrentModificationError: The warehouse or something in it was removed or changed meanwhile.
    """
    try:
        return await _plan_the_delete(record, asked, request=request, context=context, database=database)
    except (TableNotFoundError, NamespaceNotFoundError) as exc:
        raise ConcurrentModificationError(f"warehouse {record.id!r} changed while it was deleted; retry") from exc
    except (InternalError, OSError) as exc:
        async with database.reading() as session:
            changed = await warehouses.changed_under_its_delete(session, record, attempt=run.attempt if run is not None else None)
        if changed:
            raise ConcurrentModificationError(f"warehouse {record.id!r} changed while it was deleted, or another delete of it runs; retry") from exc
        raise


async def _plan_the_delete(record: WarehouseRecord, asked: DeleteAsked, *, request: Request, context: AuthzContext, database: Database) -> _DeletePlan:
    """Run every check of a delete before anything changes, and list what it removes.

    The refusals name what the warehouse holds, so the caller must already be authorized.
    """
    settings = context.settings
    warehouse_id = asked.warehouse_id
    hierarchy.require_not_protected(protected=record.protected, kind="warehouse", obj_id=warehouse_id, force=asked.force)
    async with database.reading() as session:
        await project_gates.refuse_to_end_above(session, [warehouse_id])

    # A warehouse in another store cannot be opened, so only its record goes.
    in_estate_store = names_the_estate_store(record.endpoint, estate=settings.s3_endpoint)
    # The store is asked before Lance opens the bucket, since Lance words a missing bucket and an unreachable store alike.
    bucket_missing = in_estate_store and await run_in_threadpool(warehouses.bucket_is_missing, record.bucket, settings.storage_options())
    # A new connection, since an older one fails on every read once its bucket was deleted and made again.
    opened = in_estate_store and not bucket_missing
    ns_conn = await namespace_for_root(request, settings, record.root_uri, endpoint=record.endpoint or None, renewed=True) if opened else None
    held = await warehouse_removal.namespaces_in(ns_conn, warehouse_id) if ns_conn is not None else []
    if held and not asked.cascade:
        raise hierarchy.ContainerHoldsError(
            f"warehouse '{warehouse_id}' still holds {len(held)} namespace(s): {', '.join(held)}. "
            f"Drop them first, or pass ?cascade=true to drop exactly those with the warehouse.",
            holds=list(held),
        )

    if asked.purge_bucket:
        warehouse_removal.require_bucket_purgeable(settings, record)

    # For a warehouse in another store, a cascade would send the estate's key to that host and a purge would empty the
    # estate's own bucket of the same name. A plain delete touches no store, and is how such a warehouse is removed.
    if asked.cascade or asked.purge_bucket:
        require_estate_store(record.endpoint, estate=settings.s3_endpoint, subject=f"warehouse {warehouse_id!r}")

    subtrees = await _cascade_subtrees(ns_conn, held, database=database, force=asked.force) if ns_conn is not None else []
    lost = await warehouse_removal.lost_tables(ns_conn, database, warehouse_id, subtrees=subtrees) if in_estate_store else []
    if in_estate_store:
        await _require_the_lost_may_go(lost, asked, subtrees=subtrees, bucket_missing=bucket_missing, context=context, database=database)
    async with database.reading() as session:
        trashed = await warehouses.trash_owned_by(session, warehouse_id)
    if not asked.cascade:
        _require_no_trash_to_give_up(record, trashed)
    # In a bucket that does not exist, no byte is left for a clone to read or for maintenance to delete.
    if asked.purge_bucket and not bucket_missing:
        await warehouse_removal.require_no_outside_clones(ns_conn, settings, subtrees=subtrees, lost=lost, trashed=trashed)
    elif not bucket_missing:
        _require_no_bytes_awaiting_the_purge(warehouse_id, trashed, status=record.status)
    return _DeletePlan(ns_conn=ns_conn, subtrees=subtrees, trashed=trashed, lost=lost, bucket_missing=bucket_missing, in_estate_store=in_estate_store)


async def _cascade_subtrees(ns: LanceNamespace, held: list[str], *, database: Database, force: bool) -> list[warehouse_removal.NamespaceSubtree]:
    """List everything in the warehouse's namespaces, and refuse when any of it is protected and `force` is not set.

    All of it is listed and checked before anything is removed. A namespace that went since is kept with an empty subtree, so
    that the delete still ends the records the catalog holds for it.
    """
    subtrees: list[warehouse_removal.NamespaceSubtree] = []
    for name in held:
        segments = parse_identifier(name)
        try:
            namespace = await objects.standing(ns, database, "namespace", segments=segments)
            listed = await run_in_threadpool(namespace_subtrees.collect_descendants, ns, segments)
        except NamespaceNotFoundError:
            subtrees.append(warehouse_removal.NamespaceSubtree(segments=segments, uuid=None, descendants=[], unidentified=[]))
            continue
        found = await objects.identify_descendants(ns, database, listed)
        subtrees.append(
            warehouse_removal.NamespaceSubtree(segments=segments, uuid=namespace.uuid, descendants=found.identified, unidentified=found.unidentified)
        )
    doomed = [item for subtree in subtrees for item in subtree.guarded]
    await hierarchy.require_descendants_unprotected(database, doomed, force=force)
    return subtrees


async def _require_the_lost_may_go(
    lost: list[TableRow],
    asked: DeleteAsked,
    *,
    subtrees: list[warehouse_removal.NamespaceSubtree],
    bucket_missing: bool,
    context: AuthzContext,
    database: Database,
) -> None:
    """Refuse the delete over what the catalog records in the warehouse and the bucket's index does not name.

    A lost namespace has no row that keeps its name, so it is named by its uuid. While the bucket exists it does not hold a
    plain delete: it is then what an unfinished drop of the namespace left, whose grants the delete ends.

    Raises:
        ContainerHoldsError: Without `cascade`, there are lost tables, or lost namespaces and no bucket.
        ProtectedTableError: Without `force`, a lost table is protected.
        ProtectedContainerError: Without `force`, a lost namespace is protected.
    """
    listed = {item.uuid for subtree in subtrees for item in subtree.guarded}
    beneath = await object_grants.namespaces_beneath(context, database, fga_ids.warehouse_object(asked.warehouse_id))
    namespaces = [uuid for uuid in beneath if uuid not in listed]
    named = [table.name for table in lost] or [fga_ids.namespace_object(uuid) for uuid in namespaces if bucket_missing]
    if named and not asked.cascade:
        raise hierarchy.ContainerHoldsError(
            f"the catalog records {len(named)} object(s) in warehouse '{asked.warehouse_id}' that its bucket "
            f"{'does not hold, since it does not exist' if bucket_missing else 'no longer lists'}: {', '.join(named)}. "
            "Pass ?cascade=true to remove them with the warehouse.",
            holds=named,
        )
    doomed = [GovernedObject(kind="table", segments=table.segments, uuid=table.uuid) for table in lost]
    await hierarchy.require_descendants_unprotected(database, doomed, force=asked.force)
    async with database.reading() as session:
        armed = await protections.armed_among(session, namespaces)
    for uuid in sorted(armed):
        hierarchy.require_not_protected(protected=True, kind="namespace", obj_id=uuid, force=asked.force)


def _require_no_trash_to_give_up(record: WarehouseRecord, trashed: Sequence[TrashRecord]) -> None:
    """Refuse a delete while the trash holds something that could be restored, or anything at all for one git declares.

    Raises:
        HeldInTrashError: The trash holds such objects, named in `holds`.
    """
    declared = record.managed_by == GIT
    waiting = sorted({entry.id for entry in trashed if declared or entry.is_restorable})
    if not waiting:
        return
    way_out = (
        "Its delete ends an empty warehouse: purge or undrop them first, or release the warehouse to its own doors."
        if declared
        else "Undrop them first, or pass ?cascade=true to end their recovery with the warehouse."
    )
    raise hierarchy.HeldInTrashError(
        f"warehouse '{record.id}'{' is declared in git and' if declared else ''} still holds {len(waiting)} dropped object(s) in its trash: "
        f"{', '.join(waiting)}. {way_out}",
        holds=waiting,
    )


def _require_no_bytes_awaiting_the_purge(warehouse_id: str, trashed: Sequence[TrashRecord], *, status: WarehouseStatus) -> None:
    """Refuse a delete that keeps the bucket while data of dropped tables is still to be deleted from it.

    Nothing would delete that data once the warehouse is gone, and a later register could attach it. Maintenance leaves
    the data of a deactivated warehouse alone, so there the caller is told to activate it.

    Raises:
        BytesAwaitingPurgeError: Such data is left. `holds` names the tables.
    """
    waiting = sorted(entry.id for entry in trashed if entry.is_residue)
    if waiting:
        way_out = (
            "Maintenance deletes nothing while the warehouse is deactivated: activate it and retry once they are gone"
            if status is WarehouseStatus.DEACTIVATED
            else "Retry once they are gone"
        )
        raise hierarchy.BytesAwaitingPurgeError(
            f"warehouse '{warehouse_id}' still holds the bytes of {len(waiting)} destroyed table(s), which maintenance has yet to delete: "
            f"{', '.join(waiting)}. {way_out}, or pass ?purge_bucket=true to delete them with the bucket.",
            holds=waiting,
        )


async def _what_the_delete_announces(delete: _WarehouseDelete, *, announcer: Announcer, token: Caller | None, uuids: ObjectUuids) -> _DeleteAnnouncements:
    """The events of a delete, built while what they name still exists.

    Nothing tells who ended a table, so when this request stops and another ends one of the tables, both are announced.
    """
    detached: dict[_TableKey, Announcement] = {}
    for subtree in delete.subtrees:
        for item in subtree.descendants:
            if item.kind == "table":
                detached[tuple(item.segments), item.uuid] = Announcement(
                    evidence=Unregistered(segments=item.segments, uuid=item.uuid, location=item.location),
                    message=announcer.marker(
                        item.segments,
                        author=token.subject if token is not None else None,
                        operation=DEREGISTER_TABLE,
                        uuids=await uuids.table(item.segments, uuid=item.uuid),
                    ),
                )
        for table in subtree.unidentified:
            detached[tuple(table.segments), None] = unidentified_table_deregistered(table.segments, location=table.location, actor=actor_of(token))
    for table in delete.lost:
        # The namespace's uuid was kept in the bucket.
        detached[tuple(table.segments), table.uuid] = Announcement(
            evidence=Unregistered(segments=table.segments, uuid=table.uuid, location=warehouse_removal.location_of(table)),
            message=announcer.marker(
                table.segments,
                author=token.subject if token is not None else None,
                operation=DEREGISTER_TABLE,
                uuids=DatasetUuids(table_uuid=table.uuid),
            ),
        )
    planned = CatalogControlEvent(
        action="warehouse_deleted",
        object_type="warehouse",
        object_id=fga_ids.warehouse_object(delete.warehouse_id),
        actor=actor_of(token),
        extra={
            "project": delete.project,
            "bucket": delete.bucket,
            "namespaces_dropped": [fga_ids.canonical_object_id(namespace) for subtree in delete.subtrees for namespace in subtree.namespaces],
            "bucket_purged": delete.purge_bucket,
            "objects_purged": 0,
        },
    )
    deleted = Announcement(evidence=WarehouseEnded(warehouse=delete.warehouse_id), message=ControlMessage(event=planned))
    return _DeleteAnnouncements(detached=detached, planned=planned, deleted=deleted)


async def _cascade_the_delete(
    delete: _WarehouseDelete, ns_conn: LanceNamespace | None, *, context: AuthzContext, owe: Callable[[AsyncSession, _Landed], Awaitable[OwedEvent | None]]
) -> AsyncGenerator[_Step]:
    """Remove what the warehouse holds, then its grants and its row, yielding each step as it lands.

    `owe` records the event of the end, given what landed before it, in the transaction that ends the row.
    """
    so_far = _Landed()
    async with aclosing(_empty_the_warehouse(delete, ns_conn, context=context)) as emptying:
        async for step in emptying:
            so_far = so_far.added(step.landed)
            yield step
    # The row goes last, since the request is sent again by its id to finish a delete that failed. The grants go in the same
    # transaction, so that none a create writes meanwhile outlives the delete.
    revoked = 0
    owed: OwedEvent | None = None
    try:
        async with delete.database.writing() as session, waiting_at_most(session, what=f"warehouse {delete.warehouse_id!r}"):
            if not await warehouses.hold_for_ending(session, delete.warehouse_id, delete.run.attempt):
                raise delete.run.taken_over()
            await _require_nothing_dropped_since_the_plan(session, delete)
            await _require_no_table_left(session, delete)
            await delete.run.require_running_in(session)
            revoked = await object_grants.revoke_removed_object(context, delete.database, fga_ids.warehouse_object(delete.warehouse_id))
            await (warehouses.remove if delete.purge_bucket else warehouses.mark_deleted)(session, delete.warehouse_id, delete.run.attempt)
            await declaration.forget_grants_on(session, fga_ids.warehouse_object(delete.warehouse_id))
            if delete.purge_bucket and not delete.bucket_missing:
                # With the row, which reserves the bucket's name: until then nobody can put other files there.
                await locked_locations.forget(session, await locked_locations.hold_within(session, [delete.bucket]))
            owed = await owe(session, so_far)
    except Exception:
        # The grants are gone although the transaction failed, so the answer counts them.
        if revoked:
            yield _Step(landed=_Landed(revoked=revoked))
        raise
    yield _Step(landed=_Landed(revoked=revoked), owed=owed)


async def _require_nothing_dropped_since_the_plan(session: AsyncSession, delete: _WarehouseDelete) -> None:
    """Refuse to end the warehouse when something of it was dropped while the delete ran.

    Its trash entry would outlive the warehouse, and its data would never be deleted. The answer is final only in the
    transaction that ends the warehouse's row, with the row held.

    Raises:
        BytesAwaitingPurgeError: The delete keeps the bucket, and data of a dropped table is still to be deleted.
        ConcurrentModificationError: Something was dropped. The request sent again removes it with the rest.
    """
    dropped = await warehouses.trash_owned_by(session, delete.warehouse_id)
    if not delete.purge_bucket and not delete.bucket_missing:
        _require_no_bytes_awaiting_the_purge(delete.warehouse_id, dropped, status=delete.status)
    if dropped:
        raise ConcurrentModificationError(f"{len(dropped)} object(s) of warehouse {delete.warehouse_id!r} were dropped while it was deleted; retry")


async def _require_no_table_left(session: AsyncSession, delete: _WarehouseDelete) -> None:
    """Refuse to end the warehouse while a table in it still has its row, which nothing would find afterwards.

    A table that owes a step does not count: the catalog's timer ends it once its warehouse is deleted. Neither do the
    tables of a warehouse in another store, whose delete takes only the record.

    Raises:
        ConcurrentModificationError: A table came or changed while the delete ran. The request sent again removes it.
    """
    if delete.in_estate_store and (left := await table_rows.standing_beneath(session, delete.warehouse_id)):
        raise ConcurrentModificationError(f"{len(left)} table(s) of warehouse {delete.warehouse_id!r} changed while it was deleted; retry")


async def _empty_the_warehouse(delete: _WarehouseDelete, ns_conn: LanceNamespace | None, *, context: AuthzContext) -> AsyncGenerator[_Step]:
    """Remove the trash, the namespaces and tables, and the bucket when asked, yielding each step as it lands.

    `require_running` comes before every change. A request that lost the delete to another must not touch a warehouse that
    was created again since.
    """
    for entry in delete.trashed:
        async with aclosing(_end_trashed(entry, delete, context=context)) as ending:
            async for step in ending:
                yield step
    for table in delete.lost:
        # Its grants stay until the walks below, which find it by them.
        await delete.run.require_running()
        await warehouse_removal.end_lost_table(context.settings, delete.database, table, force=delete.force)
        yield _Step(landed=_Landed(tables_removed=[table.name]), detached=(tuple(table.segments), table.uuid))
    if ns_conn is not None:
        async with aclosing(_remove_every_subtree(delete, ns_conn, context=context)) as removing:
            async for step in removing:
                yield step
        # Asked again when the row ends. Asked here too, so that the refusal comes while the warehouse is still whole.
        async with delete.database.reading() as session:
            await _require_nothing_dropped_since_the_plan(session, delete)
        await delete.run.require_running()
        yield _Step(landed=_Landed(entry_removed=await _drop_its_own_entry(delete, ns_conn)))
    # A namespace that an earlier attempt removed is found only through its link to this warehouse, which goes with the
    # warehouse's own grants.
    ended = {fga_ids.namespace_object(subtree.uuid) for subtree in delete.subtrees if subtree.uuid is not None}
    for orphan in await object_grants.orphaned_children(context, delete.database, fga_ids.warehouse_object(delete.warehouse_id), ended=ended):
        async with aclosing(_end_subtree_grants(delete, context=context, root_uuid=orphan, removed=[])) as ending:
            async for step in ending:
                yield step

    if delete.lost:
        # The namespaces' walks above ended the tables their edges name, and so keep a table findable until its grants are
        # gone. This ends what is left: a table no edge names, and every table's records when authorization is off.
        removed = [GovernedObject(kind="table", segments=table.segments, uuid=table.uuid) for table in delete.lost]
        async with aclosing(_end_subtree_grants(delete, context=context, root_uuid=None, removed=removed)) as ending:
            async for step in ending:
                yield step
        # The index does not name a lost namespace, so those that are told are the ones the lost tables were named in.
        names = {fga_ids.canonical_object_id(table.segments[:depth]) for table in delete.lost for depth in range(2, len(table.segments))}
        names -= {fga_ids.canonical_object_id(namespace) for subtree in delete.subtrees for namespace in subtree.namespaces}
        yield _Step(landed=_Landed(namespaces_dropped=sorted(names, key=lambda name: (-name.count(CATALOG_DELIMITER), name))))

    if delete.lifting is not None:
        async with aclosing(_lift_its_locks(delete, delete.lifting, by=caller_subject(context.token))) as lifting:
            async for step in lifting:
                yield step
    if delete.purge_bucket:
        async with aclosing(_purge(delete, context=context)) as purging:
            async for step in purging:
                yield step


async def _lift_its_locks(delete: _WarehouseDelete, lifting: lock_steps.Settling, *, by: str) -> AsyncGenerator[_Step]:
    """Lift each lock from the names of the namespaces that are gone.

    Call it after the tables have ended: an ending keeps the lock above a table on its files, unless it is being lifted.
    """
    async with delete.database.reading() as session:
        ending_later = await ended_sources.still_in(session, delete.warehouse_id)
    for table in ending_later:
        async with delete.database.writing() as session:
            await delete.run.require_running_in(session)
            await ended_sources.keep_its_locks(session, table)
    async with delete.database.writing() as session, waiting_at_most(session, what="a lock in the warehouse"):
        await delete.run.require_running_in(session)
        lifted = await locks.lift_from_names(session, delete.warehouse_id, by=by)
    if lifted:
        yield _Step(landed=_Landed(ending_begun=True))
    for place in lifted:
        await lock_steps.settle_place(lifting, None, place)


async def _purge(delete: _WarehouseDelete, *, context: AuthzContext) -> AsyncGenerator[_Step]:
    """Delete what the warehouse's tables kept in other buckets, then its bucket, yielding each step as it lands."""
    # A missing bucket's tables may still have data directories.
    kept = kept_directories.end_all(
        context.settings, delete.database, delete.bucket, warehouse_id=delete.warehouse_id, before_each_change=delete.run.require_running
    )
    async with aclosing(kept) as ending:
        async for files in ending:
            yield _Step(landed=_Landed(purged=files, ending_begun=True))
    # A bucket made since under the missing one's name is not this warehouse's to empty.
    if not delete.bucket_missing:
        still_running = partial(from_thread.run, delete.run.require_running)
        purged = await run_in_threadpool(partial(warehouses.purge_bucket, delete.bucket, delete.so, before_each_delete=still_running))
        yield _Step(landed=_Landed(purged=purged, bucket_purged=True))


async def _drop_its_own_entry(delete: _WarehouseDelete, ns_conn: LanceNamespace) -> bool:
    """Remove the warehouse's own entry from its index. `False` when an earlier attempt did.

    Raises:
        ContainerHoldsError: The index still holds tables, named in `holds`. The plan lists tables by their namespaces, so it
            misses one whose namespace is gone.
        NamespaceNotEmptyError: The index holds something else.
    """
    try:
        await run_in_threadpool(native.call, ns_conn, "drop_namespace", DropNamespaceRequest(id=[delete.warehouse_id]))
    except NamespaceNotFoundError:
        return False
    except NamespaceNotEmptyError as exc:
        async with delete.database.reading() as session:
            tables = [table.name for table in await table_rows.standing_beneath(session, delete.warehouse_id)]
        if not tables:
            raise
        raise hierarchy.ContainerHoldsError(
            f"warehouse {delete.warehouse_id!r} still holds {len(tables)} table(s): {', '.join(tables)}. Drop them, then delete it again",
            holds=tables,
        ) from exc
    return True


async def _remove_every_subtree(delete: _WarehouseDelete, ns_conn: LanceNamespace, *, context: AuthzContext) -> AsyncGenerator[_Step]:
    """Remove the warehouse's namespaces one after another with everything in them, yielding each step."""
    for subtree in delete.subtrees:
        async with aclosing(_remove_subtree(subtree, delete, ns_conn, context=context)) as removing:
            async for step in removing:
                yield step


async def _end_trashed(entry: TrashRecord, delete: _WarehouseDelete, *, context: AuthzContext) -> AsyncGenerator[_Step]:
    """End one object in the trash, its grants first, yielding each step as it lands."""
    await delete.run.require_running()
    if entry.kind == "table":
        async with delete.database.writing() as session, waiting_at_most(session, what=f"the locks over table {entry.id!r}"):
            await project_gates.begin_an_end(session, entry.uuid, warehouse=delete.warehouse_id)
            await trashing.mark_ending(session, entry.uuid)
        # No undrop gives the table back from here on, so a later failure must not be answered as a refusal, which lifts the
        # delete's mark.
        yield _Step(landed=_Landed(ending_begun=True))
    yield _Step(landed=_Landed(revoked=await object_grants.revoke_removed_object(context, delete.database, fga_ids.object_of(entry.kind, entry.uuid))))
    await delete.run.require_running()
    if entry.location:
        # Its files, its base record or a clone's tags go before its row does. If the delete fails in between, the answer
        # must not be a refusal: that lifts the delete's mark, and an undrop would give the table back without them.
        yield _Step(landed=_Landed(ending_begun=True))
    files = await warehouse_removal.forget_trashed(context.settings, delete.database, entry, purge=delete.purge_bucket, bucket_missing=delete.bucket_missing)
    yield _Step(landed=_Landed(trash_ended=[f"{entry.kind}:{entry.id}"], purged=files))


async def _remove_subtree(
    subtree: warehouse_removal.NamespaceSubtree, delete: _WarehouseDelete, ns_conn: LanceNamespace, *, context: AuthzContext
) -> AsyncGenerator[_Step]:
    """Remove one namespace of the warehouse with everything in it, yielding each step as it lands."""
    # A listed table that left before its turn is not added, so its records and grants stay.
    removed = [item for item in subtree.descendants if item.kind == "namespace"]
    for item in subtree.descendants:
        if item.kind != "table":
            continue
        await delete.run.require_running()
        if await warehouse_removal.detach_table(ns_conn, context.settings, delete.database, segments=item.segments, force=delete.force, table_uuid=item.uuid):
            removed.append(item)
            yield _Step(landed=_Landed(tables_removed=[fga_ids.canonical_object_id(item.segments)]), detached=(tuple(item.segments), item.uuid))
    for unidentified in subtree.unidentified:
        await delete.run.require_running()
        if await namespace_subtrees.detach_unidentified_table(ns_conn, delete.database, table=unidentified):
            yield _Step(landed=_Landed(tables_removed=[fga_ids.canonical_object_id(unidentified.segments)]), detached=(tuple(unidentified.segments), None))
    for namespace in subtree.namespaces:
        await delete.run.require_running()
        try:
            await run_in_threadpool(native.call, ns_conn, "drop_namespace", DropNamespaceRequest(id=namespace))
        except NamespaceNotFoundError:
            # It went before its turn. Refusing here would leave records and grants that nobody can end.
            log.warning("warehouse_cascade_namespace_absent", extra={"warehouse": delete.warehouse_id, "namespace": namespace})
        yield _Step(landed=_Landed(namespaces_dropped=[fga_ids.canonical_object_id(namespace)]))
    async with aclosing(_end_subtree_grants(delete, context=context, root_uuid=subtree.uuid, removed=removed)) as ending:
        async for step in ending:
            yield step


async def _end_subtree_grants(
    delete: _WarehouseDelete, *, context: AuthzContext, root_uuid: str | None, removed: list[GovernedObject]
) -> AsyncGenerator[_Step]:
    """End the records and grants of everything removed with a namespace, yielding each step as it lands."""
    await delete.run.require_running()
    async with aclosing(object_grants.end_removed_subtree(context, database=delete.database, root_uuid=root_uuid, removed=removed)) as ending:
        async for count in ending:
            yield _Step(landed=_Landed(revoked=count))
            await delete.run.require_running()


def _partially_deleted(landed: _Landed, delete: _WarehouseDelete, failure: Exception) -> PartiallyAppliedError:
    """Log a delete that failed half way, and build the 503 that lists what was removed."""
    log.error(
        "warehouse_delete_partial",
        extra={
            "warehouse": delete.warehouse_id,
            "project": delete.project,
            "bucket": delete.bucket,
            "namespaces_dropped": landed.namespaces_dropped,
            "tables_removed": landed.tables_removed,
            "trash_ended": landed.trash_ended,
            "tuples_revoked": landed.revoked,
            "bucket_purged": landed.bucket_purged,
            "objects_purged": landed.purged,
        },
        exc_info=failure,
    )
    # What landed goes in `extensions`, since the message of a 5xx is not shown to the caller.
    return PartiallyAppliedError(
        f"warehouse {delete.warehouse_id!r} was PARTIALLY deleted: {len(landed.namespaces_dropped)} namespace(s) dropped, "
        f"{len(landed.tables_removed)} table(s) removed, {len(landed.trash_ended)} trashed object(s) ended and {landed.revoked} tuple(s) "
        "revoked before the failure. Every step is "
        "idempotent — re-issue this call to finish it.",
        extensions={
            "warehouse": delete.warehouse_id,
            "namespaces_dropped": landed.namespaces_dropped,
            "tables_removed": landed.tables_removed,
            "trash_ended": landed.trash_ended,
            "tuples_revoked": landed.revoked,
            "bucket_purged": landed.bucket_purged,
            "objects_purged": landed.purged,
            "partial": True,
        },
    )

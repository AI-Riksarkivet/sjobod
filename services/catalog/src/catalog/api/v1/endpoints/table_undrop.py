"""The endpoint that restores a dropped table, and what returns it to the trash when the restore is refused."""

import logging
from typing import cast
from uuid import uuid4

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from lance_namespace import (
    ConcurrentModificationError,
    DeregisterTableRequest,
    InternalError,
    LanceNamespace,
    NamespaceNotFoundError,
    RegisterTableRequest,
    RegisterTableResponse,
    TableAlreadyExistsError,
    TableNotFoundError,
)
from pydantic import BaseModel, ConfigDict

from catalog.api import idempotency as idem
from catalog.api.announcing import AnnouncerDep
from catalog.api.authz import object_grants
from catalog.api.authz.context import AuthzContextDep
from catalog.api.dependencies import DatabaseDep, NamespaceDep, NamespaceRootDep, ObjectUuidsDep, Resolver, ResolverDep, SettingsDep, TrashedUuidQuery
from catalog.api.table_announcements import table_event, table_marker
from catalog.core import native, table_objects
from catalog.core.identifiers import parse_identifier
from catalog.core.lineage_emit import REGISTER_TABLE
from catalog.core.namespace import warn_if_mixed_file_versions
from catalog.services import request_lease, table_claims, trash_doors, trashing
from catalog.services.announcement_intents import NameResolves
from catalog.services.tables import registering
from lakehouse.database import Database
from lakehouse.governed import fga_ids
from lakehouse.process.log_handler import said
from lakehouse.records import trash
from lakehouse.records.trash import TrashRecord


log = logging.getLogger(__name__)

management_router = APIRouter(prefix="/management/v1/table", tags=["table-management"])


@management_router.post("/{id}/undrop", response_model_exclude_none=True)
async def undrop_table(
    *,
    id: str,
    keyed: idem.KeyedDoorDep,
    ns: NamespaceDep,
    root: NamespaceRootDep,
    settings: SettingsDep,
    context: AuthzContextDep,
    announcer: AnnouncerDep,
    uuids: ObjectUuidsDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    uuid: TrashedUuidQuery = None,  # noqa: ARG001
) -> RegisterTableResponse:
    """Restore a dropped table under the name it had.

    Requires `can_drop` on the dropped table. Its data, versions, grants and records come back as they were; the caller is
    granted nothing. When several tables were dropped under the name, `uuid` says which one.

    Send an `Idempotency-Key` header holding a UUID to retry safely: the same request sent again under it is answered with
    the first response. The key is refused with 400 for any other request.

    Refused with 404 when no dropped table has the name or the caller can see none that had it (403 where the caller sees
    nothing above it), and when its namespace does not exist (code 1): restore the namespace, which brings back the tables
    dropped with it. It is refused with 409 after the recovery window ended, when several
    tables were dropped under the name and `uuid` is not sent (the error lists them), when another table holds the
    name, and when the namespace was replaced or is being dropped. A refused restore leaves the table in the trash.
    """
    segments = parse_identifier(id)
    canonical = fga_ids.canonical_object_id(segments)
    converge = await keyed.begin(target=canonical, takeover=announcer.landed)
    if converge.replay is not None:
        return RegisterTableResponse.model_validate(converge.replay.body)
    so = settings.storage_options()
    restoring = await _the_drop_to_restore(ns, resolver, segments=segments, canonical=canonical)
    # The record holds a percent-encoded URL, and Lance registers only a relative path, which it takes as it stands.
    location = restoring.record.location
    body = RegisterTableRequest(id=segments, location=table_objects.relative_location(location, root=root))
    named = NameResolves(segments=segments, uuid=restoring.uuid)
    restored = table_marker(
        announcer,
        context.token,
        named,
        segments=segments,
        operation=REGISTER_TABLE,
        uuids=await uuids.table(segments, location=location, uuid=restoring.uuid),
        source_uri=location,
    )
    restored_event = table_event(context.token, named, action="table_undropped", table_uuid=restoring.uuid, name=canonical, extra={})
    await converge.intend([named], RegisterTableResponse(location=body.location))
    undrop = uuid4().hex
    async with announcer.announcing(door="undrop_table", target=fga_ids.table_object(restoring.uuid), announcements=[restored, restored_event]) as filing:
        # One statement both judges and claims the row, so an undrop and the end of its window cannot both win.
        async with database.writing() as session:
            claimed = await trashing.claim_undrop(session, [restoring.uuid], by=undrop)
        if not claimed:
            return await _answer_an_unclaimed_undrop(ns, database, restoring, resolver=resolver)
        claim = _ClaimedUndrop(table=restoring.uuid, canonical=canonical, location=location, by=undrop)
        response = await _reattach_claimed(ns, database, claimed=claim, body=body)
        await _require_the_undrop_admitted(ns, database, restoring.record, resolver=resolver, claimed=claim)
        await run_in_threadpool(warn_if_mixed_file_versions, location, so, table=canonical)

        # The grants are the ones the drop kept. Granting the caller here would make an owner nobody chose.
        await filing.send(restored)
        async with database.writing() as session:
            if await trashing.finish_undrop(session, [restoring.uuid], by=undrop):
                raise InternalError(
                    f"the undrop of {canonical} registered it after its claim lapsed and its grants were released; deregister it and ask its owner"
                )
            owed = await filing.owe(session, restored_event)
        await filing.sent(owed)
    await converge.remember(200, response)
    return response


class _ClaimedUndrop(BaseModel):
    """An undrop's claim on a dropped table: its uuid, the name and location it returns to, and the undrop's own id."""

    model_config = ConfigDict(frozen=True)

    table: str
    canonical: str
    location: str
    by: str


async def _reattach_claimed(ns: LanceNamespace, database: Database, *, claimed: _ClaimedUndrop, body: RegisterTableRequest) -> RegisterTableResponse:
    """Register a claimed table again, giving up the claim when nothing was registered.

    A failure that leaves that unknown keeps the claim, which the catalog settles later.

    Raises:
        NamespaceNotFoundError: The table's namespace does not exist.
        TableAlreadyExistsError: Another object took the name.
    """
    try:
        await registering.take_the_location_back(database, location=claimed.location, canonical=claimed.canonical, record_uuid=claimed.table)
    except Exception:
        async with database.writing() as session:
            await trashing.withdraw_step(session, [claimed.table], step="undrop", by=claimed.by)
        raise
    try:
        registered = await run_in_threadpool(native.call, ns, "register_table", body)
        return cast("RegisterTableResponse", registered)  # typed by the method's name
    except NamespaceNotFoundError:
        # Lance looks the namespace up before it registers anything.
        async with database.writing() as session:
            await trashing.withdraw_step(session, [claimed.table], step="undrop", by=claimed.by)
        raise
    except TableAlreadyExistsError as taken:
        if (await run_in_threadpool(table_claims.resolve, ns, database, parse_identifier(claimed.canonical))).uuid != claimed.table:
            async with database.writing() as session:
                await trashing.withdraw_step(session, [claimed.table], step="undrop", by=claimed.by)
            raise TableAlreadyExistsError(f"cannot undrop {claimed.canonical}: another object took the name; rename or drop it first") from taken
        log.info("undrop_table_already_registered", extra={"table": claimed.canonical})
        return RegisterTableResponse(location=claimed.location)


async def _require_the_undrop_admitted(ns: LanceNamespace, database: Database, record: TrashRecord, *, resolver: Resolver, claimed: _ClaimedUndrop) -> None:
    """Return a restored table to the trash when its namespace was replaced or is being dropped, or that is not known.

    Raises:
        ConcurrentModificationError: The namespace changed, and the table is back in the trash.
        LeftToTheCatalogError: The namespace changed, and the table stands until the catalog settles it.
        ServiceUnavailableError: The store or the database did not answer.
    """
    try:
        await object_grants.require_undrop_admitted(ns, resolver, record)
    except Exception as unadmitted:
        undone = await _undrop_undone(ns, database, claimed=claimed)
        if not isinstance(unadmitted, ConcurrentModificationError):
            raise
        why = f"the undrop of table {claimed.canonical} was refused"
        if undone:
            raise ConcurrentModificationError(f"{why} and the table is back in the trash: {unadmitted}") from unadmitted
        raise request_lease.LeftToTheCatalogError(f"{why}, and the table stands until the catalog settles its claim: {unadmitted}") from unadmitted


async def _undrop_undone(ns: LanceNamespace, database: Database, *, claimed: _ClaimedUndrop) -> bool:
    """Return a restored table to the trash. Answers whether that worked, and never raises."""
    try:
        await run_in_threadpool(native.call, ns, "deregister_table", DeregisterTableRequest(id=parse_identifier(claimed.canonical)))
        async with database.writing() as session:
            await trashing.withdraw_step(session, [claimed.table], step="undrop", by=claimed.by)
    except Exception as exc:  # noqa: BLE001 — what stopped the undrop is what the caller hears; the claim left standing is the catalog's to settle
        log.error("undrop_refused_not_undone", extra={"table": claimed.canonical, "error": said(exc)})
        return False
    return True


async def _answer_an_unclaimed_undrop(
    ns: LanceNamespace, database: Database, restoring: registering.DropToRestore, *, resolver: Resolver
) -> RegisterTableResponse:
    """Finish an undrop that an earlier request left half done, or say why the table could not be claimed.

    An earlier undrop is finished only once its lease has passed, since until then its own request may still undo it.

    Raises:
        TableNotFoundError: The table is no longer in the trash.
        ConcurrentModificationError: Another request is still working on the table, or its namespace changed.
        InvalidTableStateError: The recovery window ended, or the drop was final.
    """
    name = restoring.record.id
    async with database.reading() as session:
        record = await trash.get(session, restoring.uuid, kind="table")
        topmost = await trashing.topmost_of_undrop(session, record) if record is not None and record.owed_step == "undrop" else None
    if record is not None and topmost is not None and restoring.standing == restoring.uuid:
        await object_grants.require_undrop_admitted(ns, resolver, topmost)
        async with database.writing() as session:
            if await trashing.settle(session, record, restored=True):
                return RegisterTableResponse(location=record.location)
    if record is None:
        raise TableNotFoundError(f"no recoverable drop for table: {name}. An undrop restored it, or the purge has already reclaimed its bytes.")
    if record.owed_step is not None:
        raise ConcurrentModificationError(f"cannot undrop {name}: the {record.owed_step} of this table is still settling; retry shortly")
    trash_doors.require_restorable(record, name=name)
    raise ConcurrentModificationError(f"cannot undrop {name}: it changed while this request was being served; retry")


async def _the_drop_to_restore(ns: LanceNamespace, resolver: Resolver, *, segments: list[str], canonical: str) -> registering.DropToRestore:
    """The dropped table an undrop restores.

    Raises:
        TableNotFoundError: The trash holds no table of this name.
        TableAlreadyExistsError: Another table holds the name.
    """
    trashed = await resolver.admitted_trash("table", segments)
    if not trashed:
        raise TableNotFoundError(
            f"no recoverable drop for table: {canonical}. Either it was never dropped recoverably "
            "(the grace period was off), or the purge has already reclaimed its bytes."
        )
    record = trash_doors.the_one_named(trashed, kind="table", name=canonical, act="undrop")
    if record.owed_step != "undrop":
        trash_doors.require_restorable(record, name=canonical)
    standing = await resolver.table(segments, ns=ns)
    if standing.location is not None and standing.uuid != record.uuid:
        raise TableAlreadyExistsError(f"cannot undrop {canonical}: another table holds the name now; rename or drop it first")
    trash_doors.require_its_own_parent(record, standing=await resolver.namespace_uuid(segments[:-1]), name=canonical)
    return registering.DropToRestore(record=record, uuid=record.uuid, standing=standing.uuid if standing.location is not None else None)

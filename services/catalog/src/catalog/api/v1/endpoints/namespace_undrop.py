"""The endpoint that restores a dropped namespace with everything dropped with it, and what it takes back when it is refused."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from functools import partial
from uuid import uuid4

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from lance_namespace import (
    ConcurrentModificationError,
    CreateNamespaceRequest,
    CreateNamespaceResponse,
    DeregisterTableRequest,
    DropNamespaceRequest,
    InternalError,
    LanceNamespace,
    NamespaceAlreadyExistsError,
    NamespaceNotFoundError,
    RegisterTableRequest,
    TableAlreadyExistsError,
    TableNotFoundError,
)
from pydantic import BaseModel, ConfigDict
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.api import idempotency as idem
from catalog.api.announcing import Announcer, AnnouncerDep
from catalog.api.authz import object_grants
from catalog.api.authz.context import AuthzContextDep
from catalog.api.dependencies import DatabaseDep, NamespaceDep, NamespaceRootDep, Resolver, ResolverDep, SettingsDep, TrashedUuidQuery
from catalog.api.security import actor_of
from catalog.api.v1.endpoints.namespaces import create_or_keep_namespace
from catalog.core import native, table_objects
from catalog.core.config import Settings
from catalog.core.identifiers import UUID_PROPERTY, parse_identifier
from catalog.core.lineage_emit import REGISTER_TABLE
from catalog.core.namespace import warn_if_mixed_file_versions
from catalog.services import request_lease, table_claims, trash_doors, trashing
from catalog.services.announcement_intents import Announcement, ControlMessage, NameResolves, NamespaceResolves
from catalog.services.tables import registering
from lakehouse.database import Database
from lakehouse.events.control_events import CatalogControlEvent
from lakehouse.events.lineage_events import DatasetUuids
from lakehouse.governed import fga_ids
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.process.log_handler import said
from lakehouse.records import trash
from lakehouse.records.trash import TrashRecord


log = logging.getLogger(__name__)

management_router = APIRouter(prefix="/management/v1/namespace", tags=["namespace-management"])


@management_router.post("/{id}/undrop", response_model_exclude_none=True)
async def undrop_namespace(
    *,
    id: str,
    keyed: idem.KeyedDoorDep,
    ns: NamespaceDep,
    root: NamespaceRootDep,
    settings: SettingsDep,
    database: DatabaseDep,
    context: AuthzContextDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    uuid: TrashedUuidQuery = None,  # noqa: ARG001
) -> CreateNamespaceResponse:
    """Restore a dropped namespace and everything dropped with it.

    Requires `can_delete` on the dropped namespace. The namespace, the ones inside it and their tables come back under their
    old names with their data, grants and protection. When several dropped namespaces held the name, `uuid` says which.

    An undrop that fails part way keeps what it restored and leaves the rest in the trash, to be restored by undrops of its
    own, except where the parent changed while it ran: then all it restored goes back to the trash.

    Send an `Idempotency-Key` header holding a UUID to retry safely: the same request sent again under it is answered with
    the first response. The key is refused with 400 for any other request.

    Refused with 404 when no dropped namespace has the name or the caller can see none that had it (403 where the caller
    sees nothing above it), and when the namespace above it does not exist: restore that one, which brings back what was
    dropped with it; with 409 when its time to be restored has ended, when several held the
    name and `uuid` is missing (the answer lists them), when another object has taken the name of the namespace, of its
    parent or of something in it, or when a namespace above it is being dropped.
    """
    segments = parse_identifier(id)
    canonical = fga_ids.canonical_object_id(segments)
    converge = await keyed.begin(target=canonical, takeover=announcer.landed)
    if converge.replay is not None:
        return CreateNamespaceResponse.model_validate(converge.replay.body)
    restoring = await _the_drop_to_restore(resolver, segments=segments, canonical=canonical)
    record, root_uuid = restoring.record, restoring.root_uuid
    subtree = await _dropped_with(database, record, canonical=canonical)
    # A parent must exist before what it holds is created.
    namespace_records = sorted((r for r in subtree if r.kind == "namespace"), key=lambda r: r.id.count(CATALOG_DELIMITER))
    table_records = [r for r in subtree if r.kind == "table"]
    for t_rec in table_records:
        trash_doors.require_restorable(t_rec, name=t_rec.id)
    # Filed before anything is rebuilt, so an undrop that stops midway still announces each table it restored.
    restored_tables = _restored_table_markers(table_records, announcer, author=context.token.subject if context.token is not None else None)
    declared_only = sum(1 for t_rec in table_records if not t_rec.location)
    restored_namespace = Announcement(
        evidence=NamespaceResolves(segments=segments, uuid=root_uuid, held=True),
        message=ControlMessage(
            event=CatalogControlEvent(
                action="namespace_undropped",
                object_type="namespace",
                object_id=fga_ids.namespace_object(root_uuid),
                object_name=canonical,
                object_uuid=root_uuid,
                namespace_uuid=record.namespace_uuid,
                actor=actor_of(context.token),
                extra={"namespaces": len(namespace_records), "tables": len(table_records) - declared_only, "declared_only_skipped": declared_only},
            )
        ),
    )
    await converge.intend([restored_namespace.evidence], CreateNamespaceResponse(properties=record.properties))
    async with announcer.announcing(
        door="undrop_namespace", target=fga_ids.namespace_object(root_uuid), announcements=[*restored_tables.values(), restored_namespace]
    ) as filing:
        undrop = _Undrop(ns=ns, settings=settings, database=database, by=uuid4().hex, subtree=subtree)
        await undrop.claim(name=canonical)
        try:
            response = await undrop.rebuild_namespaces(namespace_records, canonical=canonical)
            registered = [restored async for restored in undrop.reregister_tables(table_records, root=root)]
            # Asked once the whole subtree is registered: a cascade above that raises its fence later then lists all of it.
            await undrop.require_admitted(resolver, record)
            for restored in registered:
                await filing.send(restored_tables[restored])
        except Exception:
            await undrop.end_part_way(resolver, record)
            raise
        # The caller is granted nothing: the drop kept every grant, so the owners are the ones from before it.
        owed = await undrop.finish(owe=partial(filing.owe, announcement=restored_namespace))
        await filing.sent(owed)
    await converge.remember(200, response)
    return response


async def _dropped_with(database: Database, record: TrashRecord, *, canonical: str) -> list[TrashRecord]:
    """The trash records of the namespace and of what the same cascade dropped inside it."""
    if record.cascade is None or record.drop is None:
        raise InternalError(f"the trashed namespace {canonical!r} names no cascade, so what was dropped with it cannot be found")
    async with database.reading() as session:
        dropped = await trash.of_cascade(session, record.cascade, drop=record.drop)
    prefix = canonical + CATALOG_DELIMITER
    return [r for r in dropped if r.id == canonical or r.id.startswith(prefix)]


class _DropToRestore(BaseModel):
    """The trash record an undrop restores, and the uuid the restored namespace keeps."""

    model_config = ConfigDict(frozen=True)

    record: TrashRecord
    root_uuid: str


async def _the_drop_to_restore(resolver: Resolver, *, segments: list[str], canonical: str) -> _DropToRestore:
    """The trash record to restore, once nothing refuses restoring it.

    Raises:
        NamespaceNotFoundError: No drop keeps a namespace of this name.
        InvalidTableStateError: Several do and the caller names none, its time has ended, or its parent was replaced.
        NamespaceAlreadyExistsError: Another namespace holds the name.
    """
    trashed = await resolver.admitted_trash("namespace", segments)
    if not trashed:
        raise NamespaceNotFoundError(f"no recoverable drop for namespace: {canonical}. The grace period may have expired, or the drop purged its subtree.")
    record = trash_doors.the_one_named(trashed, kind="namespace", name=canonical, act="undrop")
    trash_doors.require_restorable(record, name=canonical)
    root_uuid = record.uuid
    standing = await resolver.namespace_uuid(segments)
    if standing is not None and standing != root_uuid:
        raise NamespaceAlreadyExistsError(f"cannot undrop namespace {canonical!r}: another namespace holds the name now; drop it first")
    if len(segments) > 1:
        trash_doors.require_its_own_parent(record, standing=await resolver.namespace_uuid(segments[:-1]), name=canonical)
    return _DropToRestore(record=record, root_uuid=root_uuid)


def _restored_table_markers(table_records: list[TrashRecord], announcer: Announcer, *, author: str | None) -> dict[str, Announcement]:
    """The event an undrop files for each table it registers again, by the table's id."""
    restored_tables: dict[str, Announcement] = {}
    for t_rec in table_records:
        # A table that was only declared has no files and is not registered again.
        if not t_rec.location:
            continue
        t_segments = parse_identifier(t_rec.id)
        restored_tables[t_rec.id] = Announcement(
            evidence=NameResolves(segments=t_segments, uuid=t_rec.uuid),
            message=announcer.marker(
                t_segments,
                author=author,
                operation=REGISTER_TABLE,
                # From the record: the parent is still dropped, so its uuid cannot be read.
                uuids=DatasetUuids(table_uuid=t_rec.uuid, namespace_uuid=t_rec.namespace_uuid),
                source_uri=t_rec.location,
            ),
        )
    return restored_tables


class UndropLeftStandingError(request_lease.ChangeLanded, ConcurrentModificationError):
    """An undrop refused with part of the subtree restored and kept (409, code 14)."""


class _Undrop:
    """One undrop of a cascade's subtree: what it claims, what it has restored so far, and how it ends.

    Args:
        by: The undrop's own id, which its claim on each row carries.
        subtree: The trashed objects it restores.
    """

    def __init__(self, *, ns: LanceNamespace, settings: Settings, database: Database, by: str, subtree: list[TrashRecord]) -> None:
        self._ns = ns
        self._settings = settings
        self._database = database
        self._by = by
        self._subtree = subtree
        self._restored: list[str] = []
        self._registered: set[str] = set()
        #: The object being created or registered; if that fails, it may still have landed.
        self._recording: str | None = None
        #: Whether the restored subtree was checked against its parent, and what a failed undo left of it.
        self._asked = False
        self._left: set[str] = set()

    async def claim(self, *, name: str) -> None:
        """Claim every row of the subtree for this undrop, all or none.

        Raises:
            ConcurrentModificationError: Something of the subtree was restored, purged or claimed by another request
                since it was read; nothing changed.
            InvalidTableStateError: Something of it is past its grace period; nothing changed.
        """
        wanted = [each.uuid for each in self._subtree]
        try:
            async with self._database.writing() as session:
                claimed = {each.uuid for each in await trashing.claim_undrop(session, wanted, by=self._by)}
                if len(claimed) != len(wanted):
                    raise _SubtreeNotClaimedError(next(each for each in self._subtree if each.uuid not in claimed))
        except _SubtreeNotClaimedError as unclaimed:
            async with self._database.reading() as session:
                now = await trash.get(session, unclaimed.record.uuid)
            if now is not None and now.owed_step is None:
                trash_doors.require_restorable(now, name=now.id)
            raise ConcurrentModificationError(
                f"cannot undrop namespace {name}: {unclaimed.record.kind} {unclaimed.record.id} dropped with it changed while this request was being "
                "served, or another request is acting on it; retry shortly"
            ) from None

    async def rebuild_namespaces(self, namespace_records: list[TrashRecord], *, canonical: str) -> CreateNamespaceResponse:
        """Create the dropped namespaces again, in the order given, and return the answer for the one named `canonical`.

        Raises:
            NamespaceNotFoundError: The namespace above does not exist.
            NamespaceAlreadyExistsError: Another namespace took the first one's name; nothing was restored.
            UndropLeftStandingError: Another namespace took a later one's name.
        """
        response = CreateNamespaceResponse()
        for n_rec in namespace_records:
            # One already there under the record's uuid was restored by an earlier undrop, and counts as restored.
            n_segments = parse_identifier(n_rec.id)
            self._recording = n_rec.uuid
            try:
                created, kept = await create_or_keep_namespace(self._ns, n_segments, CreateNamespaceRequest(id=n_segments, properties=n_rec.properties))
            except NamespaceNotFoundError:
                # Lance looks the parent up before it creates anything.
                self._recording = None
                raise
            self._recording = None
            if kept and (created.properties or {}).get(UUID_PROPERTY) != n_rec.uuid:
                taken = f"cannot undrop namespace {n_rec.id}: another namespace took the name"
                raise UndropLeftStandingError(taken) if self._restored else NamespaceAlreadyExistsError(f"{taken}; drop it first")
            if n_rec.id == canonical:
                response = created
            self._restored.append(n_rec.uuid)
        return response

    async def require_admitted(self, resolver: Resolver, root: TrashRecord) -> None:
        """Put what was restored back in the trash if the parent was replaced or is being dropped, or if that cannot be read.

        Raises:
            ConcurrentModificationError: The parent changed, and all that was restored is back in the trash.
            LeftToTheCatalogError: The parent changed, and part of what was restored stands until the catalog settles it.
            ServiceUnavailableError: The store or the database did not answer.
        """
        self._asked = True
        try:
            await object_grants.require_undrop_admitted(self._ns, resolver, root)
        except Exception as unadmitted:
            undone = await self._detach_the_registered() and await self._drop_the_rebuilt()
            self._left = set(self._restored)
            if not isinstance(unadmitted, ConcurrentModificationError):
                raise
            if undone:
                raise ConcurrentModificationError(f"the undrop was refused and what it restored is back in the trash: {unadmitted}") from unadmitted
            standing = ", ".join(sorted(record.id for record in self._subtree if record.uuid in self._left))
            raise request_lease.LeftToTheCatalogError(
                f"the undrop was refused, and what it could not take back stands until the catalog settles its claim: {standing}: {unadmitted}"
            ) from unadmitted

    async def _detach_the_registered(self) -> bool:
        """Detach every table this undrop registered, and return whether all were. Never raises."""
        detached = True
        for record in [each for each in self._subtree if each.kind == "table" and each.uuid in self._restored]:
            if record.uuid in self._registered and not await self._detached(record):
                detached = False
                continue
            self._restored.remove(record.uuid)
        return detached

    async def _detached(self, record: TrashRecord) -> bool:
        """Detach one table, and return whether it is gone from its name. Never raises."""
        try:
            with suppress(TableNotFoundError):
                await run_in_threadpool(native.call, self._ns, "deregister_table", DeregisterTableRequest(id=parse_identifier(record.id)))
        except Exception as exc:  # noqa: BLE001 — the refusal is what the caller hears; a table left registered is restored
            log.error("undrop_refused_not_undone", extra={"table": record.id, "error": said(exc)})
            return False
        return True

    async def _drop_the_rebuilt(self) -> bool:
        """Drop every namespace this undrop created, deepest first, and return whether all were. Never raises.

        It stops at the first failure, so the namespaces above that one stay restored.
        """
        rebuilt = [each for each in self._subtree if each.kind == "namespace" and each.uuid in self._restored]
        for record in sorted(rebuilt, key=lambda each: -each.id.count(CATALOG_DELIMITER)):
            try:
                with suppress(NamespaceNotFoundError):
                    await run_in_threadpool(native.call, self._ns, "drop_namespace", DropNamespaceRequest(id=parse_identifier(record.id)))
            except Exception as exc:  # noqa: BLE001 — the refusal is what the caller hears; a namespace left standing is restored
                log.error("undrop_refused_not_undone", extra={"namespace": record.id, "error": said(exc)})
                return False
            self._restored.remove(record.uuid)
        return True

    async def reregister_tables(self, table_records: list[TrashRecord], *, root: str) -> AsyncIterator[str]:
        """Register each table again at its old location, and yield its id once that is done.

        A table that was only declared has no files: it counts as restored and is not yielded.

        Raises:
            UndropLeftStandingError: Another table took the name of one of them, which stays in the trash.
        """
        so = self._settings.storage_options()
        for t_rec in table_records:
            if not t_rec.location:
                log.warning("undrop_skipped_declared_only_table", extra={"table": t_rec.id})
                self._restored.append(t_rec.uuid)
                continue
            t_segments = parse_identifier(t_rec.id)
            body = RegisterTableRequest(id=t_segments, location=table_objects.relative_location(t_rec.location, root=root))
            # Refused where another table has taken the location, so that two tables never share files.
            await registering.take_the_location_back(self._database, location=t_rec.location, canonical=t_rec.id, record_uuid=t_rec.uuid)
            self._recording = t_rec.uuid
            try:
                await run_in_threadpool(native.call, self._ns, "register_table", body)
            except TableAlreadyExistsError as taken:
                if (await run_in_threadpool(table_claims.resolve, self._ns, self._database, t_segments)).uuid != t_rec.uuid:
                    self._recording = None
                    raise UndropLeftStandingError(
                        f"cannot undrop table {t_rec.id}: another table took the name; what the undrop restored before it stands, and the rest is in the trash"
                    ) from taken
                log.info("undrop_table_already_registered", extra={"table": t_rec.id})
            self._recording = None
            self._registered.add(t_rec.uuid)
            self._restored.append(t_rec.uuid)
            await run_in_threadpool(warn_if_mixed_file_versions, t_rec.location, so, table=t_rec.id)
            yield t_rec.id

    async def end_part_way(self, resolver: Resolver, root: TrashRecord) -> None:
        """End a failed undrop: keep what it restored where `require_admitted` allows, and return the rest to the trash.

        Raises:
            ConcurrentModificationError: The parent changed, so nothing restored may stand.
            ServiceUnavailableError: The store or the database did not answer.
        """
        try:
            if self._restored and not self._asked:
                await self.require_admitted(resolver, root)
        finally:
            await self._give_back_the_rest()

    async def _give_back_the_rest(self) -> None:
        """Mark what was restored as live, and give up the claim on what is still in the trash. Never raises.

        The claims on what a failed undo left standing, and on the object in flight, stay for the catalog to settle.
        """
        restored = set(self._restored) - self._left
        rest = [each.uuid for each in self._subtree if each.uuid not in self._restored and each.uuid != self._recording]
        try:
            async with self._database.writing() as session:
                await trashing.confirm_undrop(session, restored, by=self._by)
                await trashing.withdraw_step(session, rest, step="undrop", by=self._by)
        except Exception as exc:  # noqa: BLE001 — the undrop's own failure is what its caller hears; the claims are settled by the catalog
            log.warning("undrop_claims_left", extra={"undrop": self._by, "error": said(exc)})

    async def finish[T](self, *, owe: Callable[[AsyncSession], Awaitable[T]]) -> T:
        """Mark the whole subtree as live, and record the undrop's event in the same transaction.

        Raises:
            InternalError: The claim on an object lapsed, and its grants were released before it was restored.
        """
        async with self._database.writing() as session:
            if left := await trashing.finish_undrop(session, [each.uuid for each in self._subtree], by=self._by):
                raise InternalError(f"the undrop restored {len(left)} object(s) after its claim lapsed and their grants were released; ask their owners")
            return await owe(session)


class _SubtreeNotClaimedError(Exception):
    """Rolls back an undrop's claim that could not take every row of its subtree."""

    def __init__(self, record: TrashRecord) -> None:
        super().__init__(record.id)
        self.record = record

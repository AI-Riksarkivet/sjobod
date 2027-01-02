"""The endpoint that registers a table which already lies in storage, and what undoes a registration that is refused."""

import logging
from collections.abc import Collection
from functools import partial
from typing import NoReturn, cast
from uuid import uuid4

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from lance_namespace import (
    ConcurrentModificationError,
    InvalidInputError,
    PermissionDeniedError,
    RegisterTableRequest,
    RegisterTableResponse,
    TableAlreadyExistsError,
)

from catalog.api import idempotency as idem
from catalog.api.announcing import Announcer, AnnouncerDep
from catalog.api.authz import decisions, door_gates, hierarchy, object_grants
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.dependencies import (
    DatabaseDep,
    NamespaceDep,
    NamespaceRootDep,
    ObjectUuids,
    ObjectUuidsDep,
    Resolver,
    ResolverDep,
    StorageOptionsDep,
    VendorDep,
    governed_storage,
)
from catalog.api.security import Caller
from catalog.api.table_announcements import filed_or_undone, table_event, table_marker
from catalog.core import native
from catalog.core.identifiers import parse_identifier, reconcile_body_id
from catalog.core.lineage_emit import REGISTER_TABLE
from catalog.services import locks, table_bases, table_claims
from catalog.services.announcement_intents import Announcement, NameResolves
from catalog.services.locked_locations import LocationLockedError
from catalog.services.tables import registering
from lakehouse.governed import fga_ids
from lakehouse.governed.door_caller import caller_subject
from lakehouse.problems.ns_errors import PartiallyAppliedError
from lakehouse.process.log_handler import said
from lakehouse.records import table_rows as lakehouse_table_rows
from lakehouse.records.table_rows import TableRow
from lakehouse.storage.options import StorageOptions


log = logging.getLogger(__name__)

spec_router = APIRouter(prefix="/v1/table", tags=["table"])


@spec_router.post("/{id}/register", response_model_exclude_none=True)
async def register_table(
    *,
    id: str,
    keyed: idem.KeyedDoorDep,
    body: RegisterTableRequest,
    ns: NamespaceDep,
    root: NamespaceRootDep,
    context: AuthzContextDep,
    database: DatabaseDep,
    so: StorageOptionsDep,
    uuids: ObjectUuidsDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    vendor: VendorDep,
) -> RegisterTableResponse:
    """Register a table that already exists in storage under a name.

    Requires `can_register_table` on the namespace, which a `modifier` holds, and on its warehouse, which a `registrar` or
    a `modifier` of the warehouse holds, since the files may lie anywhere in its bucket. A person who holds both without a
    time limit becomes the table's owner; otherwise the namespace's owners own it. `location` is a path relative to the
    storage root of the namespace. The data stays where it is, and from then on belongs to this table alone. A shallow
    clone may be registered by a caller who may read and tag each table it was cloned from. Where a locked table left the
    files, a lock manager of the lock's project registers them, and the new table is locked from the start.

    Send an `Idempotency-Key` header holding a UUID to retry safely: the same request sent again under it is answered with
    the first response. The key is refused with 400 for any other request.

    Refused with 400 when the location is outside the storage root, inside storage the catalog reserves or part of
    another table, one in the trash included; when it is too long for a write credential to name, in which case the error
    says how many characters fit; or when the table there mixes data file versions, was created without stable row ids, or
    reads files from a location the catalog has not approved. It is refused with 403 when the table is a clone of one the
    caller may not read or tag, or when a lock covers the files there, 404 when the namespace does not exist or the caller
    cannot see it (403 where the caller sees nothing above it), 406 when the table uses a Lance feature the catalog does
    not support or the request sends `properties` or the mode `Overwrite`, and 409 when the name is taken, or (code 14)
    while another request is changing the table or the namespace; retry that one. It is also refused with 409 (code 14)
    when a chain of more than 8 shallow clones, or a ring of them, would come to stand, which a lock could not follow: end
    a clone of the chain first. A refused registration leaves nothing behind. When undoing it fails, the error says so and
    the catalog finishes later.
    """
    registering.refuse_an_unservable_registration(body)
    registration_context = table_bases.RegistrationContext(
        root=root,
        configured=context.settings.external_blob_bases_for(parse_identifier(id)[0]),
        data_allowlist=context.settings.multibase_data_base_list,
        governed=governed_storage(context.settings, database),
        holder=fga_ids.canonical_object_id(parse_identifier(id)),
        database=database,
        vendor=vendor,
        client=decisions.wired(context.settings, context.client),
        actor=caller_subject(context.token),
    )
    body.location = table_bases.require_registrable_location(
        body.location,
        root=root,
        # Of every warehouse: a credential for a table registered inside an approved location would open the files other
        # tables keep there.
        configured=[*context.settings.external_blob_base_list, *registration_context.data_allowlist],
    )
    converge = await keyed.begin(target=fga_ids.canonical_object_id(parse_identifier(id)), takeover=announcer.landed)
    if converge.replay is not None:
        return RegisterTableResponse.model_validate(converge.replay.body)

    segments = parse_identifier(id)
    await hierarchy.require_parent_exists(resolver, segments, ns=ns)
    body.id = reconcile_body_id(segments, body.id)
    registration = registering.Registration(
        id=id,
        segments=segments,
        canonical=fga_ids.canonical_object_id(segments),
        table_uuid=str(uuid4()),
        relative=body.location,
        ns=ns,
        settings=context.settings,
        so=so,
        database=database,
        context=registration_context,
    )
    async with database.reading() as session:
        held = await lakehouse_table_rows.at_path(session, location=registration.location)
    if held is not None:
        await _refuse_a_held_location(registration, held)
    await _refuse_files_beneath_a_lock(registration)
    asked = await _require_clone_sources(context, location=registration.location, so=so, registration_context=registration_context)
    _refuse_a_name_judged_as_taken(registration, resolver)
    await converge.intend([NameResolves(segments=segments, uuid=registration.table_uuid)], RegisterTableResponse(location=body.location))
    owed = await _claim_under_the_locks_there(registration, context, reads=asked)
    response = await _register_or_take_back(registration, body, owed, context=context, resolver=resolver)
    location = await _registered_or_detached(registration, owed, context=context)
    await _require_parent_or_deregister(registration, owed, context, resolver=resolver)
    admission = await _admit_or_detach(registration, owed, asked, context=context)
    announcements = await _registration_announcements(registration, location, announcer=announcer, token=context.token, uuids=uuids)
    async with filed_or_undone(
        announcer,
        door="register_table",
        target=fga_ids.table_object(registration.table_uuid),
        announcements=announcements,
        undo=partial(_take_back_the_registration, registration, admission, context=context, reason="not_announced"),
    ) as filing:
        await _record_or_take_back(registration, admission, context=context)
        await run_in_threadpool(partial(table_bases.settle_admitted, admission.admitted, context=registration.context))
        for announcement in announcements:
            await filing.send(announcement)
    await registering.settle_the_registration(registration, admission)
    await converge.remember(200, response)
    return response


def _refuse_a_name_judged_as_taken(registration: registering.Registration, resolver: Resolver) -> None:
    """Refuse a registration whose named inputs were judged by the locks on the table that had the name then.

    The registered table is a new one, which none of those locks covers, also where the old one is gone by now.

    Raises:
        TableAlreadyExistsError: A table had the name.
    """
    if resolver.judged is not None and resolver.judged.location is not None:
        raise TableAlreadyExistsError(f"table {registration.canonical} existed when this registration was judged; if it is gone by now, retry")


async def _refuse_files_beneath_a_lock(registration: registering.Registration) -> None:
    """Refuse files that the warehouse's index records as a table beneath a lock, for a table that has no row.

    Registered under another name, its rows would be read there by people the lock has not cleared.

    Raises:
        PermissionDeniedError: A lock covers the files. The answer does not name the table, which the caller may not see.
        ServiceUnavailableError: The store or the database did not answer.
    """
    async with registration.database.reading() as session:
        if not await locks.names_in_warehouse(session, registration.segments[0]):
            return
    recorded = await run_in_threadpool(partial(table_bases.names_recorded_over, registration.location, root=registration.context.root, so=registration.so))
    async with registration.database.reading() as session:
        for name in recorded:
            if await locks.lying_on(session, parse_identifier(name)[:-1]):
                log.warning("register_refused_files_beneath_a_lock", extra={"table": registration.id, "holder": name})
                raise _a_lock_covers(registration)


def _a_lock_covers(registration: registering.Registration) -> PermissionDeniedError:
    return PermissionDeniedError(f"a lock covers the files at register location {registration.relative!r}; a lock manager lifts the lock first")


async def _claim_under_the_locks_there(registration: registering.Registration, context: AuthzContext, *, reads: set[str]) -> table_claims.Marked:
    """Claim the location. Where a locked table left the files there, only a lock manager of each such lock's project may.

    Raises:
        PermissionDeniedError: The caller manages no locks in a project with a lock on the files. The answer names neither.
        ConcurrentModificationError: Another lock came to lie there meanwhile, or the claim met another request.
    """
    try:
        return await registering.claim_the_location(registration, reads=reads)
    except LocationLockedError as locked:
        projects = locked.projects
    await _require_a_lock_manager(registration, context, projects=projects)
    return await registering.claim_the_location(registration, reads=reads, asked=projects)


async def _require_a_lock_manager(registration: registering.Registration, context: AuthzContext, *, projects: Collection[str]) -> None:
    """Refuse unless the caller may register files under the locks of each of `projects`. The answer names none of them."""
    try:
        for project in sorted(projects):
            await door_gates.require_relation(context, relation="can_register_at_place", obj=fga_ids.project_object(project))
    except PermissionDeniedError:
        log.warning("register_refused_files_beneath_a_lock", extra={"table": registration.id, "projects": sorted(projects)})
        raise _a_lock_covers(registration) from None


async def _admit_under_the_locks_there(
    registration: registering.Registration, owed: table_claims.Marked, asked: set[str], *, context: AuthzContext
) -> registering.Admission:
    """Admit the dataset. Where a lock that went with its project covers a data directory, only a lock manager may.

    Raises:
        PermissionDeniedError: The caller manages no locks in the project the table is registered in.
    """
    try:
        return await registering.admit_the_registration(registration, owed, asked)
    except LocationLockedError as locked:
        projects = locked.projects
    await _require_a_lock_manager(registration, context, projects=projects)
    return await registering.admit_the_registration(registration, owed, asked, managed=projects)


async def _refuse_a_held_location(registration: registering.Registration, held: TableRow) -> NoReturn:
    """Refuse a registration at a location that the row `held` has, before the dataset there is read.

    Where the name already leads to that table, its record of approved locations is brought up to date first. Nothing is
    registered with Lance: a name that is free for the moment may be the one an undrop or a rename is about to put back.
    No grant is written either. A rename may have moved the table, and a link to this namespace would give its readers
    back the access the move took.

    Raises:
        InvalidInputError: Another table, or a dropped one, holds the location.
        TableAlreadyExistsError: The name holds the table.
        ConcurrentModificationError: Another request is changing the table's name.
    """
    if held.dropped or held.name != registration.canonical:
        log.warning("register_refused_held_location", extra={"table": registration.id, "location": held.path, "holder": held.name})
        raise table_bases.occupied_location_refusal(registration.relative)
    resolved = await run_in_threadpool(table_claims.resolve, registration.ns, registration.database, registration.segments)
    if held.owed_step is not None or resolved.location is None or resolved.claim != held:
        raise ConcurrentModificationError(f"cannot register {registration.canonical}: another request is changing the table; describe it and retry")
    await registering.converge_a_registration_made_again(registration, resolved.location, table_uuid=held.uuid)
    raise TableAlreadyExistsError(f"table already exists: {registration.canonical}")


async def _register_or_take_back(
    registration: registering.Registration, body: RegisterTableRequest, owed: table_claims.Marked, *, context: AuthzContext, resolver: Resolver
) -> RegisterTableResponse:
    """Lay its locks on the table, write its grants and register it with Lance, taking all back when nothing was registered.

    When a failure leaves that unknown, both stay and the catalog settles them later.
    """
    take_back = partial(
        object_grants.undo_then_take_back,
        context,
        registration.database,
        segments=registration.segments,
        uuid=registration.table_uuid,
        undo=partial(registering.release_the_location, registration, owed),
        reason="not_registered",
    )
    try:
        await registering.lay_its_locks(registration)
        await object_grants.seed_before_write(context, resolver=resolver, segments=registration.segments, uuid=registration.table_uuid)
    except Exception:
        await take_back()
        raise
    try:
        response = await run_in_threadpool(native.call, registration.ns, "register_table", body)
    except Exception:
        if await run_in_threadpool(table_claims.resolves_at, registration.ns, registration.segments, owed.path) is False:
            await take_back()
        else:
            await run_in_threadpool(table_claims.leave_to_the_catalog, registration.database, owed)
        raise
    return cast("RegisterTableResponse", response)  # typed by the method's name


async def _registered_or_detached(registration: registering.Registration, owed: table_claims.Marked, *, context: AuthzContext) -> str:
    """The location Lance describes the table at, undoing the registration when it is not the one claimed."""
    try:
        return await registering.require_registered_where_claimed(registration, owed)
    except Exception:
        await _detach_and_take_back(registration, owed, context=context, reason="refused")
        raise


async def _detach_and_take_back(registration: registering.Registration, owed: table_claims.Marked, *, context: AuthzContext, reason: str) -> None:
    """Undo the registration, then take its grants back once it is gone."""
    await object_grants.undo_then_take_back(
        context,
        registration.database,
        segments=registration.segments,
        uuid=registration.table_uuid,
        undo=partial(registering.detach_the_registration, registration, owed),
        reason=reason,
    )


async def _require_parent_or_deregister(
    registration: registering.Registration, owed: table_claims.Marked, context: AuthzContext, *, resolver: Resolver
) -> None:
    """Undo and refuse a registration whose namespace was replaced since it was authorized, or is being dropped.

    Asked once the table is registered, because a registration names its namespace and does not hold it.
    """
    try:
        await object_grants.require_parent_as_authorized(registration.ns, resolver=resolver, resource="table", segments=registration.segments)
    except Exception:
        await object_grants.undo_a_create_whose_parent_is_unread(
            context,
            registration.database,
            resource="table",
            segments=registration.segments,
            uuid=registration.table_uuid,
            undo=partial(registering.detach_the_registration, registration, owed),
            remedy="the catalog detaches it once the registration's lease has passed",
        )
        raise


async def _admit_or_detach(
    registration: registering.Registration, owed: table_claims.Marked, asked: set[str], *, context: AuthzContext
) -> registering.Admission:
    """Judge the dataset the table was registered at, undoing the registration when it is refused.

    Raises:
        PartiallyAppliedError: It was refused and could not be undone.
    """
    table_id = registration.id
    try:
        return await _admit_under_the_locks_there(registration, owed, asked, context=context)
    except Exception as refusal:
        try:
            await registering.detach_the_registration(registration, owed)
        except Exception as undo_exc:
            log.error("register_refusal_compensation_failed", extra={"table": table_id, "error": said(undo_exc)})
            raise PartiallyAppliedError(
                f"the dataset at {table_id} was refused ({refusal}) but its registration could not be detached",
                extensions={
                    "table": table_id,
                    "attached": True,
                    "refused": "refused" if isinstance(refusal, InvalidInputError) else "unjudged",
                    "remedy": "the catalog detaches it once the registration's lease has passed",
                },
            ) from undo_exc
        await object_grants.take_back_seed(
            context,
            registration.database,
            segments=registration.segments,
            uuid=registration.table_uuid,
            reason="refused",
        )
        raise


async def _record_or_take_back(registration: registering.Registration, admission: registering.Admission, *, context: AuthzContext) -> None:
    """Record what the registration was admitted with, undoing the registration when that fails."""
    try:
        await registering.record_the_admission(registration, admission)
    except registering.AdmissionKeptError as kept:
        # A tag it put on a table it was cloned from still stands. Only the name is detached here, and the catalog releases
        # the tag, the grants and the row later.
        try:
            await registering.deregister(registration)
        except Exception as undo_exc:  # noqa: BLE001 — the catalog's undo detaches a name that still resolves
            log.error("register_refusal_compensation_failed", extra={"table": registration.id, "error": said(undo_exc)})
        raise kept.failure from kept
    except Exception:
        await _detach_and_take_back(registration, admission.owed, context=context, reason="refused")
        raise


async def _take_back_the_registration(registration: registering.Registration, admission: registering.Admission, *, context: AuthzContext, reason: str) -> None:
    """Undo the admitted registration, then take its grants back once it is gone."""
    await object_grants.undo_then_take_back(
        context,
        registration.database,
        segments=registration.segments,
        uuid=registration.table_uuid,
        undo=partial(registering.undo_the_admitted_registration, registration, admission),
        reason=reason,
    )


async def _registration_announcements(
    registration: registering.Registration, location: str, *, announcer: Announcer, token: Caller | None, uuids: ObjectUuids
) -> list[Announcement]:
    """The events of a registration. `location` is the full address, since a reader cannot open the relative one."""
    named = NameResolves(segments=registration.segments, uuid=registration.table_uuid)
    registered = table_marker(
        announcer,
        token,
        named,
        segments=registration.segments,
        operation=REGISTER_TABLE,
        uuids=await uuids.table(registration.segments, location=location, uuid=registration.table_uuid),
        source_uri=location,
    )
    registered_event = table_event(
        token, named, action="table_registered", table_uuid=registration.table_uuid, name=registration.canonical, extra={"location": location}
    )
    return [registered, registered_event]


async def _require_clone_sources(
    context: AuthzContext, *, location: str, so: StorageOptions, registration_context: table_bases.RegistrationContext
) -> set[str]:
    """Refuse a shallow clone unless the caller may read and tag every table it reads files of, and answer their uuids.

    The refusal is the same whether or not the catalog knows a table there, and names only the path the clone itself holds,
    so that nobody learns of a table this way. Which table it was is logged.

    Raises:
        InvalidInputError: The location is too long for a write credential.
        PermissionDeniedError: The caller may not read or tag a source, or the catalog governs no table there.
        ServiceUnavailableError: The store or the database did not answer.
        UnsupportedOperationError: The dataset uses a Lance feature that is not supported.
        InternalError: The dataset is there and cannot be read.
    """
    clone = await run_in_threadpool(table_bases.judge_before_registering, location, so, registration_context)
    if clone is None:
        return set()
    for source in clone.sources:
        try:
            for relation in table_bases.CLONE_RELATIONS:
                await door_gates.require_relation_on_a_path(context, relation=relation, obj=fga_ids.table_object(source.table_uuid), path=source.location)
        except PermissionDeniedError:
            log.warning("register_refused_clone_source", extra={"location": location, "source": source.table})
            raise
    if clone.ungoverned is not None:
        log.warning("register_refused_ungoverned_clone_source", extra={"location": location, "source": clone.ungoverned})
        await door_gates.require_relation_on_a_path(context, relation=table_bases.CLONE_RELATIONS[0], obj=None, path=clone.ungoverned)
    return {source.table_uuid for source in clone.sources}

"""The endpoints that create, list and protect namespaces."""

from contextlib import suppress
from functools import partial
from typing import cast
from uuid import uuid4

from fastapi import APIRouter, Depends, Response
from fastapi.concurrency import run_in_threadpool
from lance_namespace import (
    CreateNamespaceRequest,
    CreateNamespaceResponse,
    DescribeNamespaceRequest,
    DescribeNamespaceResponse,
    DropNamespaceRequest,
    LanceNamespace,
    ListNamespacesResponse,
    ListTablesResponse,
    NamespaceAlreadyExistsError,
    NamespaceExistsRequest,
    NamespaceNotEmptyError,
    ServiceUnavailableError,
)
from pydantic import BaseModel, ConfigDict, SkipValidation

from catalog.api import idempotency as idem
from catalog.api import listings
from catalog.api.announcing import Announcer, AnnouncerDep, Filing
from catalog.api.authz import decisions, door_gates, hierarchy, object_grants, objects, permitted, visible_pages
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.dependencies import ControlEmitterDep, DatabaseDep, NamespaceDep, NamespaceRootDep, Resolver, ResolverDep, StorageOptionsDep, TrashedUuidQuery
from catalog.api.pagination import ListingTokensDep, ListLimit
from catalog.api.permit_gate import document_the_header
from catalog.api.security import CurrentToken, actor_of, record_actor_of
from catalog.api.v1.endpoints.namespace_drop import lower_the_fence, require_nothing_dropped_from
from catalog.core import native, write_judge
from catalog.core.formats import reject_unsupported_properties
from catalog.core.identifiers import UUID_PROPERTY, parse_identifier, reconcile_body_id, with_minted_uuid
from catalog.core.modes import CreateMode
from catalog.schemas import ProtectionResponse, SetProtectionRequest, TrashEntry
from catalog.services import namespace_fences, namespace_subtrees, object_uuids, protections, trash_doors, warehouses
from catalog.services.announcement_intents import Announcement, ControlMessage, NamespaceCreated, NamespaceResolves
from catalog.services.registries import ProtectionChange
from lakehouse.database import Database
from lakehouse.events.control_events import CatalogControlEvent
from lakehouse.governed import fga_ids


spec_router = APIRouter(prefix="/v1/namespace", tags=["namespace"])

#: The operations the Lance Namespace specification does not define.
management_router = APIRouter(prefix="/management/v1/namespace", tags=["namespace-management"])


@spec_router.post("/{id}/create", response_model_exclude_none=True)
async def create_namespace(
    *,
    id: str,
    keyed: idem.KeyedDoorDep,
    ns: NamespaceDep,
    context: AuthzContextDep,
    database: DatabaseDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    body: CreateNamespaceRequest | None = None,
) -> CreateNamespaceResponse:
    """Create a namespace.

    Requires `can_create_namespace` on the warehouse or namespace it is created in. A person who holds that without a time
    limit becomes its owner; otherwise the owners above it own it. `mode` says what happens when the namespace exists:
    `Create`, the default, is refused with 409, `ExistOk` keeps it unchanged and grants the caller nothing, and `Overwrite`,
    which needs `can_delete` on the namespace, drops it when it is empty and creates a new one.

    The property `sjobod.requires_run` set to `true` makes every write that adds data beneath the namespace name its run. Only
    an administrator of the project may declare it, only when the namespace is created, or remove it with an `Overwrite`.

    Send an `Idempotency-Key` header holding a UUID to retry safely: the same request sent again under it is answered with
    the first response. The key is refused with 400 for any other request.

    Refused with 400 when the name, `mode` or a property is not valid or the namespace would be nested too deep, 404
    when the parent does not exist or the caller cannot see it (403 where the caller sees nothing above it), and 409 when
    an `Overwrite` finds the namespace holding something, protected, or with dropped objects that could still be restored
    into it. Refused with 409 (code 14), to be sent again, while the parent, or the namespace an `Overwrite` replaces, is
    being dropped, or a table in the one it replaces is being renamed.
    """
    # A namespace's properties can set the format of the tables created in it.
    reject_unsupported_properties(body.properties if body else None)
    declared = write_judge.declares_requires_run(body.properties if body else None)
    create_mode = CreateMode.parse(body.mode if body else None)
    segments = parse_identifier(id)
    hierarchy.require_namespace_depth(segments)
    converge = await keyed.begin(target=fga_ids.canonical_object_id(segments), takeover=announcer.landed)
    if converge.replay is not None:
        return CreateNamespaceResponse.model_validate(converge.replay.body)
    req = body or CreateNamespaceRequest()
    req.id = reconcile_body_id(segments, req.id)
    req.properties = with_minted_uuid(req.properties)
    minted = req.properties[UUID_PROPERTY]
    await _judge_run_rule_declaration(ns, context, resolver=resolver, segments=segments, declared=declared, mode=create_mode)
    create = _NamespaceCreate(ns=ns, context=context, database=database, announcer=announcer, resolver=resolver, segments=segments, minted=minted)
    created_event = await _namespace_created(context, resolver=resolver, segments=segments, minted=minted, req=req)
    await converge.intend([created_event.evidence], CreateNamespaceResponse(properties=req.properties))
    # Filed before the grants: the grant repair deletes grants on a uuid no namespace holds unless a create has filed it.
    async with announcer.announcing(door="create_namespace", target=fga_ids.namespace_object(minted), announcements=[created_event]) as filing:
        # Granted before the namespace exists, so none ever stands without its grants or its locks. They name the uuid minted
        # here, so they give nothing on a namespace that already holds the name.
        await object_grants.seed_namespace_before_write(context, resolver=resolver, database=database, segments=segments, uuid=minted)
        created = await _create_in_its_mode(create, req, create_mode)
        response = created.response
        if created.kept_existing:
            # The kept namespace may be another caller's: nothing is granted on it and no creation is announced.
            await object_grants.take_back_seed(context, database, segments=segments, uuid=minted, reason="not_kept", resource="namespace")
            if declared and (response.properties or {}).get(write_judge.REQUIRES_RUN_PROPERTY) != write_judge.REQUIRED:
                # The rule is declared only at create (ADR 0211), so a 200 here would hide that it was ignored.
                raise NamespaceAlreadyExistsError(
                    f"namespace {id!r} already exists without {write_judge.REQUIRES_RUN_PROPERTY}; the rule is declared once, at create"
                )
            await converge.remember(200, response)
            return response
        await _require_parent_or_drop(create)
        await _link_and_announce(create, filing, created_event)
    await converge.remember(200, response)
    return response


async def _link_and_announce(create: _NamespaceCreate, filing: Filing, created: Announcement) -> None:
    """Write the new namespace's `child` edge, then send its event. While the edge is missing both are left to the relay."""
    if await object_grants.name_namespace_child(create.context, resolver=create.resolver, segments=create.segments, uuid=create.minted):
        await filing.send(created)
    else:
        filing.leave_to_the_relay(created)


async def _namespace_created(context: AuthzContext, *, resolver: Resolver, segments: list[str], minted: str, req: CreateNamespaceRequest) -> Announcement:
    """The `namespace_created` event a create files before it writes.

    The create has landed once its name resolves to the uuid it minted, under the parent it was authorized on.
    """
    arrived = NamespaceCreated(
        segments=segments,
        uuid=minted,
        parent=await objects.parent_now(resolver, context.settings, segments),
        actor=context.token.subject if context.token is not None else "",
    )
    event = CatalogControlEvent(
        action="namespace_created",
        object_type="namespace",
        object_id=fga_ids.namespace_object(minted),
        object_name=fga_ids.canonical_object_id(segments),
        actor=actor_of(context.token),
        extra={"mode": req.mode, "properties": req.properties},
    )
    return Announcement(evidence=arrived, message=ControlMessage(event=event))


class _NamespaceCreate(BaseModel):
    """What the steps of one namespace create share."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    ns: SkipValidation[LanceNamespace]
    context: AuthzContext
    database: SkipValidation[Database]
    announcer: SkipValidation[Announcer]
    resolver: SkipValidation[Resolver]
    segments: list[str]
    #: The uuid the request made for the new namespace.
    minted: str


class _NamespaceCreated(BaseModel):
    """A create's answer, and whether an `ExistOk` kept a namespace already there."""

    model_config = ConfigDict(frozen=True)

    response: CreateNamespaceResponse
    kept_existing: bool


async def _create_in_its_mode(create: _NamespaceCreate, req: CreateNamespaceRequest, create_mode: CreateMode) -> _NamespaceCreated:
    """Create the namespace as its mode says; a failure takes back its grants unless the namespace stands."""
    try:
        if create_mode is CreateMode.EXIST_OK:
            response, kept_existing = await create_or_keep_namespace(create.ns, create.segments, req)
        elif create_mode is CreateMode.OVERWRITE:
            response, kept_existing = await _create_or_replace_empty_namespace(create, req), False
        else:
            response, kept_existing = await create_afresh(create.ns, req), False
    except Exception:
        await object_grants.take_back_unless_namespace_stands(
            create.ns,
            create.context,
            create.database,
            segments=create.segments,
            uuid=create.minted,
            reason="not_written",
        )
        raise
    return _NamespaceCreated(response=response, kept_existing=kept_existing)


async def _require_parent_or_drop(create: _NamespaceCreate) -> None:
    """Undo and refuse a create whose parent was replaced since it was authorized, or is being dropped."""

    async def undo() -> None:
        # Lance drops by name alone, and another request may have replaced this namespace under it.
        if await run_in_threadpool(object_uuids.resolve_namespace_uuid, create.ns, create.segments) != create.minted:
            return
        fence = uuid4().hex
        # Without the database the drop goes on: a create in this namespace cannot look for a fence then, and undoes itself.
        with suppress(ServiceUnavailableError):
            await namespace_fences.raise_fence(create.database, create.minted, segments=create.segments, by=fence, force=True)
        try:
            # A table may have been made in it and dropped again already. Nothing is dropped while the database is away.
            with suppress(ServiceUnavailableError):
                await require_nothing_dropped_from(create.database, create.segments, ending={create.minted})
            await run_in_threadpool(native.call, create.ns, "drop_namespace", DropNamespaceRequest(id=create.segments))
        finally:
            await lower_the_fence(create.database, create.minted, by=fence)

    try:
        await object_grants.require_parent_as_authorized(create.ns, resolver=create.resolver, resource="namespace", segments=create.segments)
    except Exception:
        # The undo drops the namespace only while it is empty, so it destroys nobody's data.
        await object_grants.undo_a_create_whose_parent_is_unread(
            create.context,
            create.database,
            resource="namespace",
            segments=create.segments,
            uuid=create.minted,
            undo=undo,
            remedy="drop it before retrying",
        )
        raise


async def create_afresh(ns: LanceNamespace, req: CreateNamespaceRequest) -> CreateNamespaceResponse:
    """Create a namespace that must not exist yet.

    The request's mode is not passed on. Lance (pylance 15.0.0) answers an `ExistOk` that kept a namespace exactly as one
    that created it, and the caller would then be granted roles on another's namespace.

    Raises:
        NamespaceAlreadyExistsError: The namespace exists.
    """
    created = await run_in_threadpool(native.call, ns, "create_namespace", req.model_copy(update={"mode": None}))
    return cast("CreateNamespaceResponse", created)  # typed by the method's name


async def create_or_keep_namespace(ns: LanceNamespace, segments: list[str], req: CreateNamespaceRequest) -> tuple[CreateNamespaceResponse, bool]:
    """Create the namespace or keep the one already there; the answer, with the kept one's own properties, and whether it was kept."""
    # Whether it exists is not asked first: another caller could create it between the question and the create.
    try:
        return await create_afresh(ns, req), False
    except NamespaceAlreadyExistsError:
        described = await run_in_threadpool(native.call, ns, "describe_namespace", DescribeNamespaceRequest(id=segments))
        return CreateNamespaceResponse(properties=getattr(described, "properties", None)), True


async def _forget_namespace(context: AuthzContext, database: Database, *, namespace_uuid: str | None) -> None:
    """Remove a dropped namespace's records and grants, and those of children an earlier attempt removed. Safe to repeat."""
    async for _ in object_grants.end_removed_subtree(context, database=database, root_uuid=namespace_uuid, removed=[]):
        pass


async def _judge_run_rule_declaration(
    ns: LanceNamespace,
    context: AuthzContext,
    *,
    resolver: Resolver,
    segments: list[str],
    declared: bool,
    mode: CreateMode,
) -> None:
    """Refuse a create that declares the run rule, or an `Overwrite` that would remove it, unless an administrator asks.

    Raises:
        PermissionDeniedError: The caller administers neither the project nor, where no project owns the namespace, the
            catalog.
    """
    replaced = await write_judge.declared_on(partial(resolver.namespace_properties, ns=ns), segments) if mode is CreateMode.OVERWRITE else False
    if not declared and not replaced:
        return
    project = await resolver.project_of(segments[0])
    await door_gates.require_run_rule_authority(context, project=project)


async def _create_or_replace_empty_namespace(create: _NamespaceCreate, req: CreateNamespaceRequest) -> CreateNamespaceResponse:
    """Create the namespace, dropping an empty one that holds the name under the same checks as the drop endpoint.

    Raises:
        NamespaceNotEmptyError: The standing namespace holds something, or is protected.
        HeldInTrashError: The trash holds objects dropped from it that are not released.
        NamespaceAlreadyExistsError: Another request created the name after the drop.
    """
    ns, context, database, segments = create.ns, create.context, create.database, create.segments
    try:
        return await create_afresh(ns, req)
    except NamespaceAlreadyExistsError:
        pass
    canonical = fga_ids.canonical_object_id(segments)
    replaced = await objects.identify_namespace(create.resolver, ns, segments)
    await door_gates.require_relation(context, relation="can_delete", obj=replaced.fga_object(), label=fga_ids.addressed_object("namespace", canonical))
    fence = uuid4().hex
    try:
        await namespace_fences.raise_fence(database, replaced.uuid, segments=segments, by=fence, force=False)
        await _drop_the_empty(create, replaced)
    finally:
        await lower_the_fence(database, replaced.uuid, by=fence)
    return await create_afresh(ns, req)


async def _drop_the_empty(create: _NamespaceCreate, replaced: objects.GovernedObject) -> None:
    """Drop and announce the empty namespace an `Overwrite` replaces. The caller holds its fence.

    Raises:
        NamespaceNotEmptyError: The namespace holds something.
        HeldInTrashError: The trash holds objects dropped from it that are not released.
    """
    ns, context, database, segments = create.ns, create.context, create.database, create.segments
    canonical = fga_ids.canonical_object_id(segments)
    _, tables = await namespace_subtrees.drain_tables(ns, segments)
    _, children = await namespace_subtrees.drain_namespaces(ns, segments)
    if tables or children:
        raise NamespaceNotEmptyError(
            f"cannot overwrite namespace '{canonical}': Overwrite drops only an empty namespace, and it holds "
            f"tables {tables} and namespaces {children}. Drop or move them first, or drop the namespace with behavior=Cascade."
        )
    await require_nothing_dropped_from(database, segments, ending={replaced.uuid})
    dropped = CatalogControlEvent(
        action="namespace_dropped",
        object_type="namespace",
        object_id=replaced.fga_object(),
        object_name=canonical,
        actor=actor_of(context.token),
        extra={"cascade": False, "recoverable": False, "descendants_revoked": 0},
    )
    gone = Announcement(evidence=NamespaceResolves(segments=segments, uuid=replaced.uuid, held=False), message=ControlMessage(event=dropped))
    await hierarchy.require_namespace_as_identified(ns, replaced)
    async with create.announcer.announcing(door="create_namespace", target=replaced.fga_object(), announcements=[gone]) as filing:
        # Lance itself refuses the drop if a create that met no fence recorded its object since the listing.
        await run_in_threadpool(native.call, ns, "drop_namespace", DropNamespaceRequest(id=segments))
        await _forget_namespace(context, database, namespace_uuid=replaced.uuid)
        await filing.send(gone)


@spec_router.get("/{id}/list", response_model_exclude_none=True, dependencies=[Depends(document_the_header)])
async def list_namespaces(
    *,
    id: str,
    ns: NamespaceDep,
    context: AuthzContextDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    root: NamespaceRootDep,
    tokens: ListingTokensDep,
    limit: ListLimit,
    page_token: str | None = None,
) -> ListNamespacesResponse:
    """List the namespaces directly inside a namespace, or the warehouses at the root.

    Requires `can_get_metadata` on the namespace. Only the namespaces the caller holds `can_get_metadata` on are answered,
    in name order. A page may be short, or empty, while more namespaces follow: read on while the answer has a `page_token`.

    Under a permit, only what it covers is answered, and the names that lead to it.
    """
    segments = parse_identifier(id)
    listing = f"namespaces of {id}"
    begin = tokens.read(listing, page_token, str)
    authz, above = await permitted.beneath(decisions.authorization(context), resolver, segments)
    if (shown := await permitted.shown_in(authz, resolver, segments, kind="namespace", above=above)) is not None:
        namespaces, last = await permitted.page_of(authz, segments, shown, after=begin, limit=limit)
        return ListNamespacesResponse(namespaces=namespaces, page_token=tokens.seal(listing, last))
    if not segments:
        estate = context.settings.estate_warehouse
        seen = await visible_pages.seen_by(authz, "warehouse")
        warehouse_ids = None if seen is None else {fga_ids.warehouse_id(obj) for obj in seen}

        async def fetch(after: str | None, size: int) -> list[tuple[str, list[str]]]:
            async with database.reading() as session:
                served = await warehouses.served_ids_after(session, estate=estate, after=after, limit=size, among=warehouse_ids)
            return [(name, [name]) for name in served]

        # A warehouse's object is its id, so resolving one asks nothing of the store.
        judged_on = partial(objects.listed_namespaces, resolver, {})
        namespaces, last = await visible_pages.authorized_names(authz, fetch=fetch, objects_of=judged_on, among=seen, after=begin, limit=limit)
        return ListNamespacesResponse(namespaces=namespaces, page_token=tokens.seal(listing, last))
    response, names = await namespace_subtrees.drain_namespaces(ns, segments)
    uuids: dict[str, str] = {}
    held: frozenset[str] | None = None
    if authz is not None and names:
        # A list of what the caller sees in the whole estate is not asked for a permit, whose objects are judged one by one.
        held = None if above else await visible_pages.seen_by(authz, "namespace")
        # Read after the names, so that a name given to another namespace meanwhile is judged on the one it holds.
        uuids = await run_in_threadpool(namespace_subtrees.recorded_uuids, root, context.settings.storage_options())
    response.namespaces, last = await visible_pages.authorized_names(
        authz,
        fetch=visible_pages.in_hand([(name, [*segments, name]) for name in names]),
        objects_of=partial(objects.listed_namespaces, resolver, uuids),
        among=held,
        above=above,
        after=begin,
        limit=limit,
    )
    response.page_token = tokens.seal(listing, last)
    return response


async def _standing_properties(ns: LanceNamespace, resolver: Resolver, segments: list[str]) -> dict[str, str]:
    """The properties of the namespace `segments`, empty when none is set.

    Raises:
        NamespaceNotFoundError: No namespace has the name. The backend words the refusal.
    """
    if (properties := await resolver.namespace_properties(segments, ns=ns)) is not None:
        return properties
    answered = await run_in_threadpool(native.call, ns, "describe_namespace", DescribeNamespaceRequest(id=segments))
    return cast("DescribeNamespaceResponse", answered).properties or {}  # typed by the method's name


@spec_router.post("/{id}/describe", response_model_exclude_none=True, dependencies=[Depends(document_the_header)])
async def describe_namespace(*, id: str, ns: NamespaceDep, resolver: ResolverDep, body: DescribeNamespaceRequest | None = None) -> DescribeNamespaceResponse:
    """Return a namespace's properties.

    Requires `can_get_metadata` on the namespace. Refused with 404 when it does not exist.
    """
    segments = reconcile_body_id(parse_identifier(id), body.id if body else None)
    return DescribeNamespaceResponse(properties=await _standing_properties(ns, resolver, segments))


@management_router.get("/{id}/tasks", response_model_exclude_none=True)
async def list_namespace_tasks(
    id: str,
    resolver: ResolverDep,
    uuid: TrashedUuidQuery = None,  # noqa: ARG001
) -> list[TrashEntry]:
    """List the dropped namespaces that held a name, with the time each can be restored until.

    Requires `can_get_metadata` on the dropped namespace. Several namespaces may have held the name, one after another; each
    entry's uuid tells them apart, and `uuid` narrows the answer to one.
    """
    return [trash_doors.entry(record) for record in await resolver.admitted_trash("namespace", parse_identifier(id))]


@management_router.get("/{id}/protection", response_model_exclude_none=True)
async def get_namespace_protection(*, id: str, ns: NamespaceDep, database: DatabaseDep, resolver: ResolverDep) -> ProtectionResponse:
    """Return whether a namespace is protected from being dropped, and who protected it.

    Requires `can_get_metadata` on the namespace. Refused with 404 when it does not exist.
    """
    segments = parse_identifier(id)
    canonical = fga_ids.canonical_object_id(segments)
    namespace = await objects.identify_namespace(resolver, ns, segments)
    armer = await protections.armer(database, namespace.uuid)
    return ProtectionResponse(id=canonical, protected=armer is not None, set_by=armer)


@management_router.post("/{id}/protection", response_model_exclude_none=True)
async def set_namespace_protection(
    *,
    id: str,
    body: SetProtectionRequest,
    ns: NamespaceDep,
    database: DatabaseDep,
    token: CurrentToken,
    control: ControlEmitterDep,
    resolver: ResolverDep,
) -> ProtectionResponse:
    """Protect a namespace from being dropped, or stop protecting it.

    Requires `can_set_protection` on the namespace. A drop of a protected namespace, or of a namespace above it, is
    refused with 409 unless it is forced. Refused with 404 when the namespace does not exist or the caller cannot see it
    (403 where the caller sees nothing above it), and with 409 when it was replaced while the request ran. Protecting it
    is refused with 409 too while it is being dropped.
    """
    segments = parse_identifier(id)
    canonical = fga_ids.canonical_object_id(segments)
    namespace = await objects.identify_namespace(resolver, ns, segments)
    if body.protected:
        await hierarchy.hold_a_namespace_row(ns, namespace, database=database)
    else:
        await hierarchy.require_namespace_as_identified(ns, namespace)
    # Before the transaction opens, since this reads the store.
    event = await control.named(
        CatalogControlEvent(
            action="namespace_protected" if body.protected else "namespace_unprotected",
            object_type="namespace",
            object_id=namespace.fga_object(),
            object_name=canonical,
            actor=actor_of(token),
            extra={},
        )
    )
    await protections.change_announced(
        database, control, namespace.uuid, event=event, kind="namespace", change=ProtectionChange(protected=body.protected, by=record_actor_of(token))
    )
    return ProtectionResponse(id=canonical, protected=body.protected)


# The specification promises an empty body, and without `response_class` FastAPI sends `null`.
@spec_router.post("/{id}/exists", status_code=200, response_class=Response, dependencies=[Depends(document_the_header)])
async def namespace_exists(*, id: str, ns: NamespaceDep, resolver: ResolverDep, body: NamespaceExistsRequest | None = None) -> Response:
    """Answer 200 with an empty body when a namespace exists, and 404 when it does not.

    Requires `can_get_metadata` on the namespace.
    """
    segments = reconcile_body_id(parse_identifier(id), body.id if body else None)
    await _standing_properties(ns, resolver, segments)
    return Response(status_code=200)


@spec_router.get("/{id}/table/list", response_model_exclude_none=True, dependencies=[Depends(document_the_header)])
async def list_tables(
    *,
    id: str,
    ns: NamespaceDep,
    context: AuthzContextDep,
    so: StorageOptionsDep,
    resolver: ResolverDep,
    tokens: ListingTokensDep,
    limit: ListLimit,
    page_token: str | None = None,
    include_declared: bool = True,
) -> ListTablesResponse:
    """List the tables directly inside a namespace.

    Requires `can_get_metadata` on the namespace. Only the tables whose name the caller may see (`can_see_name`) are
    answered, in name order: those it holds `can_get_metadata` on, and for a lock manager those of its project, of which the
    other operations tell it nothing. `include_declared=false` leaves out the tables that were declared and never written
    to, and those the caller holds no `can_get_metadata` on. A page may be short, or empty, while more tables follow: read
    on while the answer has a `page_token`.

    Under a permit, only the tables it covers are answered.
    """
    # A reader of one table holds `can_get_metadata` on the namespaces above it, so each table is checked by itself. Lance
    # is asked for every name, since a page cut before that check could skip tables the caller may see.
    segments = parse_identifier(id)
    listing = f"tables of {id}"
    after = tokens.read(listing, page_token, str)
    kept = None if include_declared else partial(listings.holds_a_version, resolver, so)
    authz, above = await permitted.beneath(decisions.authorization(context), resolver, segments)
    if (shown := await permitted.shown_in(authz, resolver, segments, kind="table", above=above)) is not None:
        tables, last = await permitted.page_of(authz, segments, shown, after=after, limit=limit, kept=kept)
        return ListTablesResponse(tables=tables, page_token=tokens.seal(listing, last))
    response, names = await namespace_subtrees.drain_tables(ns, segments)
    candidates = [(name, [*segments, name]) for name in names]
    response.tables, last = await visible_pages.authorized_names(
        authz,
        relation=visible_pages.table_name_relation(authz, include_declared=include_declared),
        fetch=visible_pages.in_hand(candidates),
        objects_of=partial(objects.listed_tables, resolver),
        above=above,
        after=after,
        limit=limit,
        kept=kept,
    )
    response.page_token = tokens.seal(listing, last)
    return response

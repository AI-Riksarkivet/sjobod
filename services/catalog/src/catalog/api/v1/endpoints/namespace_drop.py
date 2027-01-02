"""The endpoint that drops a namespace, alone or with everything in it."""

from contextlib import suppress
from functools import partial
from uuid import uuid4

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from lance_namespace import (
    DropNamespaceRequest,
    DropNamespaceResponse,
    InvalidInputError,
    LanceNamespace,
    LanceNamespaceError,
    NamespaceNotFoundError,
    PermissionDeniedError,
)
from pydantic import BaseModel, ConfigDict

from catalog.api import idempotency as idem
from catalog.api.announcing import Announcer, AnnouncerDep, Filing
from catalog.api.authz import door_gates, hierarchy, object_grants, objects
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.authz.rungs import OVERRIDE_DESCENDANT_PROTECTION_RELATION, SKIP_RECOVERY_WINDOW_RELATION
from catalog.api.dependencies import DatabaseDep, NamespaceDep, ObjectUuids, ObjectUuidsDep, Resolver, ResolverDep
from catalog.api.security import Caller, actor_of, record_actor_of
from catalog.api.sjobod_params import SjobodFlag
from catalog.core import native
from catalog.core.config import Settings
from catalog.core.identifiers import parse_identifier, reconcile_body_id
from catalog.core.lineage_emit import DROP_TABLE
from catalog.core.modes import DropBehavior, DropMode
from catalog.services import locks, namespace_fences, namespace_subtrees, project_gates, trash_doors
from catalog.services.announcement_intents import Announcement, ControlMessage, NamespaceResolves, TrashedUnder, Unregistered, unidentified_table_deregistered
from catalog.services.governed_object import Descendants, UnidentifiedTable
from lakehouse.database import Database
from lakehouse.events.control_events import CatalogControlEvent, ControlUuids
from lakehouse.events.lineage_events import DatasetUuids
from lakehouse.governed import fga_ids
from lakehouse.records import trash


spec_router = APIRouter(prefix="/v1/namespace", tags=["namespace"])


@spec_router.post("/{id}/drop", response_model_exclude_none=True)
async def drop_namespace(
    *,
    id: str,
    keyed: idem.KeyedDoorDep,
    ns: NamespaceDep,
    context: AuthzContextDep,
    database: DatabaseDep,
    announcer: AnnouncerDep,
    uuids: ObjectUuidsDep,
    resolver: ResolverDep,
    body: DropNamespaceRequest | None = None,
    force: SjobodFlag = False,
    purge: SjobodFlag = False,
) -> DropNamespaceResponse:
    """Drop a namespace, and with `behavior` `Cascade` everything in it.

    Requires `can_delete` on the namespace. `behavior` is `Restrict`, the default, which drops only an empty namespace,
    or `Cascade`.

    A caller who can see a namespace or the warehouse above the name is refused with 404 when the namespace does not exist,
    and with `mode` `Skip` is answered success instead, and nothing is dropped. A namespace that exists and that the caller
    cannot see is answered the same, so to learn that a namespace is gone, look for it. A caller who sees nothing above the
    name is refused with 403 either way.

    Where the warehouse has a recovery window, a `Cascade` can be undone until it ends: the namespace and all it held go to
    the trash, and `transaction_id` names each table's later deletion. `purge=true` deletes them now and needs
    `can_skip_recovery_window` on the namespace. A `Cascade` that fails part way leaves what it had not reached; send it
    again to finish.

    A namespace that is protected, or whose `Cascade` would reach something protected, is refused with 409, the object
    named as `protected`, unless `force=true`, which for what is inside it needs `can_override_descendant_protection` on
    the namespace.

    Send an `Idempotency-Key` header holding a UUID to retry safely: the same request sent again under it is answered with
    the first response. The key is refused with 400 for any other request, and with 409 when it is not known whether the
    first attempt finished: look at the namespace, then use a new key.

    Also refused with 403 at the root, and when a `Cascade` would reach a table the catalog holds no identity for while a
    lock lies above it, and with 409 (code 3) when a `Restrict` finds the namespace not empty, or when
    dropped objects could still be restored into a namespace this drop ends for good. `holds` names those objects.
    Restore them first, or hold `can_skip_recovery_window`. Refused with 409 (code 14), to be sent again, while another
    request is dropping the namespace or renaming a table in it, and for about 15 minutes after one that stopped before it
    was done. A drop that can be undone is refused the same way while a namespace above this one, or one inside it, is being
    dropped, and one that cannot while the project waits for the locks it expects and a table in the namespace has not
    ended yet.
    """
    segments = parse_identifier(id)
    if not segments:
        raise InvalidInputError("the root namespace cannot be dropped")
    req = body or DropNamespaceRequest()
    drop_mode = DropMode.parse(req.mode)
    cascade = DropBehavior.parse(req.behavior) is DropBehavior.CASCADE
    req.id = reconcile_body_id(segments, req.id)
    # A resend cannot tell this namespace from one created under the name since, which a cascade would remove, so where the
    # first attempt was lost its outcome is answered as unknown.
    converge = await keyed.begin(target=fga_ids.canonical_object_id(segments), takeover="unknown")
    if converge.replay is not None:
        return DropNamespaceResponse.model_validate(converge.replay.body)
    target = _DropTarget(segments=segments, cascade=cascade, drop_mode=drop_mode, purge=purge, force=force, fence=uuid4().hex)
    try:
        return await _drop(ns, target, req, context=context, database=database, announcer=announcer, uuids=uuids, resolver=resolver, converge=converge)
    finally:
        with suppress(LanceNamespaceError):
            fenced = await resolver.namespace_uuid(segments, ns=ns)
            if fenced is not None:
                await lower_the_fence(database, fenced, by=target.fence)


async def lower_the_fence(database: Database, namespace_uuid: str, *, by: str) -> None:
    """Lower the fence a drop raised, whatever it came to; if the database does not answer, the fence expires by itself."""
    with suppress(LanceNamespaceError):
        await namespace_fences.lower(database, namespace_uuid, by=by)


async def _drop(
    ns: LanceNamespace,
    target: _DropTarget,
    req: DropNamespaceRequest,
    *,
    context: AuthzContext,
    database: Database,
    announcer: Announcer,
    uuids: ObjectUuids,
    resolver: Resolver,
    converge: idem.Converge,
) -> DropNamespaceResponse:
    """Drop the namespace and record the answer under the caller's key."""
    identified = await _identify_the_drop(
        ns,
        target,
        resolver=resolver,
        context=context,
        database=database,
        converge=converge,
    )
    if isinstance(identified, DropNamespaceResponse):
        return identified
    plan = await _plan_the_drop(
        identified, resolver=resolver, uuids=uuids, settings=context.settings, database=database, announcer=announcer, token=context.token
    )
    async with announcer.announcing(
        door="drop_namespace", target=identified.dropped.fga_object(), announcements=[*plan.dropped_tables.values(), plan.dropped_namespace]
    ) as filing:
        if plan.recoverable:
            # A refusal before anything is marked dropped withdraws the filed events; past that the catalog completes the drop.
            async with filing.changing():
                removal = await _trash_the_cascade(ns, plan, database=database, filing=filing)
            await converge.remember(200, removal.response)
            return removal.response
        if target.cascade:
            # Lance's directory namespace cannot cascade. Each table is announced as it goes, since a retry after a failure
            # lists only what is left.
            removal = await _destroy_announcing_each_table(ns, plan, settings=context.settings, database=database, filing=filing, fence=target.fence)
        else:
            restricted = await _drop_restrict(ns, req, drop_mode=target.drop_mode, converge=converge)
            if restricted.skipped:
                return restricted.response
            removal = _CascadeRemoval(response=restricted.response, removed_tables=frozenset())
        removed = [item for item in identified.descendants if item.kind == "namespace" or tuple(item.segments) in removal.removed_tables]
        await _end_what_a_destroying_drop_removed(plan, removed, context=context, database=database)
        # The filed event under its own id, with the count now known.
        counted = plan.planned.model_copy(update={"extra": {**plan.planned.extra, "descendants_revoked": len(removed)}})
        await filing.send(plan.dropped_namespace.model_copy(update={"message": ControlMessage(event=counted)}))
    await converge.remember(200, removal.response)
    return removal.response


class _DropTarget(BaseModel):
    """What a drop request asks of the namespace it names."""

    model_config = ConfigDict(frozen=True)

    segments: list[str]
    cascade: bool
    drop_mode: DropMode
    purge: bool
    force: bool
    #: The id this request raises and lowers its fence under.
    fence: str


class _IdentifiedDrop(BaseModel):
    """The namespace a drop names, and what a cascade removes with it."""

    model_config = ConfigDict(frozen=True)

    target: _DropTarget
    dropped: objects.GovernedObject
    descendants: list[objects.GovernedObject]
    #: Tables with no uuid: a cascade detaches each, and the trash keeps none.
    unidentified: list[UnidentifiedTable]


class _DropPlan(BaseModel):
    """What a drop announces, and whether the trash keeps what it removes."""

    model_config = ConfigDict(frozen=True)

    drop: _IdentifiedDrop
    own: ControlUuids
    grace_days: float
    recoverable: bool
    cascade: namespace_subtrees.Cascade
    dropped_tables: dict[tuple[str, ...], Announcement]
    planned: CatalogControlEvent
    dropped_namespace: Announcement


async def _identify_the_drop(
    ns: LanceNamespace, target: _DropTarget, *, resolver: Resolver, context: AuthzContext, database: Database, converge: idem.Converge
) -> _IdentifiedDrop | DropNamespaceResponse:
    """Find what the drop removes and refuse it, before anything changes, where it is protected or the caller lacks a permission it needs.

    Returns:
        What to drop, or the answer to give when the namespace does not exist and the mode is `Skip`.

    Raises:
        NamespaceNotFoundError: The namespace does not exist and the mode is `Fail`.
        NamespaceNotEmptyError: The namespace or something in it is protected, and `force` is not set.
        HeldInTrashError: Objects in the trash could still be restored into what this drop ends.
        PermissionDeniedError: `purge` or `force` needs a permission the caller lacks, or a lock lies above a table in the
            namespace that no uuid identifies.
    """
    try:
        dropped = await objects.identify_namespace(resolver, ns, target.segments)
    except NamespaceNotFoundError:
        if target.drop_mode is not DropMode.SKIP:
            raise
        return await _skipped(converge)
    # Fenced before anybody looks at what the namespace holds: a create that lands after that meets the fence and is undone.
    await namespace_fences.raise_fence(database, dropped.uuid, segments=target.segments, by=target.fence, force=target.force)
    listed = Descendants(identified=[], unidentified=[])
    recoverable = False
    if target.cascade:
        try:
            listed = await objects.identify_descendants(ns, database, await run_in_threadpool(namespace_subtrees.collect_descendants, ns, target.segments))
        except NamespaceNotFoundError:
            if target.drop_mode is not DropMode.SKIP:
                raise
            return await _skipped(converge)
        async with database.reading() as session:
            for table in listed.unidentified:
                await locks.refuse_beneath_a_place(session, table.segments)
        await hierarchy.require_descendants_unprotected(database, listed.identified, force=target.force)
        canonical = fga_ids.canonical_object_id(target.segments)
        if target.force and await hierarchy.protected_descendants(database, listed.identified):
            await door_gates.require_relation(context, relation=OVERRIDE_DESCENDANT_PROTECTION_RELATION, obj=dropped.fga_object(), label=canonical)
        graced = await trash_doors.drop_grace_days(database, context.settings, target.segments) > 0
        recoverable = graced and not target.purge
        if graced and target.purge:
            await door_gates.require_relation(context, relation=SKIP_RECOVERY_WINDOW_RELATION, obj=dropped.fga_object(), label=canonical)
    if not recoverable:
        await require_nothing_restorable(context, database, dropped=dropped, ended=[item.uuid for item in listed.identified if item.kind == "namespace"])
    # Lance drops by name alone, so the name is checked once more, as late as possible, to still hold this namespace.
    await hierarchy.require_namespace_as_identified(ns, dropped)
    return _IdentifiedDrop(target=target, dropped=dropped, descendants=listed.identified, unidentified=listed.unidentified)


async def _skipped(converge: idem.Converge) -> DropNamespaceResponse:
    """Answer a `Skip` drop of a namespace that does not exist, recorded under the caller's key."""
    answer = DropNamespaceResponse()
    await converge.remember(200, answer)
    return answer


async def _plan_the_drop(
    drop: _IdentifiedDrop, *, resolver: Resolver, uuids: ObjectUuids, settings: Settings, database: Database, announcer: Announcer, token: Caller | None
) -> _DropPlan:
    """Decide how long the trash keeps the drop, and what it announces.

    The announcements are filed before anything is removed, so a drop that fails part way still announces what it removed.
    Each carries the evidence that its change landed. For a table destroyed for good that evidence is only that no name
    holds it, so if another request removed the table after this one died, this one's event is sent as well.
    """
    # Read while the objects still exist.
    own = await uuids.namespace(drop.target.segments)
    known = {tuple(item.segments): await uuids.table(item.segments, uuid=item.uuid) for item in drop.descendants if item.kind == "table"}
    grace_days = 0.0 if drop.target.purge or not drop.target.cascade else await trash_doors.drop_grace_days(database, settings, drop.target.segments)
    recoverable = grace_days > 0
    cascade = namespace_subtrees.Cascade(
        segments=drop.target.segments,
        root_uuid=drop.dropped.uuid,
        parent_uuid=own.namespace_uuid,
        above=await object_grants.namespaces_above(resolver, drop.target.segments) if recoverable else [],
        fence=drop.target.fence,
        drop=uuid4().hex,
        dropped_by=record_actor_of(token),
        grace_days=grace_days,
        force=drop.target.force,
    )
    dropped_tables = {
        tuple(item.segments): Announcement(
            evidence=TrashedUnder(uuid=item.uuid, attempt=cascade.drop)
            if recoverable
            else Unregistered(segments=item.segments, uuid=item.uuid, location=item.location),
            message=announcer.marker(
                item.segments,
                author=token.subject if token is not None else None,
                operation=DROP_TABLE,
                uuids=known.get(tuple(item.segments), DatasetUuids()),
            ),
        )
        for item in drop.descendants
        if item.kind == "table"
    }
    for table in drop.unidentified:
        dropped_tables[tuple(table.segments)] = unidentified_table_deregistered(table.segments, location=table.location, actor=actor_of(token))
    planned = CatalogControlEvent(
        action="namespace_dropped",
        object_type="namespace",
        object_id=drop.dropped.fga_object(),
        object_name=fga_ids.canonical_object_id(drop.target.segments),
        object_uuid=own.object_uuid,
        namespace_uuid=own.namespace_uuid,
        actor=actor_of(token),
        extra={"cascade": drop.target.cascade, "recoverable": recoverable, "descendants_revoked": 0 if recoverable else len(drop.descendants)},
    )
    dropped_namespace = Announcement(
        evidence=NamespaceResolves(segments=drop.target.segments, uuid=drop.dropped.uuid, held=False), message=ControlMessage(event=planned)
    )
    return _DropPlan(
        drop=drop,
        own=own,
        grace_days=grace_days,
        recoverable=recoverable,
        cascade=cascade,
        dropped_tables=dropped_tables,
        planned=planned,
        dropped_namespace=dropped_namespace,
    )


class _CascadeRemoval(BaseModel):
    """A cascade's answer, and the tables it removed; one that left before its turn is not among them."""

    model_config = ConfigDict(frozen=True)

    response: DropNamespaceResponse
    removed_tables: frozenset[tuple[str, ...]]


async def _trash_the_cascade(ns: LanceNamespace, plan: _DropPlan, *, database: Database, filing: Filing) -> _CascadeRemoval:
    """Move a cascade's subtree to the trash and announce each table, then the namespace.

    A protection the cascade overrode stays set, so an undrop brings it back.
    """
    detached, unidentified, owed = await namespace_subtrees.trash_subtree(
        ns,
        database,
        cascade=plan.cascade,
        descendants=plan.drop.descendants,
        owe=partial(filing.owe, announcement=plan.dropped_namespace),
        unidentified=plan.drop.unidentified,
    )
    for segments in [*(item.segments for item in detached), *(table.segments for table in unidentified)]:
        await filing.send(plan.dropped_tables[tuple(segments)])
    await filing.sent(owed)
    # The files are deleted later, which each transaction id lets the caller follow.
    response = DropNamespaceResponse(transaction_id=[fga_ids.canonical_object_id([*item.segments, item.uuid]) for item in detached] or None)
    return _CascadeRemoval(response=response, removed_tables=frozenset(tuple(item.segments) for item in detached))


async def _destroy_announcing_each_table(
    ns: LanceNamespace, plan: _DropPlan, *, settings: Settings, database: Database, filing: Filing, fence: str
) -> _CascadeRemoval:
    """Destroy a cascade's subtree from the bottom up, announcing each table as it goes.

    The fence is renewed after each table, since a create landing once it expired would be lost with the namespace.
    """
    removed_tables: set[tuple[str, ...]] = set()
    async for table in namespace_subtrees.destroy_subtree(
        ns, settings, database, cascade=plan.cascade, descendants=plan.drop.descendants, unidentified=plan.drop.unidentified
    ):
        removed_tables.add(tuple(table))
        await filing.send(plan.dropped_tables[tuple(table)])
        await namespace_fences.renew(database, plan.cascade.root_uuid, by=fence, segments=plan.cascade.segments)
    return _CascadeRemoval(response=DropNamespaceResponse(), removed_tables=frozenset(removed_tables))


class _RestrictDrop(BaseModel):
    """A `Restrict` drop's answer, and whether the namespace did not exist."""

    model_config = ConfigDict(frozen=True)

    response: DropNamespaceResponse
    skipped: bool


async def _drop_restrict(ns: LanceNamespace, req: DropNamespaceRequest, *, drop_mode: DropMode, converge: idem.Converge) -> _RestrictDrop:
    """Drop the namespace only if it is empty."""
    try:
        response = await run_in_threadpool(native.call, ns, "drop_namespace", req)
    except NamespaceNotFoundError:
        if drop_mode is not DropMode.SKIP:
            raise
        return _RestrictDrop(response=await _skipped(converge), skipped=True)
    return _RestrictDrop(response=response, skipped=False)


async def _end_what_a_destroying_drop_removed(plan: _DropPlan, removed: list[objects.GovernedObject], *, context: AuthzContext, database: Database) -> None:
    """Remove the records and grants of everything a drop destroyed, once the drop has committed.

    A drop the trash keeps does not come here: its owner needs the grants to undrop it.
    """
    async for _ in object_grants.end_removed_subtree(context, database=database, root_uuid=plan.drop.dropped.uuid, removed=removed):
        pass


async def require_nothing_restorable(context: AuthzContext, database: Database, *, dropped: objects.GovernedObject, ended: list[str]) -> None:
    """Refuse ending namespaces that objects in the trash could still be restored into, unless the caller may skip the recovery window.

    An object is restored only into the namespace it was dropped from. `ended` holds the uuids of the namespaces that go with
    `dropped`.

    Raises:
        HeldInTrashError: Such objects are in the trash, named in `holds`; nothing changed.
        ProjectWaitsError: The project waits for the locks it expects, and a table in the namespace has not ended yet.
    """
    canonical = fga_ids.canonical_object_id(dropped.segments)
    ending = {dropped.uuid, *ended}
    async with database.reading() as session:
        await project_gates.refuse_to_end_above(session, dropped.segments)
        trashed = await trash.under(session, canonical)
    waiting = [each.id for each in trashed if each.namespace_uuid in ending and each.is_restorable]
    if not waiting:
        return
    try:
        await door_gates.require_relation(context, relation=SKIP_RECOVERY_WINDOW_RELATION, obj=dropped.fga_object(), label=canonical)
    except PermissionDeniedError as exc:
        raise hierarchy.HeldInTrashError(
            f"namespace {canonical!r} is where {len(waiting)} dropped object(s) in the trash would be restored: undrop them first, or drop the "
            "namespace with behavior=Cascade under a grace period, which keeps it restorable too",
            holds=waiting,
        ) from exc

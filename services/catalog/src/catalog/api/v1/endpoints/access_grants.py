"""The endpoints that grant and revoke access.

The router's guard covers the table, namespace and classification paths alone, so a route on any other router here must
check its own caller, or it is open to everybody signed in.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, nullcontext
from functools import partial
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Request
from lance_namespace import InvalidInputError, NamespaceNotFoundError, ServiceUnavailableError, TableNotFoundError
from pydantic import BaseModel, ConfigDict, SkipValidation

from catalog.api import announcing, declared_grants
from catalog.api.announcing import Announcer, AnnouncerDep
from catalog.api.authz import decisions, grant_authority
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.authz.objects import named_object
from catalog.api.authz.rungs import UUID_KEYED
from catalog.api.dependencies import DatabaseDep, Resolver, ResolverDep, TrashedUuidQuery
from catalog.api.security import actor_of
from catalog.core.identifiers import parse_identifier
from catalog.schemas import AccessGrantRequest, AccessGrantResponse
from catalog.services import trash_doors
from catalog.services.row_holds import GrantedTuple, HeldRow, standing_while_granted
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_model, fga_writes
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.door_caller import caller_subject


table_router = APIRouter(prefix="/management/v1/table", tags=["access"])
namespace_router = APIRouter(prefix="/management/v1/namespace", tags=["access"])
warehouse_router = APIRouter(prefix="/management/v1/warehouse", tags=["access"])
project_router = APIRouter(prefix="/management/v1/projects", tags=["access"])
classification_router = APIRouter(prefix="/management/v1/classification", tags=["access"])

#: Whether the route's gate admitted the caller as the declaring identity, whose change is recorded as git's.
DeclaringDep = Annotated[bool, Depends(grant_authority.admitted_as_declaring)]

#: The relations the members endpoints grant (`members.py`), which this module refuses.
_MEMBERS_DOOR_RUNGS: Final[frozendict[str, frozenset[str]]] = frozendict({"project": frozenset({"admin", "member"})})


def _grantable_relations(fga_type: str) -> tuple[str, ...]:
    """The relations granted here on `fga_type`: those with a `can_grant_<relation>`, without the members endpoints' own."""
    gated = {action.removeprefix("can_grant_") for action in grant_authority.grant_actions(fga_type)} - _MEMBERS_DOOR_RUNGS.get(fga_type, frozenset())
    return tuple(r for r in fga_model.relations_of(fga_type) if r in gated)


async def require_warehouse_grant(id: str, *, request: Request, context: AuthzContextDep, resolver: ResolverDep) -> None:
    """Require `can_grant_<relation>` on the warehouse, and refuse a grant that raises the caller's own access."""
    await grant_authority.require_grant_authority(request, context, resolver=resolver, fga_type="warehouse", segments=parse_identifier(id))


async def require_warehouse_revoke(id: str, *, request: Request, context: AuthzContextDep, resolver: ResolverDep) -> None:
    """Require `can_revoke_grant` on the warehouse."""
    await grant_authority.require_revoke_authority(request, context, resolver=resolver, fga_type="warehouse", segments=parse_identifier(id))


async def require_project_grant(id: str, *, request: Request, context: AuthzContextDep, resolver: ResolverDep) -> None:
    """Require `can_grant_<relation>` on the project, and refuse a grant that raises the caller's own access."""
    await grant_authority.require_grant_authority(request, context, resolver=resolver, fga_type="project", segments=parse_identifier(id))


async def require_project_revoke(id: str, *, request: Request, context: AuthzContextDep, resolver: ResolverDep) -> None:
    """Require `can_revoke_grant` on the project."""
    await grant_authority.require_revoke_authority(request, context, resolver=resolver, fga_type="project", segments=parse_identifier(id))


class _AccessChange(BaseModel):
    """A grant or a revoke, and how it is audited, announced and answered."""

    model_config = ConfigDict(frozen=True)

    granted: bool
    event: AuditAction
    action: Literal["grant_added", "grant_revoked"]
    door: str


_GRANT = _AccessChange(granted=True, event=AuditAction.ACCESS_GRANT, action="grant_added", door="access_grant")
_REVOKE = _AccessChange(granted=False, event=AuditAction.ACCESS_REVOKE, action="grant_revoked", door="access_revoke")


class _AccessTarget(BaseModel):
    """The object a grant or revoke is on, and the subject and relation its body names."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    fga_type: str
    id: str
    body: AccessGrantRequest
    #: The database that records what the declaring identity granted; `None` on a kind git declares no grant on.
    ledger: SkipValidation[Database] | None = None
    #: Whether the caller was admitted as the declaring identity, whose change is recorded as git's.
    declaring: bool = False


#: The hold on the rows a grant names, which it writes its tuple inside.
type _Hold = Callable[[GrantedTuple], AbstractAsyncContextManager[None]]


def _held_on(target: _AccessTarget) -> HeldRow | None:
    """The row of the project or warehouse a grant is on, so that a delete of it finds the grant."""
    match target.fga_type:
        case "project" | "warehouse" as kind:
            return HeldRow(kind=kind, id=target.id)
        case _:
            return None


async def _grant_access(context: AuthzContext, *, announcer: Announcer, resolver: Resolver, database: Database, target: _AccessTarget) -> AccessGrantResponse:
    """Grant one relation, holding the rows of the project, the warehouse and the role it names until its tuple is written.

    Raises:
        InvalidInputError: The subject is a principal under an idp id no configured issuer names.
    """
    fga_ids.require_a_named_issuer(fga_ids.grantee_object(target.body.user), context.settings.named_idp_ids)
    return await _change_access(
        context,
        announcer=announcer,
        resolver=resolver,
        target=target,
        change=_GRANT,
        store=fga_writes.write_tuples,  # noqa: TID251
        hold=partial(standing_while_granted, database, on=_held_on(target)),
    )


async def _revoke_access(context: AuthzContext, *, announcer: Announcer, resolver: Resolver, target: _AccessTarget) -> AccessGrantResponse:
    """Revoke one relation."""
    return await _change_access(
        context,
        announcer=announcer,
        resolver=resolver,
        target=target,
        change=_REVOKE,
        store=fga_writes.delete_tuples,  # noqa: TID251
        hold=None,
    )


async def _standing(resolver: Resolver, fga_type: str, segments: list[str]) -> tuple[str, str | None]:
    """The object that stands under the name, refused where `?uuid=` names another.

    Raises:
        TableNotFoundError: No standing table has the name and uuid.
        NamespaceNotFoundError: No standing namespace has.
    """
    obj, name = await named_object(resolver, fga_type, segments)
    if resolver.wanted_uuid is not None and fga_type in UUID_KEYED and obj != f"{fga_type}:{resolver.wanted_uuid}":
        absent = TableNotFoundError if fga_type == "table" else NamespaceNotFoundError
        raise absent(f"no {fga_type} {name} has the uuid {resolver.wanted_uuid!r}")
    return obj, name


async def _revoked_on(resolver: Resolver, fga_type: str, segments: list[str]) -> tuple[str, str | None]:
    """The object a revoke acts on, and its name: the one that stands, or else a dropped one.

    An undrop would bring a dropped object's grants back.

    Raises:
        TableNotFoundError: No table has the name and uuid, standing or dropped.
        NamespaceNotFoundError: No namespace has.
        InvalidTableStateError: Several dropped objects held the name, and the request names none by `?uuid=`.
    """
    if not await resolver.dropped_to_revoke_on(fga_type, segments):
        return await _standing(resolver, fga_type, segments)
    admitted = await resolver.admitted_trash("table" if fga_type == "table" else "namespace", segments)
    canonical = fga_ids.canonical_object_id(segments)
    record = trash_doors.the_one_named(admitted, kind=fga_type, name=canonical, act="revoke on")
    return fga_ids.object_of(record.kind, record.uuid), canonical


async def _declared_on(resolver: Resolver, target: _AccessTarget, ledger: Database, *, segments: list[str], grantee: str) -> list[tuple[str, str | None]]:
    """The objects the declaring identity's revoke acts on, each with its name.

    They are the one the name resolves to, and each namespace dropped under it that `ledger` records the relation on: an
    undrop would otherwise bring back a grant that git has stopped declaring, and a declaration names no uuid.

    Raises:
        NamespaceNotFoundError: No namespace has the name and uuid, standing or dropped with the relation recorded.
    """
    dropped: list[tuple[str, str | None]] = []
    for record in await resolver.admitted_trash("namespace", segments) if target.fga_type == "namespace" else ():
        rung = fga_writes.ClientTuple(user=grantee, relation=target.body.relation, object=fga_ids.namespace_object(record.uuid))
        if await declared_grants.is_recorded(ledger, rung):
            dropped.append((rung.object, record.id))
    if dropped and (resolver.wanted_uuid is not None or await resolver.object("namespace", segments) is None):
        return dropped
    return [await _standing(resolver, target.fga_type, segments), *dropped]


async def _change_access(
    context: AuthzContext,
    *,
    announcer: Announcer,
    resolver: Resolver,
    target: _AccessTarget,
    change: _AccessChange,
    store: fga_writes.TupleStore,
    hold: _Hold | None,
) -> AccessGrantResponse:
    """Grant or revoke one relation for one subject. The caller was authorized by the route's gate.

    Repeating a grant or a revoke changes nothing. The declaring identity's change is git's (ADR 0235 §8): each relation
    it grants is recorded, also one the subject already held, and its revoke removes only a tuple it wrote. That revoke
    may act on several objects and answers for the first, `changed` where any was. One that failed part-way is finished
    by asking again.

    Raises:
        InvalidInputError: The relation is not one granted here, the model does not let it name this subject, or the
            subject is a role of another project.
        ServiceUnavailableError: OpenFGA did not answer.
    """
    fga_type, body = target.fga_type, target.body
    client = decisions.require_fga(context.settings, context.client, feature="access mutation")
    grantable = _grantable_relations(fga_type)
    if body.relation not in grantable:
        raise InvalidInputError(f"{body.relation!r} is not a grantable rung on {fga_type} (one of {', '.join(grantable)})")
    segments = parse_identifier(target.id)
    actor = caller_subject(context.token)
    grantee = fga_ids.grantee_object(body.user)
    if change.granted:
        objects = [await named_object(resolver, fga_type, segments)]
    elif target.declaring and target.ledger is not None:
        objects = await _declared_on(resolver, target, target.ledger, segments=segments, grantee=grantee)
    else:
        objects = [await _revoked_on(resolver, fga_type, segments)]
    grant_authority.refuse_a_subject_the_model_does_not_name(grantee, fga_type=fga_type, relation=body.relation)
    if change.granted:
        await grant_authority.refuse_a_cross_tenant_role_grant(client, grantee, fga_type=fga_type, segments=segments, resolver=resolver)
    ledger = _Ledger(database=target.ledger, declaring=target.declaring) if target.ledger is not None else None
    answers: list[AccessGrantResponse] = []
    for obj, name in objects:
        granted = GrantedTuple(client=client, tuple=fga_writes.ClientTuple(user=grantee, relation=body.relation, object=obj), actor=actor)
        answers.append(await _change_on(context, granted, name=name, announcer=announcer, change=change, store=store, ledger=ledger, hold=hold))
    return answers[0].model_copy(update={"changed": any(answer.changed for answer in answers)})


async def _change_on(
    context: AuthzContext,
    granted: GrantedTuple,
    *,
    name: str | None,
    announcer: Announcer,
    change: _AccessChange,
    store: fga_writes.TupleStore,
    ledger: _Ledger | None,
    hold: _Hold | None,
) -> AccessGrantResponse:
    """Grant or revoke one tuple, announced and audited, or leave it where it stands as asked.

    The announcement is filed before the write, so a request that stops after the write is still announced.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer.
    """
    tup = granted.tuple
    answer = AccessGrantResponse(
        object=tup.object, name=name, user=tup.user, relation=tup.relation, granted=change.granted, changed=await _changes(granted, change, ledger)
    )
    if not answer.changed:
        await _left_as_it_stands(granted, change, ledger)
        return answer
    told = announcing.grant_announcement(tup, action=change.action, actor=actor_of(context.token), object_name=name)
    async with announcer.announcing(door=change.door, target=tup.object, announcements=[told]) as filing:
        try:
            await _stored(granted, change, store=store, ledger=ledger, hold=hold)
        except ServiceUnavailableError:
            audit(change.event, AuditOutcome.FAILURE, subject=granted.actor, resource=tup.object, grantee=tup.user, relation=tup.relation)
            raise
        # `fga_writes` audits the tuple too, but not as `access_grant` or `access_revoke`.
        audit(change.event, AuditOutcome.SUCCESS, subject=granted.actor, resource=tup.object, grantee=tup.user, relation=tup.relation)
        await filing.send(told)
    return answer


async def _left_as_it_stands(granted: GrantedTuple, change: _AccessChange, ledger: _Ledger | None) -> None:
    """Finish a change that writes no tuple. It is audited as changing nothing and not announced.

    The declaring identity's grant of a relation the subject already held is recorded as declared by git and not written
    by the identity, and its revoke of one drops that record and leaves the tuple. Anybody else's revoke of a recorded
    relation that is gone drops the record.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer whether it holds the tuple.
    """
    tup = granted.tuple
    if ledger is not None and ledger.declaring and change.granted:
        await declared_grants.claimed(ledger.database, granted)
    elif ledger is not None and ledger.declaring:
        await declared_grants.let_go(ledger.database, tup)
    elif ledger is not None and not change.granted:
        await declared_grants.taken_away(ledger.database, granted)
    audit(change.event, AuditOutcome.SUCCESS, subject=granted.actor, resource=tup.object, grantee=tup.user, relation=tup.relation, changed="nothing")


async def _changes(granted: GrantedTuple, change: _AccessChange, ledger: _Ledger | None) -> bool:
    """Whether the grant or revoke changes the store.

    A grant does where the tuple is missing or has a time limit, and a revoke where it is there at all. The declaring
    identity's revoke does only where it wrote the tuple.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer whether it holds the tuple.
    """
    if change.granted:
        return not await granted.held()
    if ledger is not None and ledger.declaring:
        return await declared_grants.wrote(ledger.database, granted.tuple) is True
    return await granted.standing()


class _Ledger(BaseModel):
    """Where the declaring identity's grants on the object are recorded, and whether this caller is that identity."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    database: SkipValidation[Database]
    declaring: bool


async def _stored(granted: GrantedTuple, change: _AccessChange, *, store: fga_writes.TupleStore, ledger: _Ledger | None, hold: _Hold | None) -> None:
    """Write or delete the tuple inside `hold`, and keep the declaring identity's record of it.

    The record is written before a tuple that identity grants and removed after one it revokes. Anybody else's revoke of
    a recorded relation drops the record too.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer.
    """
    tup = granted.tuple
    recording = ledger is not None and ledger.declaring and change.granted
    async with (
        declared_grants.recorded_first(ledger.database, granted) if ledger is not None and recording else nullcontext(),
        nullcontext() if hold is None else hold(granted),
    ):
        await store(granted.client, [tup], actor=granted.actor, origin="grant_api")
    if ledger is None or change.granted:
        return
    if ledger.declaring:
        await declared_grants.revoked(ledger.database, granted)
    else:
        await declared_grants.taken_away(ledger.database, granted)


@table_router.post("/{id}/access/grant")
async def grant_table_access(
    *, id: str, context: AuthzContextDep, announcer: AnnouncerDep, resolver: ResolverDep, database: DatabaseDep, body: AccessGrantRequest
) -> AccessGrantResponse:
    """Grant one relation on the table to a user or to a role's assignees.

    Requires `can_grant_<relation>`: a holder of `manage_grants` may grant any relation, and a holder of `pass_grants`
    only one it holds itself without a time limit, and never `owner`, `manage_grants` or `pass_grants`. Refused with 403
    (code 15) for a relation that cannot be granted on a table and for a grant that would raise the caller's own access,
    400 (code 13) for a subject of an unknown issuer or a role of another project, 404 (code 4) for no such table or one
    the caller cannot see, or 403 (code 15) where the caller sees nothing above it, 406 where authorization is off, and
    503 when the authorization service does not answer. A repeat answers `changed: false`. Announced as `grant_added`.
    """
    target = _AccessTarget(fga_type="table", id=id, body=body)
    return await _grant_access(context, announcer=announcer, resolver=resolver, database=database, target=target)


@table_router.post("/{id}/access/revoke")
async def revoke_table_access(
    *,
    id: str,
    context: AuthzContextDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    body: AccessGrantRequest,
    uuid: TrashedUuidQuery = None,  # noqa: ARG001
) -> AccessGrantResponse:
    """Revoke one relation on the table from a user or from a role's assignees.

    Requires `can_revoke_grant`, whatever the relation: a holder of `pass_grants` may grant and not revoke. Where no table
    has the name, the revoke acts on the dropped table that had it, because restoring the table would bring the grant
    back. Where several had it, name one with `uuid`, or the request is refused with 409 (code 19) and lists them. Refused
    with 404 (code 4) for no such table or one the caller cannot see, or with 403 (code 15) where the caller sees nothing
    above it, 406 where authorization is off, and 503 when the authorization service does not answer. A revoke of a
    relation the subject does not hold answers `changed: false`. Announced as `grant_revoked`.
    """
    return await _revoke_access(context, announcer=announcer, resolver=resolver, target=_AccessTarget(fga_type="table", id=id, body=body))


@namespace_router.post("/{id}/access/grant")
async def grant_namespace_access(
    *,
    id: str,
    context: AuthzContextDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    declaring: DeclaringDep,
    body: AccessGrantRequest,
) -> AccessGrantResponse:
    """Grant one relation on the namespace to a user or to a role's assignees.

    Requires `can_grant_<relation>`: a holder of `manage_grants` may grant any relation, and a holder of `pass_grants`
    only one it holds itself without a time limit, and never `owner`, `manage_grants` or `pass_grants`.

    The identity that applies git's declaration needs `can_declare_grants` on the estate instead, and its grant is
    recorded as git's. Refused with 403 (code 15) for a relation that cannot be granted on a namespace and for a grant
    that would raise the caller's own access, 400 (code 13) for a subject of an unknown issuer or a role of another
    project, 404 (code 1) for no such namespace or one the caller cannot see, or 403 (code 15) where the caller sees
    nothing above it and does not apply git's declaration, 406 where authorization is off, and 503 when the authorization
    service does not answer. A repeat answers `changed: false`. Announced as `grant_added`.
    """
    target = _AccessTarget(fga_type="namespace", id=id, body=body, ledger=database, declaring=declaring)
    return await _grant_access(context, announcer=announcer, resolver=resolver, database=database, target=target)


@warehouse_router.post("/{id}/access/grant", dependencies=[Depends(require_warehouse_grant)])
async def grant_warehouse_access(
    *,
    id: str,
    context: AuthzContextDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    declaring: DeclaringDep,
    body: AccessGrantRequest,
) -> AccessGrantResponse:
    """Grant one relation on the warehouse to a user or to a role's assignees.

    Requires `can_grant_<relation>`: a holder of `manage_grants` may grant any relation, and a holder of `pass_grants`
    only one it holds itself without a time limit, and never `owner`, `decider`, `manage_grants` or `pass_grants`.

    The identity that applies git's declaration needs `can_declare_grants` on the estate instead, and its grant is
    recorded as git's. Refused with 403 (code 15) for a relation that cannot be granted on a warehouse and for a grant
    that would raise the caller's own access, 400 (code 13) for a subject of an unknown issuer or a role of another
    project, 403 (code 15) for no such warehouse, as without the permission (404 for the identity that applies git's
    declaration), 409 (code 14) once its deletion has started, 406 where authorization is off, and 503 when the
    authorization service does not answer. A repeat answers `changed: false`. Announced as `grant_added`.
    """
    target = _AccessTarget(fga_type="warehouse", id=id, body=body, ledger=database, declaring=declaring)
    return await _grant_access(context, announcer=announcer, resolver=resolver, database=database, target=target)


@warehouse_router.post("/{id}/access/revoke", dependencies=[Depends(require_warehouse_revoke)])
async def revoke_warehouse_access(
    *,
    id: str,
    context: AuthzContextDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    declaring: DeclaringDep,
    body: AccessGrantRequest,
) -> AccessGrantResponse:
    """Revoke one relation on the warehouse from a user or from a role's assignees.

    Requires `can_revoke_grant`, whatever the relation: a holder of `pass_grants` may grant and not revoke. The identity
    that applies git's declaration needs `can_declare_grants` on the estate instead, and removes only a grant it made.
    Refused with 406 where authorization is off, and 503 when the authorization service does not answer. A revoke of a
    relation the subject does not hold answers `changed: false`. Announced as `grant_revoked`.
    """
    return await _revoke_access(
        context, announcer=announcer, resolver=resolver, target=_AccessTarget(fga_type="warehouse", id=id, body=body, ledger=database, declaring=declaring)
    )


@project_router.post("/{id}/access/grant", dependencies=[Depends(require_project_grant)])
async def grant_project_access(
    *,
    id: str,
    context: AuthzContextDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    declaring: DeclaringDep,
    body: AccessGrantRequest,
) -> AccessGrantResponse:
    """Grant one relation on the project to a user or to a role's assignees.

    The relations are `decider`, which lets a user ask what others may do on the project's objects and names a user only;
    `security_admin` and `role_creator`, over the project's grants and roles without its data; and `modifier` and
    `describer`, which reach every warehouse of the project. `admin` and `member` are granted at the project's members and
    refused here with 400 (code 13).

    Requires `can_grant_<relation>`. The identity that applies git's declaration needs `can_declare_grants` on the estate
    instead, and its grant is recorded as git's. Refused with 403 (code 15) for any other relation and for a grant that
    would raise the caller's own access, 400 (code 13) for a subject of an unknown issuer or a role of another project, 403
    (code 15) for no such project, as without the permission (404 for the identity that applies git's declaration), 409
    (code 14) once its deletion has started, 406 where authorization is off, and 503 when the authorization service does
    not answer. A repeat answers `changed: false`. Announced as `grant_added`.
    """
    target = _AccessTarget(fga_type="project", id=id, body=body, ledger=database, declaring=declaring)
    return await _grant_access(context, announcer=announcer, resolver=resolver, database=database, target=target)


@project_router.post("/{id}/access/revoke", dependencies=[Depends(require_project_revoke)])
async def revoke_project_access(
    *,
    id: str,
    context: AuthzContextDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    declaring: DeclaringDep,
    body: AccessGrantRequest,
) -> AccessGrantResponse:
    """Revoke one relation on the project from a user or from a role's assignees.

    Requires `can_revoke_grant`, which the project's security admins hold. The identity that applies git's declaration
    needs `can_declare_grants` on the estate instead, and removes only a grant it made. `admin` and `member` are revoked at
    the project's members and refused here with 400 (code 13). Refused with 406 where authorization is off, and 503 when
    the authorization service does not answer. A revoke of a relation the subject does not hold answers `changed: false`.
    Announced as `grant_revoked`.
    """
    return await _revoke_access(
        context, announcer=announcer, resolver=resolver, target=_AccessTarget(fga_type="project", id=id, body=body, ledger=database, declaring=declaring)
    )


@namespace_router.post("/{id}/access/revoke")
async def revoke_namespace_access(
    *,
    id: str,
    context: AuthzContextDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    declaring: DeclaringDep,
    body: AccessGrantRequest,
    uuid: TrashedUuidQuery = None,  # noqa: ARG001
) -> AccessGrantResponse:
    """Revoke one relation on the namespace from a user or from a role's assignees.

    Requires `can_revoke_grant`, whatever the relation: a holder of `pass_grants` may grant and not revoke. Where no
    namespace has the name, the revoke acts on the dropped namespace that had it, because restoring it would bring the
    grant back. Where several had it, name one with `uuid`, or the request is refused with 409 (code 19) and lists them.

    The identity that applies git's declaration needs `can_declare_grants` on the estate instead. It removes only a grant
    it made, on the namespace that has the name and on every dropped one that had it.

    Refused with 404 (code 1) for no such namespace or one the caller cannot see, or with 403 (code 15) where the caller
    sees nothing above it and does not apply git's declaration, 406 where authorization is off, and 503 when the
    authorization service does not answer. A revoke of a relation the subject does not hold answers `changed: false`.
    Announced as `grant_revoked`.
    """
    return await _revoke_access(
        context, announcer=announcer, resolver=resolver, target=_AccessTarget(fga_type="namespace", id=id, body=body, ledger=database, declaring=declaring)
    )


@classification_router.post("/{id}/access/grant")
async def grant_classification_access(
    *, id: str, context: AuthzContextDep, announcer: AnnouncerDep, resolver: ResolverDep, database: DatabaseDep, body: AccessGrantRequest
) -> AccessGrantResponse:
    """Let a user or a role's assignees apply this classification label (`apply`), or grant it on (`pass_grants`).

    Each label is granted on its own, so somebody trusted with `pii` need not be trusted with `restricted`. Requires
    `can_grant_<relation>`: the label's curators and the estate's admins may grant both, and a holder of `pass_grants` only
    `apply`, where it holds that itself without a time limit. Refused with 403 (code 15) for any other relation and for a
    grant that would raise the caller's own access, 400 (code 13) for a subject of an unknown issuer, 406 where
    authorization is off, and 503 when the authorization service does not answer. A repeat answers `changed: false`.
    Announced as `grant_added`.
    """
    target = _AccessTarget(fga_type="classification", id=id, body=body)
    return await _grant_access(context, announcer=announcer, resolver=resolver, database=database, target=target)


@classification_router.post("/{id}/access/revoke")
async def revoke_classification_access(
    *, id: str, context: AuthzContextDep, announcer: AnnouncerDep, resolver: ResolverDep, body: AccessGrantRequest
) -> AccessGrantResponse:
    """Revoke `apply` or `pass_grants` on this classification label from a user or from a role's assignees.

    Requires `can_revoke_grant`, which the label's curators and the estate's admins hold. Refused with 406 where
    authorization is off, and 503 when the authorization service does not answer. A revoke of a relation the subject does
    not hold answers `changed: false`. Announced as `grant_revoked`.
    """
    return await _revoke_access(context, announcer=announcer, resolver=resolver, target=_AccessTarget(fga_type="classification", id=id, body=body))

"""The endpoints where a person gives a machine account a permit, and where permits are seen and ended.

A permit lets its account do, until it ends, a part of what its person may do on a few tables and namespaces. Only a person
signed in as themselves calls these endpoints: an account that could make or read permits could widen its own.

The router leaves these endpoints to decide for themselves who may call them. Somebody who may not see a permit is answered
as for one that does not exist.
"""

import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Query
from lance_namespace import (
    ErrorCode,
    InvalidInputError,
    LanceNamespaceError,
    NamespaceNotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
    TableNotFoundError,
    UnsupportedOperationError,
)
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from catalog.api import idempotency as idem
from catalog.api import permit_endings
from catalog.api.authz import decisions
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.authz.objects import resolve_rung, rung_label
from catalog.api.dependencies import ControlEmitterDep, DatabaseDep, Resolver, ResolverDep
from catalog.api.pagination import ListLimit, listing_token, read_listing_token
from catalog.api.security import actor_of
from catalog.core import write_judge
from catalog.core.identifiers import parse_identifier, require_names
from catalog.core.not_found import PermitNotFoundError, ProjectNotFoundError
from catalog.core.rows import PermitEnding, PermitKind
from catalog.schemas import RequestBody
from catalog.services import permits
from catalog.services import projects as project_registry
from catalog.services.owed_control import owe_control
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_reads
from lakehouse.governed.asker import PermitRung
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.idp_identity import PersonPrincipal
from lakehouse.governed.principal import Principal, is_principal
from lakehouse.naming import CONTROL_ID_PATTERN
from lakehouse.problems.ns_errors import ProblemExtensions


management_router = APIRouter(prefix="/management/v1/permits", tags=["permits"])

_ADMINISTERS_THE_ESTATE: Final = "can_administer_authz"
_ADMINISTERS_A_PROJECT: Final = "can_administer"
#: The fewest segments of a name inside a warehouse. A warehouse's own name has one.
_SHORTEST: Final[frozendict[PermitKind, int]] = frozendict({"table": 3, "namespace": 2})


class PermitObjectRequest(RequestBody):
    """A table or a namespace the permit covers. A namespace covers what is beneath it."""

    kind: PermitKind
    id: Annotated[str, Field(description="Its name, `<warehouse>$<namespace>$<table>` or `<warehouse>$<namespace>`. Read once: a rename does not change it.")]
    rung: Annotated[PermitRung, Field(description="The most the account may do there: see its metadata, read its rows, or write them.")]


class PermitRequest(RequestBody):
    """A permit to make. The person is the caller."""

    account: Annotated[str, Field(description="The machine account, `<idp-id>~<subject>` as grants name it.")]
    objects: Annotated[list[PermitObjectRequest], Field(min_length=1, max_length=permits.MOST_OBJECTS)]
    ends_at: Annotated[AwareDatetime, Field(description="When it ends, with a time zone: in the future, and at most 24 hours away.")]


class PermitObject(BaseModel):
    """A table or a namespace a permit covers."""

    kind: PermitKind
    uuid: str
    name: Annotated[
        str, Field(description="Its name when the permit was made. It may have been renamed or dropped since; the permit covers the object, not the name.")
    ]
    rung: PermitRung


class PermitEnded(BaseModel):
    """How a permit ended before its time."""

    at: datetime
    how: Annotated[PermitEnding, Field(description="Whether its person ended it, an administrator, or the offboarding of its person or its account.")]
    by: Annotated[str | None, Field(description="Who ended it, for that person, and for the estate admin reading another person's permit; else null.")] = None


class PermitView(BaseModel):
    """A permit, as much of it as the caller may see."""

    id: str
    person: str
    account: str
    state: Annotated[permits.PermitState, Field(description="`expired` is a permit that ran out; `ended` one that somebody ended before.")]
    made_at: datetime
    ends_at: datetime
    ended: PermitEnded | None = None
    objects: list[PermitObject]
    objects_not_shown: Annotated[int, Field(description="How many more objects it covers, in projects the caller does not administer.")]


class PermitPage(BaseModel):
    """A page of permits, the latest made first, and the token for the next page if there is one."""

    permits: list[PermitView]
    page_token: str | None = None


class _Sight(BaseModel):
    """What a caller who is not a permit's person may see of permits."""

    model_config = ConfigDict(frozen=True)

    #: Whether the caller administers the estate, and so sees every permit whole.
    estate: bool = False
    #: The projects the caller administers, of those asked about.
    projects: frozenset[str] = frozenset()


_OWN: Final = _Sight()


def _person(context: AuthzContext) -> decisions.Authorization:
    """The client and subject to decide with, for a person signed in as themselves.

    Raises:
        PermissionDeniedError: The caller is a machine account.
        UnauthenticatedError: Nobody is signed in.
        UnsupportedOperationError: Authorization is off, so there is nothing to permit.
        ServiceUnavailableError: Authorization is on and no client is wired.
    """
    asking = decisions.authorization(context)
    if asking is None:
        raise UnsupportedOperationError("permits require OpenFGA (this stack runs auth-off)")
    if not isinstance(context.token, PersonPrincipal):
        audit(AuditAction.AUTHZ, AuditOutcome.DENY, subject=asking.subject, reason="not_a_person")
        raise PermissionDeniedError("only a person signed in as themselves may make, see or end a permit")
    return asking


async def _answers(asking: decisions.Authorization, questions: dict[str, decisions.Right], *, about: str) -> dict[str, bool]:
    """Whether the caller holds each of `questions`, asked in one call. An outage is audited once, as about `about`."""
    user = fga_ids.user_object(asking.asker.alone)
    try:
        return await fga_reads.check_each(
            asking.client, {key: fga_reads.CheckQuestion(fga_user=user, relation=right.relation, obj=right.obj) for key, right in questions.items()}
        )
    except ServiceUnavailableError:
        audit(AuditAction.AUTHZ, AuditOutcome.FAILURE, subject=asking.subject, resource=about, reason="authz_unavailable")
        raise


async def _sight(context: AuthzContext, asking: decisions.Authorization, found: Iterable[permits.Permit], *, about: str) -> _Sight:
    """What the caller may see of the permits `found`, by what they administer."""
    projects = sorted({covered.project for permit in found for covered in permit.objects if covered.project is not None})
    rights = {project: decisions.Right(relation=_ADMINISTERS_A_PROJECT, obj=fga_ids.project_object(project)) for project in projects}
    # No project's id is empty.
    held = await _answers(asking, {"": decisions.Right(relation=_ADMINISTERS_THE_ESTATE, obj=context.settings.fga_root_object)} | rights, about=about)
    return _Sight(estate=held[""], projects=frozenset(project for project in projects if held[project]))


def _shown(permit: permits.Permit, *, to: str, sight: _Sight) -> PermitView:
    """The permit as `to` sees it: whole to its person and the estate admin, else only the objects in `sight.projects`."""
    whole = sight.estate or permit.person == to
    objects = [covered for covered in permit.objects if whole or covered.project in sight.projects]
    ended = None
    if permit.ended_at is not None and permit.ended_how is not None:
        ended = PermitEnded(at=permit.ended_at, how=permit.ended_how, by=permit.ended_by if sight.estate or permit.ended_by == to else None)
    return PermitView(
        id=str(permit.id),
        person=permit.person,
        account=permit.account,
        state=permit.state,
        made_at=permit.made_at,
        ends_at=permit.ends_at,
        ended=ended,
        objects=[PermitObject(kind=covered.kind, uuid=str(covered.uuid), name=covered.name, rung=covered.rung) for covered in objects],
        objects_not_shown=len(permit.objects) - len(objects),
    )


async def _visible(permit_id: uuid.UUID, *, context: AuthzContext, asking: decisions.Authorization, database: Database) -> tuple[permits.Permit, _Sight]:
    """The permit and what the caller may see of it.

    Raises:
        PermitNotFoundError: There is none, or the caller may not see it.
    """
    obj = permit_endings.object_id(permit_id)
    async with database.reading() as session:
        permit = await permits.read(session, permit_id)
    if permit is not None and permit.person == asking.subject:
        return permit, _OWN
    # Asked also for a permit that is not there, so that an outage answers both alike.
    sight = await _sight(context, asking, [] if permit is None else [permit], about=obj)
    if permit is None or not (sight.estate or sight.projects):
        audit(AuditAction.AUTHZ, AuditOutcome.DENY, relation=_ADMINISTERS_A_PROJECT, subject=asking.subject, resource=obj)
        raise PermitNotFoundError(f"permit not found: {permit_id}")
    relation = _ADMINISTERS_THE_ESTATE if sight.estate else _ADMINISTERS_A_PROJECT
    audit(AuditAction.AUTHZ, AuditOutcome.ALLOW, relation=relation, subject=asking.subject, resource=obj)
    return permit, sight


type _Field = Literal["account", "objects", "ends_at"]


class PermitNotMadeError(ProblemExtensions, LanceNamespaceError):
    """A permit was refused; the problem body says why, and which field of the request and which object is at fault."""

    def __init__(self, told: str, *, refusal: str, field: _Field | None = None, place: int | None = None, code: ErrorCode = ErrorCode.INVALID_INPUT) -> None:
        super().__init__(told)
        self.code = code
        members = {"permit_refusal": refusal, "permit_field": field, "permit_object": place}
        self.extensions = {name: value for name, value in members.items() if value is not None}


#: The field at fault, by the reason. One that is not here is the person's own.
_AT_FAULT: Final[frozendict[permits.Refusal, _Field]] = frozendict(
    {"account_at_limit": "account", "account_offboarded": "account", "ends_in_the_past": "ends_at", "ends_too_late": "ends_at"}
)
#: What a refused caller is told, by the reason the audit record gives.
_TOLD: Final[frozendict[permits.Refusal, str]] = frozendict(
    {
        "person_at_limit": "you have {most:,} permits standing, the most one person may have: end one, or wait until one runs out",
        # With no number: what the caller did not give, other people did.
        "account_at_limit": "the account has as many permits standing as one account may: end one of yours that it no longer needs, or wait until one runs out",
        "ends_in_the_past": "ends_at is in the past",
        "ends_too_late": "ends_at is more than 24 hours away, the longest a permit lasts",
        "account_offboarded": "the account was offboarded, and can be given no permit",
        "person_offboarded": "the person was offboarded, and can give no permit",
    }
)


class _Asked(BaseModel):
    """One object of a request, by the name it gave."""

    model_config = ConfigDict(frozen=True)

    rung: write_judge.Rung
    named: write_judge.Named
    of: PermitObjectRequest


def _audit_refusal(body: PermitRequest, reason: str, *, subject: str) -> None:
    audit(AuditAction.PERMIT_MAKE, AuditOutcome.DENY, subject=subject, account=body.account, reason=reason)


def _asked(body: PermitRequest, *, subject: str) -> list[_Asked]:
    """The objects the request names, once it can be read as a permit for a machine account.

    Raises:
        PermitNotMadeError: The account is no machine account, or an id names no table or namespace inside a warehouse.
    """
    if not is_principal(body.account) or not Principal.parse(body.account).is_machine:
        _audit_refusal(body, "not_a_machine_account", subject=subject)
        told = f"{body.account!r} is not a machine account, named <idp-id>~<subject>"
        raise PermitNotMadeError(told, refusal="not_a_machine_account", field="account")
    asked: list[_Asked] = []
    for at, obj in enumerate(body.objects):
        try:
            segments = parse_identifier(obj.id)
            require_names(segments)
        except InvalidInputError as exc:
            _audit_refusal(body, "not_a_name", subject=subject)
            raise PermitNotMadeError(str(exc), refusal="not_a_name", field="objects", place=at) from exc
        if len(segments) < _SHORTEST[obj.kind]:
            _audit_refusal(body, "outside_a_namespace", subject=subject)
            raise PermitNotMadeError(f"{obj.id!r} names no {obj.kind} inside a warehouse", refusal="outside_a_namespace", field="objects", place=at)
        named = write_judge.Named(kind=obj.kind, segments=tuple(segments))
        asked.append(_Asked(rung=write_judge.Rung(relation=f"{obj.rung}_effective", on=named), named=named, of=obj))
    return asked


async def _held(asking: decisions.Authorization, resolver: Resolver, asked: Sequence[_Asked]) -> tuple[permits.Covered, ...]:
    """The objects asked for, each resolved once to its uuid, for a person who holds the rung asked on every one.

    Raises:
        PermitNotMadeError: The person does not hold one of the rungs, or its name holds no object; with the code and the
            words every door answers for that object, a 403 or the 404 of `decisions.refuse_as_absent`.
        ServiceUnavailableError: OpenFGA did not answer.
    """
    await resolver.read_settled_tables([one.named.segments for one in asked if one.named.kind == "table"])
    objects = [await resolve_rung(resolver, one.rung, user=asking.asker) for one in asked]
    rights = {
        str(at): decisions.Right(relation=one.rung.relation, obj=obj) for at, (one, obj) in enumerate(zip(asked, objects, strict=True)) if obj is not None
    }
    held = await _answers(asking, rights, about=rung_label(asked[0].rung)) if rights else {}
    covered: list[permits.Covered] = []
    for at, (one, obj) in enumerate(zip(asked, objects, strict=True)):
        name = fga_ids.canonical_object_id(list(one.named.segments))
        if obj is not None and held[str(at)]:
            covered.append(permits.Covered(kind=one.named.kind, uuid=uuid.UUID(obj.partition(":")[2]), name=name, rung=one.of.rung))
            continue
        label = rung_label(one.rung)
        refusal: LanceNamespaceError
        if obj is None:
            refusal = decisions.refusal_of_absent(user=asking.asker, relation=one.rung.relation, label=label)
        else:
            audit(AuditAction.AUTHZ, AuditOutcome.DENY, relation=one.rung.relation, subject=asking.subject, resource=obj, **{one.named.kind: name})
            refusal = PermissionDeniedError(f"{one.rung.relation} required on {label}")
        asked_on = [] if obj is None else [obj]
        try:
            await decisions.refuse_as_absent(asking.client, resolver, user=asking.asker, named=one.named, relation=one.rung.relation, asked=asked_on)
        except (TableNotFoundError, NamespaceNotFoundError) as absent:
            refusal = absent
        raise PermitNotMadeError(str(refusal), refusal="not_held", field="objects", place=at, code=refusal.code) from refusal
    return tuple(covered)


async def _require_active_warehouses(body: PermitRequest, resolver: Resolver, asked: Sequence[_Asked], *, subject: str) -> None:
    """Refuse a permit on an object in a deactivated warehouse.

    Raises:
        PermitNotMadeError: With the 403 every door answers there.
    """
    warehouses = [one.named.segments[0] for one in asked]
    for warehouse in sorted(set(warehouses)):
        try:
            await resolver.require_active_warehouse(warehouse)
        except PermissionDeniedError as exc:
            _audit_refusal(body, "warehouse_deactivated", subject=subject)
            place = warehouses.index(warehouse)
            raise PermitNotMadeError(str(exc), refusal="warehouse_deactivated", field="objects", place=place, code=exc.code) from exc


def _require_each_once(body: PermitRequest, covered: Sequence[permits.Covered], *, subject: str) -> None:
    """Refuse an object named twice, under one name or two.

    Raises:
        PermitNotMadeError: One is; the place told is its second.
    """
    uuids = [one.uuid for one in covered]
    for at, object_uuid in enumerate(uuids):
        if object_uuid in uuids[:at]:
            _audit_refusal(body, "named_twice", subject=subject)
            raise PermitNotMadeError("an object is named twice: a permit gives one rung on each", refusal="named_twice", field="objects", place=at)


@management_router.post("")
async def make_permit(
    *, body: PermitRequest, context: AuthzContextDep, resolver: ResolverDep, database: DatabaseDep, control: ControlEmitterDep, keyed: idem.KeyedDoorDep
) -> PermitView:
    """Give a machine account a permit, in the caller's own name.

    Requires that the caller is a person, and holds on every object the rung the permit gives there. The permit is made for
    all its objects or not at all. It lasts at most 24 hours, cannot be changed, and gives the account nothing the caller
    may not do at the time of a request.

    Refused with 400 (code 13) for an account that is a person or was offboarded, an object named twice, a warehouse in
    place of a namespace, an end that is past or more than 24 hours away, a person that has 1,000 permits standing
    already, and an account that has 10,000. Those last two pass once a permit ends or runs out.

    Refused with 403 for a machine account, for a person who was offboarded, for a rung the caller does not hold and for an
    object in a deactivated warehouse; an object that does not exist or that the caller may not see is answered as at every
    door. `permit_refusal` in the problem body says why the permit was not made, `permit_field` which field is at fault, and
    `permit_object` which object, by its place in the list.
    """
    asking = _person(context)
    asked = _asked(body, subject=asking.subject)
    covered = await _held(asking, resolver, asked)
    await _require_active_warehouses(body, resolver, asked, subject=asking.subject)
    _require_each_once(body, covered, subject=asking.subject)
    converge = await keyed.begin(target=fga_ids.user_object(body.account), takeover="unknown")
    if converge.replay is not None:
        return PermitView.model_validate(converge.replay.body)
    async with database.writing() as session:
        made = await permits.make(session, permits.NewPermit(person=asking.subject, account=body.account, ends_at=body.ends_at, objects=covered))
        owed = None
        if isinstance(made, permits.Permit):
            owed = await owe_control(
                control,
                session,
                action="permit_made",
                object_type="permit",
                object_id=permit_endings.object_id(made.id),
                actor=actor_of(context.token),
                extra={"subject": fga_ids.user_object(made.person), "account": made.account, "ends_at": made.ends_at.isoformat()},
            )
    if not isinstance(made, permits.Permit):
        _audit_refusal(body, made, subject=asking.subject)
        code = ErrorCode.PERMISSION_DENIED if made == "person_offboarded" else ErrorCode.INVALID_INPUT
        raise PermitNotMadeError(_TOLD[made].format(most=permits.MOST_OF_A_PERSON), refusal=made, field=_AT_FAULT.get(made), code=code)
    audit(
        AuditAction.PERMIT_MAKE,
        AuditOutcome.SUCCESS,
        subject=asking.subject,
        resource=permit_endings.object_id(made.id),
        account=made.account,
        ends_at=made.ends_at.isoformat(),
        objects=",".join(f"{one.rung}@{one.kind}:{one.uuid}" for one in made.objects),
    )
    await control.send(owed)
    answer = _shown(made, to=asking.subject, sight=_OWN)
    await converge.remember(200, answer)
    return answer


@management_router.get("")
async def list_permits(
    *,
    context: AuthzContextDep,
    database: DatabaseDep,
    limit: ListLimit,
    project: Annotated[
        str | None, Query(pattern=f"^{CONTROL_ID_PATTERN}$", description="List the permits that cover an object in this project, for who administers it.")
    ] = None,
    everyone: Annotated[bool, Query(description="List every permit of the estate, for its admin. Not together with `project`.")] = False,
    page_token: str | None = None,
) -> PermitPage:
    """List the caller's own permits, the latest made first, a page at a time.

    With `project`, the permits that cover an object in that project: requires `can_administer` on it, or
    `can_administer_authz` on the estate, and anyone else gets a missing project's 404. With `everyone`, every permit:
    requires `can_administer_authz` on the estate. An administrator sees of each permit only the objects in projects they
    administer, and how many more it covers.

    A permit is listed for at least 90 days after it ended.
    """
    asking = _person(context)
    if everyone and project is not None:
        raise InvalidInputError("ask for a project's permits or for everyone's, not for both")
    if everyone:
        await asking.require(_ADMINISTERS_THE_ESTATE, context.settings.fga_root_object)
    if project is not None:
        doors = [
            decisions.Right(relation=_ADMINISTERS_THE_ESTATE, obj=context.settings.fga_root_object),
            decisions.Right(relation=_ADMINISTERS_A_PROJECT, obj=fga_ids.project_object(project)),
        ]
        if not await decisions.holds_any(asking.client, user=asking.asker, doors=doors):
            decisions.audit_refusal_of_any(user=asking.asker, doors=doors, about=fga_ids.project_object(project))
            raise ProjectNotFoundError(f"project not found: {project}")
    after = read_listing_token(page_token, permits.ListingKey)
    person = asking.subject if project is None and not everyone else None
    async with database.reading() as session:
        if project is not None and await project_registry.get_project(session, project) is None:
            raise ProjectNotFoundError(f"project not found: {project}")
        found = await permits.page(session, person=person, project=project, after=after, limit=limit + 1)
    page = found[:limit]
    sight = _Sight(estate=everyone)
    if project is not None and page:
        sight = await _sight(context, asking, page, about=fga_ids.project_object(project))
    more = permits.ListingKey(made_at=page[-1].made_at, id=page[-1].id) if len(found) > limit else None
    return PermitPage(permits=[_shown(permit, to=asking.subject, sight=sight) for permit in page], page_token=listing_token(more))


@management_router.get("/{permit_id}")
async def read_permit(*, permit_id: uuid.UUID, context: AuthzContextDep, database: DatabaseDep) -> PermitView:
    """Return a permit, standing or not.

    Its person sees it whole, and so does a caller with `can_administer_authz` on the estate. A caller with
    `can_administer` on the project of an object in it sees the objects in such projects. Anyone else gets the 404 of a
    permit that does not exist.
    """
    asking = _person(context)
    permit, sight = await _visible(permit_id, context=context, asking=asking, database=database)
    return _shown(permit, to=asking.subject, sight=sight)


@management_router.post("/{permit_id}/end")
async def end_permit(*, permit_id: uuid.UUID, context: AuthzContextDep, database: DatabaseDep, control: ControlEmitterDep) -> PermitView:
    """End a permit now, whole, for good.

    Allowed to everybody who may read it: its person, a caller with `can_administer` on the project of an object in it, and
    one with `can_administer_authz` on the estate. Ending one that has ended or run out changes nothing, and answers it as
    it stands.
    """
    asking = _person(context)
    seen, sight = await _visible(permit_id, context=context, asking=asking, database=database)
    how: PermitEnding = "person" if seen.person == asking.subject else "administrator"
    async with database.writing() as session:
        ended = await permits.end(session, permit_id, by=asking.subject, how=how)
        permit = await permits.read(session, permit_id)
        if permit is None:
            raise PermitNotFoundError(f"permit not found: {permit_id}")
        owed = None if ended is None else await control.owe(session, permit_endings.event_of(ended, actor=actor_of(context.token)))
    if ended is not None:
        permit_endings.audit_ended([ended], subject=asking.subject)
        await control.send(owed)
    return _shown(permit, to=asking.subject, sight=sight)

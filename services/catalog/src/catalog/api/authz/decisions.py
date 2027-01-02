"""One permission question, asked of OpenFGA, audited, and refused.

An unwired client and an OpenFGA outage both raise 503, so neither is ever read as an allow.
"""

import logging
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from functools import partial
from typing import Any, Final
from uuid import uuid4

from lance_namespace import (
    NamespaceNotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
    TableNotFoundError,
    UnauthenticatedError,
    UnsupportedOperationError,
)
from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple
from pydantic import BaseModel, ConfigDict, SkipValidation

from catalog.api import idempotency
from catalog.api.authz.context import AuthzContext
from catalog.api.authz.objects import object_told_to, resolve_rung, rung_label, standing_ancestors, trashed_at_or_above, within
from catalog.api.authz.rungs import UUID_KEYED
from catalog.api.dependencies import Resolver
from catalog.core import write_judge
from catalog.services import object_uuids, project_gates, projects
from lakehouse.governed import fga_ids, fga_model, fga_reads
from lakehouse.governed.asker import Asker, PresentedPermit
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.fga_resilience import ONE_ATTEMPT
from lakehouse.governed.settings import FgaSettings
from lakehouse.records.trash import TrashRecord


__all__ = [
    "Authorization",
    "Beside",
    "Right",
    "audit_denied",
    "audit_refusal_of_any",
    "authorization",
    "check_all_recording_outage",
    "check_recording_outage",
    "holds_any",
    "lack_recording_outage",
    "record_undeclared",
    "recording_outage",
    "refusal_of_absent",
    "refusal_of_any",
    "refuse_as_absent",
    "require_audited",
    "require_fga",
    "require_rung",
    "require_trashed",
    "require_wired",
    "said_of_the_wait",
    "showing_labels",
    "shown_labels_of",
    "wired",
]


log = logging.getLogger(__name__)

#: The relation that shows an object.
_SIGHT: Final = "can_get_metadata"
#: The relations on a project that show its labels.
_SEES_LABELS: Final = ("member", "can_define_lock")
#: Said of a lock where OpenFGA did not answer whether one refused.
_LOCK_UNKNOWN: Final = "unknown"


def record_undeclared(path: str, fga_type: str, suffix: str, *, user: Asker, obj: str) -> None:
    """Log and audit the refusal of a route no rung is declared for.

    The caller's 500 is redacted, so the ERROR line is where an operator finds which route it was.
    """
    log.error("undeclared_door", extra={"path": path, "fga_type": fga_type, "suffix": suffix})
    audit(AuditAction.AUTHZ, AuditOutcome.FAILURE, subject=user.subject, resource=obj, reason="undeclared_door", suffix=suffix)


async def recording_outage[T](answer: Awaitable[T], *, user: Asker, relation: str, obj: str, **recorded: str) -> T:
    """`answer`, an OpenFGA outage audited as a failure of `relation` on `obj`."""
    try:
        return await answer
    except ServiceUnavailableError:
        fields = {"resource": obj, **recorded, "reason": "authz_unavailable"}
        audit(AuditAction.AUTHZ, AuditOutcome.FAILURE, relation=relation, subject=user.subject, **fields)
        raise


async def check_recording_outage(
    client: OpenFgaClient, *, user: Asker, relation: str, obj: str, context: Mapping[str, Any] | None = None, **recorded: str
) -> bool:
    """Whether `user` holds `relation` on `obj`. An outage is audited as a failure; the verdict is the caller's to audit.

    Args:
        client: The OpenFGA client.
        user: The caller.
        relation: The relation asked.
        obj: The OpenFGA object.
        context: What a condition is evaluated against in place of now (`fga_reads.condition_context`).
        **recorded: Fields of the outage's audit record, over its defaults.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer.
    """
    answer = fga_reads.check(client, user=user, relation=relation, obj=obj, context=context)
    return await recording_outage(answer, user=user, relation=relation, obj=obj, **recorded)


async def lack_recording_outage(
    client: OpenFgaClient, *, user: Asker, permit: PresentedPermit, relation: str, obj: str, context: Mapping[str, Any] | None = None, **recorded: str
) -> fga_reads.Lack | None:
    """Which of the three `user` needs under `permit` is missing for `relation` on `obj`, or `None` where all three hold it.

    An outage is audited as a failure; the verdict is the caller's to audit.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer.
    """
    answer = fga_reads.lacking(client, user=user, permit=permit, relation=relation, objects=[obj], context=context)
    return (await recording_outage(answer, user=user, relation=relation, obj=obj, **recorded))[obj]


class Beside(BaseModel):
    """Another question about the same object, asked in the call that decides the first."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    relation: str
    #: Used in place of the first question's context; `None` for the same.
    context: frozendict[str, Any] | None = None
    #: Whether holding it admits the caller in place of the first, which is then not audited.
    admits: bool = False


async def check_all_recording_outage(
    client: OpenFgaClient, *, user: Asker, relation: str, beside: Sequence[Beside], obj: str, context: Mapping[str, Any] | None = None, **recorded: str
) -> tuple[bool, dict[str, bool]]:
    """Whether `user` holds `relation` on `obj`, and each relation of `beside`, asked in one call.

    An outage is audited once, under `relation`.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer all of them.
        PermissionDeniedError: `user` acts under a permit, which this does not hold it to.
    """
    subject = fga_ids.user_object(user.alone)
    questions = {"asked": fga_reads.CheckQuestion(fga_user=subject, relation=relation, obj=obj)} | {
        f"beside {one.relation}": fga_reads.CheckQuestion(fga_user=subject, relation=one.relation, obj=obj, context=one.context) for one in beside
    }
    answer = fga_reads.check_each(client, questions, context=None if context is None else dict(context))
    held = await recording_outage(answer, user=user, relation=relation, obj=obj, **recorded)
    return held["asked"], {one.relation: held[f"beside {one.relation}"] for one in beside}


def _named(obj: str, label: str | None) -> dict[str, str]:
    """The audit field that names a table or namespace, whose uuid tells nobody which one it was once it is gone."""
    kind = obj.partition(":")[0]
    return {kind: label.removeprefix(f"{kind}:")} if label is not None and kind in UUID_KEYED else {}


async def require_audited(
    client: OpenFgaClient,
    *,
    user: Asker,
    relation: str,
    obj: str,
    label: str | None = None,
    context: Mapping[str, Any] | None = None,
    beside: Sequence[Beside] = (),
    **recorded: str,
) -> dict[str, bool]:
    """Refuse unless `user` holds `relation` on `obj`, the decision audited.

    Under a permit the audit record of a refusal says which of the three was missing (`fga_reads.Lack`), and the caller is
    told nothing of it.

    Args:
        client: The OpenFGA client.
        user: The caller.
        relation: The relation asked.
        obj: The OpenFGA object.
        label: What the refusal names: a table's or namespace's name, so that it reads the same whether the name holds an
            object or not. The audit record then carries the name too.
        context: As in `check_recording_outage`.
        beside: More questions to ask about `obj` in the same call. They decide nothing here and are not audited, but for one
            that admits the caller (`Beside.admits`). Not asked under a permit.
        **recorded: More fields of the audit record.

    Returns:
        The answer to each of `beside`, by relation; empty when none was asked.

    Raises:
        PermissionDeniedError: The caller holds neither the relation nor one that admits it in its place.
        ServiceUnavailableError: OpenFGA did not answer.
    """
    fields = {**_named(obj, label), **recorded}
    held_beside: dict[str, bool] = {}
    if user.permit is not None:
        lack = await lack_recording_outage(client, user=user, permit=user.permit, relation=relation, obj=obj, context=context, **fields)
        allowed = lack is None
        fields |= {} if lack is None else {"reason": lack.value}
    elif not beside:
        allowed = await check_recording_outage(client, user=user, relation=relation, obj=obj, context=context, **fields)
    else:
        allowed, held_beside = await check_all_recording_outage(client, user=user, relation=relation, beside=beside, obj=obj, context=context, **fields)
    for one in beside:
        if one.admits and held_beside.get(one.relation):
            audit(AuditAction.AUTHZ, AuditOutcome.ALLOW, relation=one.relation, subject=user.subject, resource=obj)
            return held_beside
    if not allowed:
        await audit_denied(client, user=user, relation=relation, refused={obj: fields}, context=context)
        log.info("access_denied", extra={"relation": relation, "object": obj})
        raise PermissionDeniedError(f"{relation} required on {label or obj}")
    audit(AuditAction.AUTHZ, AuditOutcome.ALLOW, relation=relation, subject=user.subject, resource=obj, **fields)
    return held_beside


async def audit_denied(
    client: OpenFgaClient, *, user: Asker, relation: str, refused: Mapping[str, Mapping[str, str]], context: Mapping[str, Any] | None = None
) -> None:
    """Audit that `user` was refused `relation` on each object of `refused`, and whether a lock refused it.

    It never raises for what it cannot ask, since the refusal stands either way. Nothing the caller is answered may tell of a
    lock: somebody who is not cleared must not learn that one is what refused them.

    Args:
        client: The OpenFGA client.
        user: The caller, its permit covering what it reaches.
        relation: The relation refused.
        refused: The other fields of each record, by the OpenFGA object refused.
        context: What the refused question was asked with.
    """
    told = dict.fromkeys(refused, _LOCK_UNKNOWN)
    try:
        told = await _what_locks_refuse(client, user=user, relation=relation, objects=refused, context=context)
    finally:
        # A request stopped while it asks leaves its records too.
        for obj, fields in refused.items():
            lock = {"lock": told[obj]} if obj in told else {}
            audit(AuditAction.AUTHZ, AuditOutcome.DENY, relation=relation, subject=user.subject, resource=obj, **fields, **lock)


async def _what_locks_refuse(
    client: OpenFgaClient,
    *,
    user: Asker,
    relation: str,
    objects: Iterable[str],
    context: Mapping[str, Any] | None = None,
    contextual_tuples: tuple[ClientTuple, ...] = (),
) -> dict[str, str]:
    """What the audit record says of a lock, for each of `objects` where `relation` was refused and a lock did or may have.

    Under a permit the account and the person must both be let past a lock, so both are asked. Where the permit itself does
    not cover the object, nobody was asked for the relation and nobody is asked here.
    """
    subjects = [user.subject] if user.permit is None else [user.subject, user.permit.person]
    asked = [
        (obj, fga_reads.CheckQuestion(fga_user=fga_ids.user_object(subject), relation=lock, obj=obj, contextual_tuples=contextual_tuples))
        for obj in objects
        if user.permit is None or user.permit.covers(relation, obj)
        if (lock := fga_model.lock_subtracted(obj.partition(":")[0], relation)) is not None
        for subject in subjects
    ]
    if not asked:
        return {}
    questions = {str(n): question for n, (_, question) in enumerate(asked)}
    try:
        held = await fga_reads.check_each(client, questions, context=context, retry=ONE_ATTEMPT)
    except ServiceUnavailableError:
        return {obj: _LOCK_UNKNOWN for obj, _ in asked}
    return {obj: "refused" for n, (obj, _) in enumerate(asked) if held[str(n)]}


def refusal_of_absent(*, user: Asker, relation: str, label: str, **recorded: str) -> PermissionDeniedError:
    """The refusal of `relation` on a name that holds no object, audited under the name with the fields `recorded`."""
    fields = {**_named(label, label), **recorded}
    audit(AuditAction.AUTHZ, AuditOutcome.DENY, relation=relation, subject=user.subject, resource=label, reason="no_such_object", **fields)
    log.info("access_denied", extra={"relation": relation, "object": label})
    return PermissionDeniedError(f"{relation} required on {label}")


async def require_rung(
    client: OpenFgaClient,
    resolver: Resolver,
    *,
    user: Asker,
    rung: write_judge.Rung,
    context: Mapping[str, Any] | None = None,
    absent_succeeds: bool = False,
    beside: Sequence[Beside] = (),
    **recorded: str,
) -> str:
    """Refuse unless `user` holds `rung` on the object its name resolves to, and return that object.

    A name that holds no object is refused in the same words, so the refusal does not tell the two apart. A refusal on a
    name is told as `refuse_as_absent` tells it, whatever the relation; one on an OpenFGA id is always a 403.

    A repeat of a request under the same `Idempotency-Key` may come after its first attempt dropped, deregistered or
    renamed the object. It is asked the rung on the object the first attempt acted on, so a caller whose grants were
    revoked since is refused. An object that holds no tuple any more, as after a deregister, can be asked nothing, and the
    repeat is given the first attempt's answer. Neither holds under a permit: a name that holds no object is absent then.

    Args:
        client: The OpenFGA client.
        resolver: The request's name resolver.
        user: The caller.
        rung: The relation, and the object or the name it is asked on. For one that makes an owner, whether `user` holds it
            without a time limit is asked in the same call and left on `resolver` (`Resolver.may_create_for_good`).
        context: As in `check_recording_outage`. Not used for a name in the trash.
        absent_succeeds: Whether the endpoint answers a not found with success. One raised for a name that holds no object
            is then no refusal, and is not audited; one that hides an object the caller may not act on is.
        beside: More relations the endpoint will need on the same object, asked in the same call and their answers left on
            `resolver` (`Resolver.answered`). One may admit the caller in place of the rung (`Beside.admits`). Not asked for a
            name in the trash, nor for a rung that makes an owner.
        **recorded: More fields of the audit record.

    Raises:
        PermissionDeniedError: The caller holds neither the rung nor what admits it in its place, or the name holds no object.
        ProjectWaitsForLocksError: The same, and `said_of_the_wait` tells the caller of the project's wait.
        TableNotFoundError: As in `refuse_as_absent`.
        NamespaceNotFoundError: As in `refuse_as_absent`.
        ServiceUnavailableError: OpenFGA did not answer.
        UnidentifiedTableError: The first attempt under the key acted on a table no uuid identifies.
        AnsweredUnderTheKeyError: The first attempt under the key succeeded and its object holds no tuple; carries the
            answer to give.
    """
    label = rung_label(rung)
    if not isinstance(rung.on, str) and rung.on.in_trash:
        segments = list(rung.on.segments)
        trashed = await resolver.trashed(rung.on.kind, segments)
        if trashed:
            return await require_trashed(client, resolver, user=user, relation=rung.relation, named=rung.on, label=label, trashed=trashed, **recorded)
        resolver.admit_trashed(rung.on.kind, segments, [])
    obj = await resolve_rung(resolver, rung, user=user)
    if not isinstance(rung.on, str):
        user = await within(resolver, user, list(rung.on.segments), obj=obj)
        if obj is None:
            if user.permit is None:
                obj = await _object_of_the_first_attempt(client, resolver, subject=user.subject, relation=rung.relation, named=rung.on, label=label)
            else:
                await _ask_as_of_a_hidden_one(client, resolver, user=user, permit=user.permit, relation=rung.relation, named=rung.on, label=label)
        if obj is None and absent_succeeds:
            await refuse_as_absent(client, resolver, user=user, named=rung.on, relation=rung.relation, asked=[])
            raise refusal_of_absent(user=user, relation=rung.relation, label=label, **recorded)
    try:
        if obj is None:
            raise refusal_of_absent(user=user, relation=rung.relation, label=label, **recorded)
        await _ask_and_keep(
            partial(require_audited, client, user=user, relation=rung.relation, obj=obj, label=label, context=context, **recorded),
            resolver,
            rung=rung,
            obj=obj,
            beside=beside,
        )
    except PermissionDeniedError as exc:
        if isinstance(rung.on, str):
            raise
        await refuse_as_absent(client, resolver, user=user, named=rung.on, relation=rung.relation, asked=[] if obj is None else [obj])
        if (waits := await said_of_the_wait(client, resolver, user=user, named=rung.on, relation=rung.relation)) is None:
            raise
        raise project_gates.ProjectWaitsForLocksError(f"{exc}: {waits}") from exc
    return obj


async def said_of_the_wait(client: OpenFgaClient, resolver: Resolver, *, user: Asker, named: write_judge.Named, relation: str) -> str | None:
    """What a refusal of `relation` adds while the project waits for its locks, or `None`.

    It is added only for a caller who sees the project, and is the same whether the name holds an object or not. Which locks
    are missing is told to whoever may see the project's labels. Nothing is asked for a project that does not wait.
    """
    if fga_model.lock_subtracted(named.kind, relation) is None or (project := await resolver.waiting_project(named.segments[0])) is None:
        return None
    on = fga_ids.project_object(project)
    asked = dict.fromkeys((*_SEES_LABELS, _SIGHT), on) | {"can_list_all_projects": resolver.settings.fga_root_object}
    subject = fga_ids.user_object(user.subject)
    questions = {right: fga_reads.CheckQuestion(fga_user=subject, relation=right, obj=obj) for right, obj in asked.items()}
    try:
        held = await fga_reads.check_each(client, questions, retry=ONE_ATTEMPT)
    except ServiceUnavailableError:
        return None
    if not any(held.values()):
        return None
    said = f"project {project!r} waits for the locks it expects, and until they stand nobody reads or writes rows in it"
    # An agent that a person lets act for them is told no more than that.
    if user.permit is not None or not any(held[right] for right in (*_SEES_LABELS, "can_list_all_projects")):
        return said
    database = await resolver.database()
    async with database.reading() as session:
        record = await projects.get_project_record(session, project)
        missing = await project_gates.missing(session, project, record.expects_locks) if record is not None else []
    return f"{said}; missing: {', '.join(missing)}" if missing else said


async def _ask_and_keep(
    ask: Callable[..., Awaitable[dict[str, bool]]], resolver: Resolver, *, rung: write_judge.Rung, obj: str, beside: Sequence[Beside]
) -> None:
    """Ask `rung`, and leave on `resolver` the answers to what was asked beside it."""
    if rung.makes_owner:
        held = await ask(beside=(Beside(relation=rung.relation, context=fga_reads.PAST_EVERY_BOX),))
        resolver.keep_create_right(for_good=held.get(rung.relation, False))
        return
    for relation, answer in (await ask(beside=beside)).items():
        resolver.keep_answer(relation, obj, held=answer)


async def _ask_as_of_a_hidden_one(
    client: OpenFgaClient, resolver: Resolver, *, user: Asker, permit: PresentedPermit, relation: str, named: write_judge.Named, label: str
) -> None:
    """Ask, for a name that holds no object, what an object hidden from `user` under `permit` would be asked, and drop the answer.

    Without it an absent name would be refused sooner than a hidden one, and would be answered while OpenFGA is down. Each part
    of the name that holds nothing is asked about as an object with no grant of its own beneath the part above it, since what the
    permit's person sees from above decides how many questions there are.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer.
    """
    segments = list(named.segments)
    edges: list[ClientTuple] = []
    chain: list[str] = []
    for depth in range(1, len(segments) + 1):
        kind = named.kind if depth == len(segments) else "namespace"
        standing = await object_told_to(user, resolver, kind, segments=segments[:depth])
        obj = standing or fga_ids.object_of(kind, str(uuid4()))
        if standing is None and chain:
            edges.append(ClientTuple(user=chain[-1], relation="parent", object=obj))
        chain.append(obj)
    reaching, beneath = permit.reaching(chain), tuple(edges)
    for asked in dict.fromkeys((relation, _SIGHT)):
        answer = fga_reads.lacking(client, user=user, permit=reaching, relation=asked, objects=chain[-1:], contextual_tuples=beneath)
        await recording_outage(answer, user=user, relation=relation, obj=label, **_named(label, label))
        if asked == relation:
            refused = user.model_copy(update={"permit": reaching})
            await _what_locks_refuse(client, user=refused, relation=relation, objects=chain[-1:], contextual_tuples=beneath)


async def _object_of_the_first_attempt(
    client: OpenFgaClient, resolver: Resolver, *, subject: str, relation: str, named: write_judge.Named, label: str
) -> str | None:
    """The object the first attempt under the request's `Idempotency-Key` acted on, for a name that holds none now.

    Raises:
        UnidentifiedTableError: As in `require_rung`.
        AnsweredUnderTheKeyError: As in `require_rung`.
        ServiceUnavailableError: OpenFGA did not answer.
    """
    segments = list(named.segments)
    claim = await idempotency.captured_object(resolver.request, subject=subject, name=fga_ids.canonical_object_id(segments))
    if claim is None:
        return None
    if claim.object == fga_ids.addressed_object(named.kind, segments):
        # The first attempt acted on a table no uuid identifies, so the key holds its name.
        raise object_uuids.UnidentifiedTableError(segments)
    if claim.answer is not None and not (await fga_reads.read_tuples(client, obj=claim.object, page_size=1))[0]:
        fields = _named(claim.object, label)
        audit(AuditAction.AUTHZ, AuditOutcome.ALLOW, relation=relation, subject=subject, resource=claim.object, reason="answered_under_key", **fields)
        audit(AuditAction.IDEMPOTENT_REPLAY, AuditOutcome.SUCCESS, subject=subject, resource=claim.object, **fields)
        raise idempotency.AnsweredUnderTheKeyError(claim.answer)
    return claim.object


async def require_trashed(
    client: OpenFgaClient,
    resolver: Resolver,
    *,
    user: Asker,
    relation: str,
    named: write_judge.Named,
    label: str,
    trashed: list[TrashRecord],
    **recorded: str,
) -> str:
    """Ask `relation` on each of `trashed`, admit those the caller holds it on to `resolver`, and return one of them.

    Several dropped objects may have had one name, each with grants of its own. The endpoint sees only the admitted ones,
    so the uuids it lists to choose from name nothing the caller holds no grant on. Each admitted one is audited, and the
    others only where none is admitted, as one denial. `recorded` is as in `require_rung`.

    Raises:
        PermissionDeniedError: The caller holds the relation on none of them.
        TableNotFoundError: As in `refuse_as_absent`.
        NamespaceNotFoundError: As in `refuse_as_absent`.
        ServiceUnavailableError: OpenFGA did not answer.
    """
    objects = {fga_ids.object_of(named.kind, record.uuid): record for record in trashed}
    allowed = await fga_reads.batch_check(client, user=user, relation=relation, objects=sorted(objects))
    fields = {named.kind: fga_ids.canonical_object_id(list(named.segments)), **recorded}
    admitted = {obj: record for obj, record in objects.items() if allowed.get(obj, False)}
    for obj in sorted(admitted):
        audit(AuditAction.AUTHZ, AuditOutcome.ALLOW, relation=relation, subject=user.subject, resource=obj, **fields)
    resolver.admit_trashed(named.kind, list(named.segments), list(admitted.values()))
    if not admitted:
        about = fga_ids.addressed_object(named.kind, list(named.segments))
        audit_refusal_of_any(user=user, doors=[Right(relation=relation, obj=obj) for obj in sorted(objects)], about=about, **fields)
        log.info("access_denied", extra={"relation": relation, "object": label})
        await refuse_as_absent(client, resolver, user=user, named=named, relation=relation, asked=sorted(objects))
        raise PermissionDeniedError(f"{relation} required on {label}")
    return next(iter(admitted))


class Right(BaseModel):
    """One relation on one OpenFGA object, or on any object of a type where `obj` is the type alone."""

    model_config = ConfigDict(frozen=True)

    relation: str
    obj: str


def showing_labels(project: str, *, root: str) -> tuple[Right, ...]:
    """The rights of which each one shows the project's labels and the names of its locks. `root` is the estate's object."""
    on_project = (Right(relation=relation, obj=fga_ids.project_object(project)) for relation in _SEES_LABELS)
    return (*on_project, Right(relation="can_list_all_projects", obj=root))


async def shown_labels_of(authz: Authorization, projects: Collection[str], *, root: str) -> set[str]:
    """Those of `projects` whose labels the caller may see, asked in one batch. Under a permit there are none.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer.
    """
    if not projects or authz.asker.permit is not None:
        return set()
    showing = {project: showing_labels(project, root=root) for project in projects}
    user = fga_ids.user_object(authz.subject)
    asked = {f"{right.relation} {right.obj}": right for rights in showing.values() for right in rights}
    questions = {key: fga_reads.CheckQuestion(fga_user=user, relation=right.relation, obj=right.obj) for key, right in asked.items()}
    answers = await recording_outage(fga_reads.check_each(authz.client, questions), user=authz.asker, relation="can_list_all_projects", obj=root)
    held = {right for key, right in asked.items() if answers[key]}
    return {project for project, rights in showing.items() if held.intersection(rights)}


async def holds_any(client: OpenFgaClient, *, user: Asker, doors: Sequence[Right]) -> bool:
    """Whether the caller holds one of `doors`. The first one held is audited.

    A "no" is not audited: the caller of this function may still admit the request, and calls `refusal_of_any` if not.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer about one of them.
    """
    for door in doors:
        if await check_recording_outage(client, user=user, relation=door.relation, obj=door.obj):
            audit(AuditAction.AUTHZ, AuditOutcome.ALLOW, relation=door.relation, subject=user.subject, resource=door.obj)
            return True
    return False


class _Refusal(BaseModel):
    """How a refusal is told: the audit record's fields, the log line's, and the answer's words."""

    model_config = ConfigDict(frozen=True)

    audited: dict[str, str]
    logged: dict[str, str]
    words: str


def _refusal(doors: Sequence[Right], *, about: str) -> _Refusal:
    """The refusal of a caller who holds none of `doors`: one right is named by itself, and several as a choice."""
    if len(doors) == 1:
        relation, obj = doors[0].relation, doors[0].obj
        return _Refusal(audited={"relation": relation, "resource": obj}, logged={"relation": relation, "object": obj}, words=f"{relation} required on {obj}")
    wanted = " or ".join(f"{door.relation} on {door.obj}" for door in doors)
    return _Refusal(
        audited={"any_of": ",".join(f"{door.relation}@{door.obj}" for door in doors), "resource": about},
        logged={"relation": "any_of", "object": wanted},
        words=f"one of [{wanted}] required",
    )


def audit_refusal_of_any(*, user: Asker, doors: Sequence[Right], about: str, **recorded: str) -> None:
    """Audit one denial of a request that any of `doors` would have admitted.

    Args:
        user: The caller.
        doors: The rights asked.
        about: What the request is about, recorded as the resource where there are several doors.
        **recorded: More fields of the audit record.
    """
    audit(AuditAction.AUTHZ, AuditOutcome.DENY, subject=user.subject, **_refusal(doors, about=about).audited, **recorded)


def refusal_of_any(*, user: Asker, doors: Sequence[Right], about: str) -> PermissionDeniedError:
    """The refusal of a caller who holds none of `doors`, audited as `audit_refusal_of_any` audits it."""
    audit_refusal_of_any(user=user, doors=doors, about=about)
    refusal = _refusal(doors, about=about)
    log.info("access_denied", extra=refusal.logged)
    return PermissionDeniedError(refusal.words)


def require_wired(client: OpenFgaClient | None) -> OpenFgaClient:
    """The client, or a `ServiceUnavailableError` where authorization is on and none is wired."""
    if client is None:
        raise ServiceUnavailableError("authorization service is not available")
    return client


def wired(settings: FgaSettings, client: OpenFgaClient | None) -> OpenFgaClient | None:
    """The client to write and read grants with, `None` only where the settings turn authorization off.

    A caller that read a missing client as "off" would, where the client failed to build, silently leave a new object
    without an owner, or keep a dropped object's grants.

    Raises:
        ServiceUnavailableError: Authorization is on and no client is wired.
    """
    return require_wired(client) if settings.fga_enabled else None


def require_fga(settings: FgaSettings, client: OpenFgaClient | None, *, feature: str) -> OpenFgaClient:
    """The client, for an endpoint that has nothing to answer where authorization is off.

    Raises:
        UnsupportedOperationError: Authorization is off; the message names `feature`.
        ServiceUnavailableError: Authorization is on and no client is wired.
    """
    if not settings.fga_enabled:
        raise UnsupportedOperationError(f"{feature} requires OpenFGA (this stack runs auth-off)")
    return require_wired(client)


class Authorization(BaseModel):
    """The wired client and the caller a request is decided for."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    client: SkipValidation[OpenFgaClient]
    asker: Asker

    @property
    def subject(self) -> str:
        """The caller's principal key, to record or compare. A question to OpenFGA takes `asker`."""
        return self.asker.subject

    def reaching(self, *chains: Iterable[str]) -> Authorization:
        """The same, its permit covering what is beneath an object it covers (`PresentedPermit.reaching`)."""
        if self.asker.permit is None:
            return self
        return Authorization(client=self.client, asker=self.asker.model_copy(update={"permit": self.asker.permit.reaching(*chains)}))

    async def require(self, relation: str, obj: str, *, label: str | None = None, **recorded: str) -> None:
        """Refuse as `require_audited` does unless the caller holds `relation` on `obj`."""
        await require_audited(self.client, user=self.asker, relation=relation, obj=obj, label=label, context=None, beside=(), **recorded)

    async def batch_check(self, relation: str, objects: Sequence[str], *, lists: fga_reads.SightLists | None = None) -> dict[str, bool]:
        """Whether the caller holds `relation` on each of `objects`; `lists` is `fga_reads.check_each`'s."""
        return await fga_reads.batch_check(self.client, user=self.asker, relation=relation, objects=list(objects), lists=lists)


def authorization(context: AuthzContext) -> Authorization | None:
    """The client and the caller a decision is asked with, `None` only with FGA off, when every decision allows.

    Raises:
        ServiceUnavailableError: FGA is on and unwired.
        UnauthenticatedError: FGA is on and nobody is signed in.
    """
    if not context.settings.fga_enabled:
        return None
    wired = require_wired(context.client)
    if context.token is None:
        raise UnauthenticatedError("authentication required")
    return Authorization(client=wired, asker=context.token.asker)


async def refuse_as_absent(client: OpenFgaClient, resolver: Resolver, *, user: Asker, named: write_judge.Named, relation: str, asked: Sequence[str]) -> None:
    """Refuse as not found, to a caller who can see something above the name; otherwise return.

    The caller of this function raises its 403 when this returns. The 404 is the same for a name that holds nothing and for
    an object the caller cannot see: telling the two apart would name every object the listings hide. A caller who sees the
    object is told which permission is missing, and one who sees nothing above the name is told nothing about it.

    Args:
        client: The OpenFGA client.
        resolver: The request's name resolver.
        user: The caller.
        named: The table or namespace the request names.
        relation: The refused permission.
        asked: The OpenFGA objects it was asked on; empty for a name that holds none.

    Raises:
        TableNotFoundError: The request named a table.
        NamespaceNotFoundError: The request named a namespace.
        ServiceUnavailableError: OpenFGA or the catalog's database did not answer. A 403 in its place would tell an absent name
            from a hidden one, whose first question an outage answers 503.
    """
    segments = list(named.segments)
    refused = frozenset(asked) if relation == _SIGHT else frozenset()
    if not await _hidden_beneath_what_is_seen(client, resolver, user=user, named=named, asked=asked, refused=refused):
        return
    absent = TableNotFoundError if named.kind == "table" else NamespaceNotFoundError
    raise absent(f"{named.kind} {fga_ids.canonical_object_id(segments)!r} not found")


async def _hidden_beneath_what_is_seen(
    client: OpenFgaClient, resolver: Resolver, *, user: Asker, named: write_judge.Named, asked: Sequence[str], refused: frozenset[str]
) -> bool:
    """Whether a refused caller may be answered that the name holds nothing, which is said alike of an object hidden from it.

    True only where both of these hold:

    - The caller holds `can_get_metadata` on a namespace or warehouse above the name, at any depth, or on an object
      dropped into the trash at the name or above it. Every standing ancestor is asked: stopping at a hidden one would
      answer names beneath it differently from names beneath an absent one.
    - The caller sees neither what the name holds now nor any of `asked`, which a dropped object may be. It was told already
      that it does not see those in `refused`, so they are not asked again.

    False when the trash cannot be read.
    """
    segments = list(named.segments)
    try:
        live = await object_told_to(user, resolver, named.kind, segments=segments)
        if await _reads_any(client, user=user, objects=sorted({*asked, *([] if live is None else [live])} - refused)):
            return False
        # The trash is asked last: it is a read of every record.
        return await _reads_any(client, user=user, objects=await standing_ancestors(resolver, segments, user=user)) or await _reads_any(
            client, user=user, objects=await trashed_at_or_above(resolver, named.kind, segments)
        )
    except OSError, ValueError:
        log.warning("refused_read_trash_unreadable", extra={"object": fga_ids.canonical_object_id(segments)}, exc_info=True)
        return False


async def _reads_any(client: OpenFgaClient, *, user: Asker, objects: list[str]) -> bool:
    """Whether `user` holds `can_get_metadata` on any of `objects`."""
    if not objects:
        return False
    allowed = await fga_reads.batch_check(client, user=user, relation=_SIGHT, objects=objects)
    return any(allowed.get(obj, False) for obj in objects)

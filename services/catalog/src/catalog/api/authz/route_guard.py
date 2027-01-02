"""The router's guard: whether the caller may use the route, decided before its handler runs.

Each route asks the relation `rungs` declares for it. A route whose path `rungs.resource_for` does not know passes with
no question asked, and its handler must check the caller itself.
"""

import logging
from typing import cast

from fastapi import Request
from lance_namespace import InternalError, InvalidInputError, NamespaceNotFoundError, PermissionDeniedError, UnauthenticatedError
from openfga_sdk import OpenFgaClient
from pydantic import BaseModel, ConfigDict

from catalog.api.authz import permitted
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.authz.decisions import (
    Beside,
    audit_denied,
    record_undeclared,
    refusal_of_absent,
    require_audited,
    require_rung,
    require_trashed,
    require_wired,
    said_of_the_wait,
)
from catalog.api.authz.grant_authority import admit_the_declaring_identity, authorize_grant, authorize_revoke
from catalog.api.authz.objects import resolve_rung, rung_label, rung_on
from catalog.api.authz.request_reads import batch_ids, declines_credentials, json_body_or_400, skips_what_is_absent
from catalog.api.authz.rungs import (
    BATCH_OWNER_OPS,
    BATCH_PATHS,
    CREATE_ON_PARENT_SUFFIXES,
    DECLARED_GRANTS_SUFFIX,
    FGA_TYPE,
    GRANT_SUFFIXES,
    LISTING_SUFFIXES,
    REVOKE_SUFFIX,
    ROOT_READ_SUFFIXES,
    TRANSACTION_SUFFIXES,
    VEND_FILES_RELATIONS,
    VEND_UPKEEP_RELATION,
    action_relation,
    create_parent_rung,
    resource_for,
    route_suffix,
    undeclared_door,
)
from catalog.api.authz.write_doors import judge_write, write_door
from catalog.api.dependencies import Resolver, ResolverDep
from catalog.api.permit_gate import require_still_standing
from catalog.api.route_path import route_path
from catalog.api.security import Caller
from catalog.core import write_judge
from catalog.core.identifiers import parse_identifier, transaction_table
from catalog.services.project_gates import ProjectWaitsForLocksError
from lakehouse.governed import fga_ids, fga_reads
from lakehouse.governed.asker import Asker
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit


__all__ = [
    "authorize",
    "authorize_batch",
    "authorize_transaction",
]


log = logging.getLogger(__name__)


async def authorize_transaction(client: OpenFgaClient, resolver: Resolver, segments: list[str], *, suffix: str, token: Caller) -> None:
    """Authorize a transaction route on the table its id begins with (`<table id>$<transaction>`).

    `describe` asks `can_get_metadata` and `alter` `can_write_data`. A drop into the trash is described by the dropped
    table's uuid, and is asked on that table's grants, whatever table has the name now.

    Raises:
        InvalidInputError: The id names no table.
        PermissionDeniedError: The caller does not hold the relation on the table.
        TableNotFoundError: As in `refuse_as_absent`.
    """
    table = transaction_table(segments)
    relation = "can_get_metadata" if suffix == "describe" else "can_write_data"
    if suffix == "describe" and (dropped := await resolver.trashed_as_transaction(segments)):
        named = write_judge.Named(kind="table", segments=tuple(table), in_trash=True)
        await require_trashed(client, resolver, user=token.asker, relation=relation, named=named, label=fga_ids.canonical_object_id(segments), trashed=dropped)
        return
    await require_rung(client, resolver, user=token.asker, rung=write_judge.Rung(relation=relation, on=write_judge.Named(kind="table", segments=tuple(table))))


async def _batch_body(request: Request) -> dict[str, object]:
    """The body of a batch route.

    Raises:
        InvalidInputError: The body is not JSON, or not a batch.
    """
    body = await json_body_or_400(request)
    if not isinstance(body, dict):
        raise InvalidInputError("malformed batch request body")
    for named in ("entries", "operations"):
        if body.get(named) is not None and not isinstance(body[named], list):
            raise InvalidInputError(f"malformed batch request body: {named!r} must be a list")
    return cast("dict[str, object]", body)  # every name in a JSON object is text


def _batch_rungs(body: dict[str, object]) -> set[write_judge.Rung]:
    """The rungs a caller needs for everything a batch's body asks."""
    rungs: set[write_judge.Rung] = set()
    for kind, segments in batch_ids(body):
        if kind == "declare_table":
            if (parent := create_parent_rung("table", segments, suffix="declare")) is not None:
                rungs.add(parent)
        elif kind is not None and kind in BATCH_OWNER_OPS:
            rungs.add(rung_on(BATCH_OWNER_OPS[kind], "table", segments))
        else:
            rungs.add(rung_on("can_write_data", "table", segments))
    return rungs


async def authorize_batch(request: Request, client: OpenFgaClient, resolver: Resolver, *, user: Asker) -> None:
    """Authorize a batch route, whose body names the tables, on every table it names.

    A declare asks `can_create_table` on the table's namespace, a deregister `can_deregister`, and everything else
    `can_write_data` on the table.

    Raises:
        InvalidInputError: The body is not JSON, or not a batch. Refused before any permission is asked.
        PermissionDeniedError: The caller lacks a relation on one of the tables, or a name holds none.
        ProjectWaitsForLocksError: The same, and `said_of_the_wait` tells the caller of the wait of one of the projects.
    """
    rungs = _batch_rungs(await _batch_body(request))
    denied: list[str] = []
    # One round trip per relation: the caller chooses how many tables it names, up to `MOST_TABLES_IN_A_BATCH`.
    for relation in sorted({rung.relation for rung in rungs}):
        asked = sorted((rung for rung in rungs if rung.relation == relation), key=rung_label)
        objects = {rung_label(rung): await resolve_rung(resolver, rung, user=user) for rung in asked}
        present = sorted({obj for obj in objects.values() if obj is not None})
        allowed = await fga_reads.batch_check(client, user=user, relation=relation, objects=present) if present else {}
        refused = {obj: {} for obj in present if not allowed.get(obj, False)}
        denied += [label for label, obj in objects.items() if obj is None or obj in refused]
        for label, obj in objects.items():
            if obj not in refused:
                audit(
                    AuditAction.AUTHZ, AuditOutcome.DENY if obj is None else AuditOutcome.ALLOW, relation=relation, subject=user.subject, resource=obj or label
                )
        if refused:
            await audit_denied(client, user=user, relation=relation, refused=refused)
    if denied:
        log.info("access_denied", extra={"objects": sorted(denied)})
        by_warehouse = {
            rung.on.segments[0]: (rung.on, rung.relation) for rung in rungs if rung_label(rung) in denied and isinstance(rung.on, write_judge.Named)
        }
        reasons = [await said_of_the_wait(client, resolver, user=user, named=named, relation=relation) for named, relation in by_warehouse.values()]
        waits = "; ".join(sorted({reason for reason in reasons if reason is not None}))
        refusal = f"permission denied on {', '.join(sorted(denied))}"
        raise ProjectWaitsForLocksError(f"{refusal}: {waits}") if waits else PermissionDeniedError(refusal)


async def authorize(request: Request, context: AuthzContextDep, *, resolver: ResolverDep) -> None:
    """Refuse a caller who may not use this route, then every operation but a revoke in a deactivated warehouse.

    The order matters: only a caller the route would otherwise admit is told that the warehouse is deactivated. Access may
    still be taken away in one.

    Raises:
        PermissionDeniedError: The caller may not act here, or the warehouse is deactivated.
        TableNotFoundError: As in `refuse_as_absent`.
        NamespaceNotFoundError: As in `refuse_as_absent`.
    """
    await _decide(request, context, resolver=resolver)
    object_id, path = request.path_params.get("id"), route_path(request.scope)
    # A classification's id is a label, in no warehouse.
    if object_id is None or (resource := resource_for(path)) in (None, "classification"):
        return
    if route_suffix(path, resource, object_id) == REVOKE_SUFFIX:
        return
    if segments := parse_identifier(object_id):
        await resolver.require_active_warehouse(segments[0])


async def _decide(request: Request, context: AuthzContext, *, resolver: Resolver) -> None:
    """Refuse a caller who may not use this route.

    The write judge decides every write of a table or a view, where authorization is off too. OpenFGA decides the rest,
    and allows where authorization is off. The handler reads names through the same `resolver`, so it acts on the object
    that was authorized. The body has arrived by now, so a permit the caller acts under is read again, as the grants are read
    first here.
    """
    await require_still_standing(request, context.token)
    if (write := await write_door(request)) is not None:
        await judge_write(context, resolver=resolver, write=write)
        return
    if not context.settings.fga_enabled:
        return
    client = require_wired(context.client)
    if context.token is None:
        raise UnauthenticatedError("authentication required")

    # `request.url.path` would cut the path at a decoded '#' or '?' in an id, and so name another route.
    path = route_path(request.scope)
    object_id = request.path_params.get("id")

    if object_id is None:
        if path.rstrip("/") in BATCH_PATHS:
            await authorize_batch(request, client, resolver, user=context.token.asker)
        return

    resource = resource_for(path)
    if resource is None:
        return
    suffix = route_suffix(path, resource, object_id)
    # Parsed as the handlers parse it, so that the object asked about is the one they act on.
    segments = parse_identifier(object_id)
    door = _Addressed(path=path, resource=resource, suffix=suffix, object_id=object_id, segments=segments)
    await _decide_on_id(request, context, resolver, client=client, token=context.token, door=door)


class _Addressed(BaseModel):
    """What a request with an `{id}` addresses: `object_id` is the id as sent, `segments` its parsed parts."""

    model_config = ConfigDict(frozen=True)

    path: str
    resource: str
    suffix: str
    object_id: str
    segments: list[str]


async def _decide_on_id(request: Request, context: AuthzContext, resolver: Resolver, *, client: OpenFgaClient, token: Caller, door: _Addressed) -> None:
    """Refuse a caller who may not use a route with an `{id}`: a create asks the parent, any other route the object."""
    path, resource, suffix, object_id, segments = door.path, door.resource, door.suffix, door.object_id, door.segments
    if suffix in CREATE_ON_PARENT_SUFFIXES.get(resource, frozenset()):
        if (parent := create_parent_rung(resource, segments, suffix=suffix)) is not None:
            await require_rung(client, resolver, user=token.asker, rung=parent)
        return

    if resource == "transaction":
        if suffix not in TRANSACTION_SUFFIXES:
            record_undeclared(path, "transaction", suffix, user=token.asker, obj=fga_ids.addressed_object("transaction", segments))
            raise undeclared_door("transaction", suffix)
        await authorize_transaction(client, resolver, segments, suffix=suffix, token=token)
        return

    lists = resource == "namespace" and suffix in LISTING_SUFFIXES
    if lists and (permit := token.asker.permit) is not None and await permitted.admits(client, resolver, user=token.asker, permit=permit, segments=segments):
        return

    # The Lance Namespace spec writes the root namespace as the delimiter alone, which parses to no segments. No OpenFGA
    # object can name it, so its listings open and check each item they return, and every other action is refused: a drop
    # let through here would remove every table.
    if not segments:
        if resource != "namespace":
            raise InvalidInputError(f"{resource} id is empty: {object_id!r} names no {resource}")
        if suffix in ROOT_READ_SUFFIXES:
            # The root has no uuid, so no permit covers it, and it would pass with no question asked.
            if token.asker.permit is not None:
                raise refusal_of_absent(user=token.asker, relation=action_relation("namespace", suffix, method=request.method), label="namespace:$")
            return
        raise PermissionDeniedError(f"the root namespace names no object, so {suffix!r} cannot be authorized on it")
    await _decide_on_object(request, context, resolver, client=client, token=token, door=door)


async def _asked_for_files(request: Request, context: AuthzContext, *, suffix: str) -> tuple[Beside, ...]:
    """What a table's door that gives a credential asks next, so that all of it goes in one call. Nothing at any other door."""
    if suffix == "credentials":
        # A lock refuses the rows to an account that it names for upkeep, which is still given a credential that reads the files.
        return Beside(relation=VEND_FILES_RELATIONS["read"]), Beside(relation=VEND_UPKEEP_RELATION, admits=True)
    if suffix == "describe" and context.settings.vending_mode != "mode_b" and not await declines_credentials(request):
        return (Beside(relation=VEND_FILES_RELATIONS["write"]),)
    return ()


async def _decide_on_object(request: Request, context: AuthzContext, resolver: Resolver, *, client: OpenFgaClient, token: Caller, door: _Addressed) -> None:
    """Refuse a caller who does not hold what the route asks on the object it names."""
    path, fga_type, suffix, segments = door.path, FGA_TYPE[door.resource], door.suffix, door.segments
    if suffix in GRANT_SUFFIXES:
        gate = authorize_revoke if suffix == REVOKE_SUFFIX else authorize_grant
        await gate(request, client, resolver, context=context, user=token.asker, fga_type=fga_type, segments=segments)
        return
    # `action_relation` names relations the classification type does not define, which OpenFGA refuses and a gate answers as
    # a 503.
    if fga_type == "classification":
        obj = fga_ids.addressed_object(fga_type, segments)
        if suffix != "access/my-permissions":
            record_undeclared(path, fga_type, suffix, user=token.asker, obj=obj)
            raise undeclared_door(fga_type, suffix)
        await require_audited(client, user=token.asker, relation="can_get_metadata", obj=obj)
        return
    # The declaring identity holds no rung on a tenant's object; it may read the grants it made there.
    if suffix == DECLARED_GRANTS_SUFFIX and await admit_the_declaring_identity(request, context, fga_type=fga_type, segments=segments):
        return
    try:
        relation = action_relation(fga_type, suffix, method=request.method)
    except InternalError:
        record_undeclared(path, fga_type, suffix, user=token.asker, obj=fga_ids.addressed_object(fga_type, segments))
        raise
    rung = rung_on(relation, fga_type, segments, suffix=suffix)
    skips = fga_type == "namespace" and suffix == "drop" and await skips_what_is_absent(request)
    beside = await _asked_for_files(request, context, suffix=suffix) if fga_type == "table" else ()
    try:
        await require_rung(client, resolver, user=token.asker, rung=rung, absent_succeeds=skips, beside=beside)
    except NamespaceNotFoundError:
        if not skips:
            raise
        # The endpoint answers its `Skip` success, under the caller's key, and finds no namespace to drop.
        resolver.hide_namespace(segments)

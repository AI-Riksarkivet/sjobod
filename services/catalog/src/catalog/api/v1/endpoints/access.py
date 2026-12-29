"""The endpoints that review and simulate access.

An OpenFGA outage is a 503 on every one of them: an empty or partial answer would read as "nobody has access". The
router's guard covers the table, namespace and classification paths alone, so a route on any other router here must check
its own caller, or it is open to everybody signed in.
"""

import asyncio
import logging
from functools import partial

from fastapi import APIRouter, Depends
from lance_namespace import (
    InvalidInputError,
    ServiceUnavailableError,
)
from openfga_sdk import OpenFgaClient

from catalog.api import announcing
from catalog.api.announcing import Announcer, AnnouncerDep
from catalog.api.authz import decisions, door_gates, hierarchy, userset_members
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.authz.objects import named_object
from catalog.api.declared import DECLARES_WAREHOUSES, admit_change, admit_read
from catalog.api.dependencies import DatabaseDep, FgaClientDep, Resolver, ResolverDep, SettingsDep
from catalog.api.security import actor_of
from catalog.core.identifiers import parse_identifier
from catalog.schemas import (
    AccessCheckRequest,
    AccessCheckResponse,
    AccessGraphResponse,
    AccessListResponse,
    GraphEdge,
    GraphNode,
    ManagedAccessRequest,
    ManagedAccessResponse,
    RelationGrants,
)
from catalog.services import scoped_grants
from lakehouse.governed import fga_ids, fga_model, fga_reads, fga_writes
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.door_caller import caller_subject
from lakehouse.governed.settings import FgaSettings


log = logging.getLogger(__name__)

table_router = APIRouter(prefix="/management/v1/table", tags=["access"])
namespace_router = APIRouter(prefix="/management/v1/namespace", tags=["access"])
# The router's guard passes the warehouse and project paths unchecked, so every route on them checks its own caller.
warehouse_router = APIRouter(prefix="/management/v1/warehouse", tags=["access"])
project_router = APIRouter(prefix="/management/v1/projects", tags=["access"])


def can_relations(fga_type: str) -> tuple[str, ...]:
    """Every `can_*` action the loaded model defines on `fga_type`, sorted.

    OpenFGA refuses a relation its model lacks, and callers read that refusal as an outage (503).
    """
    return tuple(sorted(r for r in fga_model.relations_of(fga_type) if r.startswith("can_")))


async def _access_list(context: AuthzContext, *, resolver: Resolver, fga_type: str, id: str) -> AccessListResponse:
    client = decisions.require_fga(context.settings, context.client, feature="access review")
    segments = parse_identifier(id)
    obj, name = await named_object(resolver, fga_type, segments)
    relations = can_relations(fga_type)
    subject = caller_subject(context.token)
    try:
        # A TaskGroup cancels the siblings of a failed question, so no retry loop outlives the refused request.
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(fga_reads.list_users(client, relation=r, obj=obj)) for r in relations]
    except* ServiceUnavailableError as outage:
        # The gate has audited an allow already, which alone would read as a completed disclosure.
        audit(AuditAction.ACCESS_REVIEW, AuditOutcome.FAILURE, subject=subject, resource=obj, reason="authz_unavailable")
        raise outage.exceptions[0] from None
    audit(AuditAction.ACCESS_REVIEW, AuditOutcome.SUCCESS, subject=subject, resource=obj)
    grants = [
        RelationGrants(relation=relation, users=(listing := task.result()).users, truncated=listing.truncated, also_held_beneath=listing.also_held_beneath)
        for relation, task in zip(relations, tasks, strict=True)
    ]
    if any(g.truncated for g in grants):
        log.warning("access_review_truncated", extra={"object": obj, "relations": [g.relation for g in grants if g.truncated]})
    return AccessListResponse(object=obj, name=name, grants=grants, truncated=any(g.truncated for g in grants))


@table_router.post("/{id}/access/list")
async def list_table_access(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> AccessListResponse:
    """List who may do what on the table: the subjects holding each `can_*` action.

    Requires `can_review_access`. Counts what is held through a role or through the namespace, warehouse or project above.
    `truncated` is true where an action's list may be missing holders. Refused with 404 (code 4) for no such table or one
    the caller cannot see, or with 403 (code 15) where the caller sees nothing above it, 406 where authorization is off,
    and 503 when the authorization service does not answer.
    """
    return await _access_list(context, resolver=resolver, fga_type="table", id=id)


@namespace_router.post("/{id}/access/list")
async def list_namespace_access(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> AccessListResponse:
    """List who may do what on the namespace: the subjects holding each `can_*` action.

    Requires `can_review_access`. Counts what is held through a role or through the namespace, warehouse or project above.
    `truncated` is true where an action's list may be missing holders. Whoever holds a grant on something inside the
    namespace sees it too and is not listed, which `also_held_beneath` says on `can_get_metadata`. Refused with 404
    (code 1) for no such namespace or one the caller cannot see, or with 403 (code 15) where the caller sees nothing above
    it, 406 where authorization is off, and 503 when the authorization service does not answer.
    """
    return await _access_list(context, resolver=resolver, fga_type="namespace", id=id)


async def require_warehouse_review(id: str, context: AuthzContextDep) -> None:
    """Require `can_read_assignments` on the warehouse."""
    await door_gates.require_relation(context, relation="can_read_assignments", obj=fga_ids.warehouse_object(id))


async def require_project_review(id: str, context: AuthzContextDep) -> None:
    """Require `can_read_assignments` on the project."""
    await door_gates.require_relation(context, relation="can_read_assignments", obj=fga_ids.project_object(id))


@warehouse_router.post("/{id}/access/list", dependencies=[Depends(require_warehouse_review)])
async def list_warehouse_access(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> AccessListResponse:
    """List who may do what on the warehouse: the subjects holding each `can_*` action.

    Requires `can_read_assignments`. Counts what is held through a role or through the project. `truncated` is true where
    an action's list may be missing holders. Whoever holds a grant on something inside the warehouse sees it too and is
    not listed, which `also_held_beneath` says on `can_get_metadata`. Refused with 406 where authorization is off, and
    503 when the authorization service does not answer.
    """
    return await _access_list(context, resolver=resolver, fga_type="warehouse", id=id)


@project_router.post("/{id}/access/list", dependencies=[Depends(require_project_review)])
async def list_project_access(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> AccessListResponse:
    """List who may do what on the project: the subjects holding each `can_*` action.

    Requires `can_read_assignments`, which the project's security admins hold. Counts what is held through a role.
    `truncated` is true where an action's list may be missing holders. Whoever holds a grant on something inside the
    project sees it too and is not listed, which `also_held_beneath` says on `can_get_metadata`. Refused with 406 where
    authorization is off, and 503 when the authorization service does not answer.
    """
    return await _access_list(context, resolver=resolver, fga_type="project", id=id)


async def _access_check(
    context: AuthzContext,
    *,
    resolver: Resolver,
    fga_type: str,
    id: str,
    body: AccessCheckRequest,
) -> AccessCheckResponse:
    """Whether the body's user holds its relation on the object, audited.

    A relation the model lacks is refused here (400), since OpenFGA's own refusal of it would read as an outage.
    """
    client = decisions.require_fga(context.settings, context.client, feature="access simulation")
    if body.relation not in can_relations(fga_type):
        raise InvalidInputError(f"{body.relation!r} is not a can_* relation on {fga_type}")
    segments = parse_identifier(id)
    obj, name = await named_object(resolver, fga_type, segments)
    subject = caller_subject(context.token)
    # `grantee_object` qualifies the user, so ask with `check_fga_user`: `fga_reads.check` would qualify it a second time,
    # to `user:user:…`, and deny everybody.
    user = fga_ids.grantee_object(body.user)
    asked, membership = userset_members.as_a_member(user)
    try:
        allowed = await fga_reads.check_fga_user(client, fga_user=asked, relation=body.relation, obj=obj, contextual_tuples=membership)
    except ServiceUnavailableError:
        audit(
            AuditAction.ACCESS_SIMULATE, AuditOutcome.FAILURE, subject=subject, resource=obj, grantee=user, relation=body.relation, reason="authz_unavailable"
        )
        raise
    audit(AuditAction.ACCESS_SIMULATE, AuditOutcome.SUCCESS, subject=subject, resource=obj, grantee=user, relation=body.relation, allowed=allowed)
    return AccessCheckResponse(object=obj, name=name, user=user, relation=body.relation, allowed=allowed)


@table_router.post("/{id}/access/check")
async def check_table_access(*, id: str, context: AuthzContextDep, resolver: ResolverDep, body: AccessCheckRequest) -> AccessCheckResponse:
    """Tell whether `user` holds `relation` on the table.

    Requires `can_review_access`. `relation` is a `can_*` action of a table, and any other is refused with 400 (code 13).
    A role's assignees (`role:<id>#assignee`) are answered for one assignee who holds nothing else. Refused with 404
    (code 4) for no such table or one the caller cannot see, or with 403 (code 15) where the caller sees nothing above
    it, 406 where authorization is off, and 503 when the authorization service does not answer.
    """
    return await _access_check(context, resolver=resolver, fga_type="table", id=id, body=body)


@namespace_router.post("/{id}/access/check")
async def check_namespace_access(*, id: str, context: AuthzContextDep, resolver: ResolverDep, body: AccessCheckRequest) -> AccessCheckResponse:
    """Tell whether `user` holds `relation` on the namespace.

    Requires `can_review_access`. `relation` is a `can_*` action of a namespace, and any other is refused with 400
    (code 13). A role's assignees (`role:<id>#assignee`) are answered for one assignee who holds nothing else. Refused
    with 404 (code 1) for no such namespace or one the caller cannot see, or with 403 (code 15) where the caller sees
    nothing above it, 406 where authorization is off, and 503 when the authorization service does not answer.
    """
    return await _access_check(context, resolver=resolver, fga_type="namespace", id=id, body=body)


def _graph_node(node_id: str) -> GraphNode:
    """The node of `<type>:<rest>`, labelled `<rest>`."""
    fga_type, _, rest = node_id.partition(":")
    return GraphNode(id=node_id, type=fga_type or "unknown", label=rest or node_id)


async def _access_graph(context: AuthzContext, *, resolver: Resolver, fga_type: str, id: str) -> AccessGraphResponse:
    """The object, every subject granted a relation on it directly, and what contains it, audited."""
    client = decisions.require_fga(context.settings, context.client, feature="access graph")
    segments = parse_identifier(id)
    obj, name = await named_object(resolver, fga_type, segments)
    subject = caller_subject(context.token)
    try:
        tuples = await fga_reads.read_object_tuples(client, obj)
    except ServiceUnavailableError:
        audit(AuditAction.ACCESS_GRAPH, AuditOutcome.FAILURE, subject=subject, resource=obj, reason="authz_unavailable")
        raise
    nodes: dict[str, GraphNode] = {obj: _graph_node(obj)}
    edges: list[GraphEdge] = []
    for t in tuples:
        # A `child` tuple names something inside the object, which neither holds a grant on it nor contains it.
        if t.relation in scoped_grants.HELD_BY_NOBODY or t.relation == "child":
            continue
        nodes.setdefault(t.user, _graph_node(t.user))
        # A container's tuple names the container as its user, so that edge is drawn from the object to it.
        if t.relation in ("parent", "project"):
            edges.append(GraphEdge(source=obj, target=t.user, relation=t.relation, since=t.since))
        else:
            edges.append(GraphEdge(source=t.user, target=obj, relation=t.relation, since=t.since, expires_at=scoped_grants.end_of(t)))
    audit(AuditAction.ACCESS_GRAPH, AuditOutcome.SUCCESS, subject=subject, resource=obj)
    return AccessGraphResponse(object=obj, name=name, nodes=list(nodes.values()), edges=edges)


@table_router.post("/{id}/access/graph")
async def graph_table_access(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> AccessGraphResponse:
    """Return the table's direct grants and the namespace that contains it, as a graph.

    An edge runs from a subject to the table for a grant, and from the table to its container. Ask again on the container
    for what is inherited. Requires `can_review_access`. Refused with 404 (code 4) for no such table or one the caller
    cannot see, or with 403 (code 15) where the caller sees nothing above it, 406 where authorization is off, and 503
    when the authorization service does not answer.
    """
    return await _access_graph(context, resolver=resolver, fga_type="table", id=id)


@namespace_router.post("/{id}/access/graph")
async def graph_namespace_access(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> AccessGraphResponse:
    """Return the namespace's direct grants and the namespace or warehouse that contains it, as a graph.

    An edge runs from a subject to the namespace for a grant, and from the namespace to its container. Ask again on the
    container for what is inherited. Requires `can_review_access`. Refused with 404 (code 1) for no such namespace or one
    the caller cannot see, or with 403 (code 15) where the caller sees nothing above it, 406 where authorization is off,
    and 503 when the authorization service does not answer.
    """
    return await _access_graph(context, resolver=resolver, fga_type="namespace", id=id)


@warehouse_router.post("/{id}/access/check", dependencies=[Depends(require_warehouse_review)])
async def check_warehouse_access(*, id: str, context: AuthzContextDep, resolver: ResolverDep, body: AccessCheckRequest) -> AccessCheckResponse:
    """Tell whether `user` holds `relation` on the warehouse.

    Requires `can_read_assignments`. `relation` is a `can_*` action of a warehouse, and any other is refused with 400
    (code 13). A role's assignees (`role:<id>#assignee`) are answered for one assignee who holds nothing else. Refused
    with 406 where authorization is off, and 503 when the authorization service does not answer.
    """
    return await _access_check(context, resolver=resolver, fga_type="warehouse", id=id, body=body)


@warehouse_router.post("/{id}/access/graph", dependencies=[Depends(require_warehouse_review)])
async def graph_warehouse_access(*, id: str, context: AuthzContextDep, resolver: ResolverDep) -> AccessGraphResponse:
    """Return the warehouse's direct grants and its project, as a graph.

    An edge runs from a subject to the warehouse for a grant, and from the warehouse to its project. Requires
    `can_read_assignments`. Refused with 406 where authorization is off, and 503 when the authorization service does not
    answer.
    """
    return await _access_graph(context, resolver=resolver, fga_type="warehouse", id=id)


@project_router.post("/{id}/access/check", dependencies=[Depends(require_project_review)])
async def check_project_access(*, id: str, context: AuthzContextDep, resolver: ResolverDep, body: AccessCheckRequest) -> AccessCheckResponse:
    """Tell whether `user` holds `relation` on the project.

    Requires `can_read_assignments`, which the project's security admins hold. `relation` is a `can_*` action of a
    project, and any other is refused with 400 (code 13). A role's assignees (`role:<id>#assignee`) are answered for one
    assignee who holds nothing else. Refused with 406 where authorization is off, and 503 when the authorization service
    does not answer.
    """
    return await _access_check(context, resolver=resolver, fga_type="project", id=id, body=body)


@project_router.post("/{id}/access/graph", dependencies=[Depends(require_project_review)])
async def graph_project_access(*, id: str, context: AuthzContextDep, resolver: ResolverDep) -> AccessGraphResponse:
    """Return the project's direct grants, its admins and members included, as a graph.

    An edge runs from a subject to the project. Requires `can_read_assignments`, which the project's security admins hold.
    Refused with 406 where authorization is off, and 503 when the authorization service does not answer.
    """
    return await _access_graph(context, resolver=resolver, fga_type="project", id=id)


#: The subject of the tuple that stores managed access as switched on. It grants nobody anything: only the model's
#: `managed_access_inheritance` reads it.
_MANAGED_ACCESS_SUBJECT = "user:*"


async def _read_managed_access(client: OpenFgaClient | None, settings: FgaSettings, resolver: Resolver, *, fga_type: str, id: str) -> ManagedAccessResponse:
    """Whether managed access is on; false where authorization is off."""
    segments = parse_identifier(id)
    if (client := decisions.wired(settings, client)) is None:
        return ManagedAccessResponse(object=f"{fga_type}:{fga_ids.canonical_object_id(segments)}", managed_access=False)
    obj, name = await named_object(resolver, fga_type, segments)
    tuples = await fga_reads.read_object_tuples(client, obj)
    return ManagedAccessResponse(object=obj, name=name, managed_access=any(t.object == obj and t.relation == "managed_access" for t in tuples))


@namespace_router.post("/{id}/managed-access/describe")
async def get_namespace_managed_access(*, id: str, client: FgaClientDep, settings: SettingsDep, resolver: ResolverDep) -> ManagedAccessResponse:
    """Tell whether managed access is on for the namespace: whether owners beneath it have lost the right to grant.

    Requires `can_get_metadata`. Answers for this namespace's own setting, and not for one inherited from above. False
    where authorization is off. Refused with 404 (code 1) for no such namespace, and 503 when the authorization service
    does not answer.
    """
    return await _read_managed_access(client, settings, resolver, fga_type="namespace", id=id)


@warehouse_router.post("/{id}/managed-access/describe")
async def get_warehouse_managed_access(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
    database: DatabaseDep,
) -> ManagedAccessResponse:
    """Tell whether managed access is on for the warehouse: whether owners in it have lost the right to grant.

    Requires `can_get_metadata`. The identity that applies git's declaration reads it too, on a warehouse git declares.
    False where authorization is off. Refused with 503 when the authorization service does not answer.
    """
    warehouse_id = fga_ids.canonical_object_id(parse_identifier(id))
    obj, standing = fga_ids.warehouse_object(warehouse_id), partial(hierarchy.standing_warehouse, database, warehouse_id)
    doors = [decisions.Right(relation="can_get_metadata", obj=obj)]
    await admit_read(context, obj=obj, doors=doors, verb=DECLARES_WAREHOUSES, standing=standing)
    return await _read_managed_access(context.client, context.settings, resolver, fga_type="warehouse", id=id)


async def _set_managed_access(
    context: AuthzContext,
    *,
    announcer: Announcer,
    resolver: Resolver,
    fga_type: str,
    id: str,
    enabled: bool,
) -> ManagedAccessResponse:
    """Switch managed access on or off; a repeat changes nothing."""
    client = decisions.require_fga(context.settings, context.client, feature="managed access")
    segments = parse_identifier(id)
    obj, name = await named_object(resolver, fga_type, segments)
    actor = caller_subject(context.token)
    tup = fga_writes.ClientTuple(user=_MANAGED_ACCESS_SUBJECT, relation="managed_access", object=obj)

    told = announcing.grant_announcement(tup, action="grant_added" if enabled else "grant_revoked", actor=actor_of(context.token), object_name=name)
    async with announcer.announcing(door="managed_access_set", target=obj, announcements=[told]) as filing:
        already = any(t.object == obj and t.relation == "managed_access" for t in await fga_reads.read_object_tuples(client, obj))
        if enabled and not already:
            await fga_writes.write_tuples(client, [tup], actor=actor, origin="grant_api")  # noqa: TID251
        elif not enabled and already:
            await fga_writes.delete_tuples(client, [tup], actor=actor, origin="grant_api")  # noqa: TID251
        audit(AuditAction.MANAGED_ACCESS_SET, AuditOutcome.SUCCESS, subject=actor, resource=obj, enabled=enabled)
        if enabled != already:
            await filing.send(told)
    return ManagedAccessResponse(object=obj, name=name, managed_access=enabled)


@namespace_router.post("/{id}/managed-access/set")
async def set_namespace_managed_access(
    *, id: str, context: AuthzContextDep, announcer: AnnouncerDep, resolver: ResolverDep, body: ManagedAccessRequest
) -> ManagedAccessResponse:
    """Switch managed access on or off for everything beneath the namespace.

    While it is on, owners of what lies beneath keep their data and may no longer grant access to it, nor may a holder of
    `pass_grants` there. A holder of `manage_grants` on this namespace or above still may. Requires
    `can_set_managed_access`, which an owner of this namespace lacks while managed access is on above it. Refused with
    404 (code 1) for no such namespace or one the caller cannot see, or with 403 (code 15) where the caller sees nothing
    above it, 406 where authorization is off, and 503 when the authorization service does not answer. A repeat changes
    nothing.
    """
    return await _set_managed_access(context, announcer=announcer, resolver=resolver, fga_type="namespace", id=id, enabled=body.enabled)


@warehouse_router.post("/{id}/managed-access/set")
async def set_warehouse_managed_access(
    *, id: str, context: AuthzContextDep, announcer: AnnouncerDep, resolver: ResolverDep, database: DatabaseDep, body: ManagedAccessRequest
) -> ManagedAccessResponse:
    """Switch managed access on or off for the warehouse and everything in it.

    While it is on, the warehouse's owners and the owners of what is in it keep their data and may no longer grant access,
    nor may a holder of `pass_grants`. A holder of `manage_grants` and the project's admins still may, and only they can
    switch it off.

    Requires `can_set_managed_access`. While git declares the warehouse, only a caller with `can_declare_warehouses` on the
    estate may switch it, and everybody else is refused with 403. Refused with 406 where authorization is off, and 503 when
    the authorization service does not answer. A repeat changes nothing.
    """
    warehouse_id = fga_ids.canonical_object_id(parse_identifier(id))
    obj = fga_ids.warehouse_object(warehouse_id)

    async def may_set() -> None:
        await door_gates.require_relation(context, relation="can_set_managed_access", obj=obj)

    record = await hierarchy.standing_warehouse(database, warehouse_id)
    await admit_change(context, manager=None if record is None else record.managed_by, obj=obj, verb=DECLARES_WAREHOUSES, at_its_door=may_set)
    return await _set_managed_access(context, announcer=announcer, resolver=resolver, fga_type="warehouse", id=id, enabled=body.enabled)

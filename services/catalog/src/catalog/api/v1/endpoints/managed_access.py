"""The endpoints that read and set managed access on a namespace or a warehouse.

The router's guard covers the namespace paths alone, so a route on the warehouse router must check its own caller, or it
is open to everybody signed in.
"""

from functools import partial

from fastapi import APIRouter
from openfga_sdk import OpenFgaClient

from catalog.api import announcing
from catalog.api.announcing import Announcer, AnnouncerDep
from catalog.api.authz import decisions, door_gates, hierarchy
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.authz.objects import named_object
from catalog.api.declared import DECLARES_WAREHOUSES, admit_change, admit_read
from catalog.api.dependencies import DatabaseDep, FgaClientDep, Resolver, ResolverDep, SettingsDep
from catalog.api.security import actor_of
from catalog.core.identifiers import parse_identifier
from catalog.schemas import ManagedAccessRequest, ManagedAccessResponse
from lakehouse.governed import fga_ids, fga_reads, fga_writes
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.door_caller import caller_subject
from lakehouse.governed.settings import FgaSettings


namespace_router = APIRouter(prefix="/management/v1/namespace", tags=["access"])
warehouse_router = APIRouter(prefix="/management/v1/warehouse", tags=["access"])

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

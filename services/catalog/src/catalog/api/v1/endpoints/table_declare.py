"""The endpoint that reserves a name and a storage location for a table, and what undoes a declaration that fails."""

from collections.abc import Awaitable, Callable
from functools import partial
from uuid import uuid4

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from lance_namespace import DeclareTableRequest, DeclareTableResponse, InvalidInputError, LanceNamespace

from catalog.api import idempotency as idem
from catalog.api.announcing import AnnouncerDep
from catalog.api.authz import hierarchy, object_grants
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.dependencies import (
    DatabaseDep,
    NamespaceDep,
    NamespaceRootDep,
    ObjectUuidsDep,
    Resolver,
    ResolverDep,
    StorageOptionsDep,
    VendorDep,
    declared_base_judge,
)
from catalog.api.table_announcements import filed_or_undone, table_event, table_marker
from catalog.api.table_credentials import store_address, vend_on_spec_door
from catalog.core import provenance_guard
from catalog.core.base_judge import BaseJudge
from catalog.core.formats import refuse_properties_kept_nowhere, reject_unsupported_properties
from catalog.core.identifiers import parse_identifier, reconcile_body_id
from catalog.core.lineage_emit import DECLARE_TABLE
from catalog.core.vending import CredentialVendor
from catalog.services import table_claims
from catalog.services.announcement_intents import NameResolves
from catalog.services.tables import creation
from lakehouse.governed import fga_ids
from lakehouse.storage.options import StorageOptions


spec_router = APIRouter(prefix="/v1/table", tags=["table"])


@spec_router.post("/{id}/declare", response_model_exclude_none=True)
async def declare_table(
    *,
    id: str,
    keyed: idem.KeyedDoorDep,
    ns: NamespaceDep,
    root: NamespaceRootDep,
    context: AuthzContextDep,
    so: StorageOptionsDep,
    vendor: VendorDep,
    uuids: ObjectUuidsDep,
    announcer: AnnouncerDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    body: DeclareTableRequest | None = None,
) -> DeclareTableResponse:
    """Reserve a name and a storage location for a table that has no data yet.

    Requires `can_create_table` on the namespace. A person who holds that without a time limit becomes the table's owner;
    otherwise the namespace's owners own it. The catalog chooses the location and answers it, with storage credentials to
    write the table there unless `vend_credentials` is false. Where the catalog gives out credentials, `storage_options`
    name the store in every answer and hold a key only when one is vended. The table exists once its first version is
    committed.

    Send an `Idempotency-Key` header holding a UUID to retry safely: the same request sent again under it is answered with
    the first response, without its `storage_options`. The key is refused with 400 for any other request.

    Refused with 400 when the request names a `location` or asks for a format other than Lance, 404 when the namespace
    does not exist or the caller cannot see it (403 where the caller sees nothing above it), 406 when it sends other
    `properties`, which a declaration cannot keep, and 409 when the name is taken. When credentials were asked for and
    cannot be issued, the declaration is undone.
    """
    _refuse_an_unservable_declaration(body)
    segments = parse_identifier(id)
    converge = await keyed.begin(target=fga_ids.canonical_object_id(segments), takeover=announcer.landed)
    if converge.replay is not None:
        return DeclareTableResponse.model_validate(converge.replay.body)
    await hierarchy.require_parent_exists(resolver, segments, ns=ns)
    req = body or DeclareTableRequest()
    req.id = reconcile_body_id(segments, req.id)
    canonical = fga_ids.canonical_object_id(segments)
    # The database row comes first, then the grants, then the table itself, so no table stands without its grants. The row
    # owes the create until this request is done, and the catalog settles one that stopped.
    table_uuid = str(uuid4())
    named = NameResolves(segments=segments, uuid=table_uuid)
    await converge.intend([named], DeclareTableResponse(location=f"{root.rstrip('/')}/{table_uuid}", managed_versioning=True))
    grants = object_grants.GrantsBeforeWrite(context, resolver=resolver, segments=segments)
    declare = partial(
        creation.declare_table,
        ns,
        so,
        segments,
        root=root,
        database=database,
        holder=canonical,
        table_uuid=table_uuid,
        before_register=grants,
        after_register=partial(grants.parent_as_authorized, ns),
    )
    declaration = await _declare_or_take_back_the_grants(ns, declare=declare, grants=grants)

    async def _undo_declare() -> None:
        await run_in_threadpool(partial(creation.take_back_the_declaration, ns, so, segments, database=database, declared=declaration))

    async def _take_back_declare() -> None:
        await object_grants.undo_then_take_back(context, database, segments=segments, uuid=table_uuid, undo=_undo_declare, reason="not_announced")

    declared = table_marker(
        announcer,
        context.token,
        named,
        segments=segments,
        operation=DECLARE_TABLE,
        uuids=await uuids.table(segments, location=declaration.location, uuid=table_uuid),
        source_uri=declaration.location,
    )
    declared_event = table_event(context.token, named, action="table_declared", table_uuid=table_uuid, name=canonical, extra={"location": declaration.location})
    async with filed_or_undone(
        announcer, door="declare_table", target=fga_ids.table_object(table_uuid), announcements=[declared, declared_event], undo=_take_back_declare
    ) as filing:
        response = await _vended_declaration(
            ns,
            so,
            segments,
            context=context,
            resolver=resolver,
            req=req,
            location=declaration.location,
            table_uuid=table_uuid,
            undo=_undo_declare,
            vendor=vendor,
            judge=declared_base_judge(context.settings, database),
        )
        await filing.send(declared)
        await filing.send(declared_event)
    # The answer kept for a retry holds no credential, since that would store a secret.
    await run_in_threadpool(table_claims.settle_the_create, database, declaration.owed)
    await converge.remember(200, response.model_copy(update={"storage_options": None}))
    return response


def _refuse_an_unservable_declaration(body: DeclareTableRequest | None) -> None:
    """Refuse a declaration that names a location or any property, from the request alone."""
    reject_unsupported_properties(body.properties if body else None)
    provenance_guard.refuse_reserved_keys((body.properties if body else None) or {}, door="declare properties")
    refuse_properties_kept_nowhere(body.properties if body else None, door="declare")
    if body is not None and body.location:
        raise InvalidInputError(
            f"a declaration names no location: the catalog places a table it declares under the uuid it mints for it, got {body.location!r}"
        )


async def _declare_or_take_back_the_grants(
    ns: LanceNamespace, *, declare: Callable[[], creation.Declared], grants: object_grants.GrantsBeforeWrite
) -> creation.Declared:
    """Declare the table, taking its grants back when that fails."""
    try:
        return await run_in_threadpool(declare)
    except Exception:
        await grants.take_back_unless_standing(ns)
        raise


async def _vended_declaration(
    ns: LanceNamespace,
    so: StorageOptions,
    segments: list[str],
    *,
    req: DeclareTableRequest,
    location: str,
    table_uuid: str,
    undo: Callable[[], Awaitable[None]],
    context: AuthzContext,
    resolver: Resolver,
    vendor: CredentialVendor,
    judge: BaseJudge,
) -> DeclareTableResponse:
    """The answer to a declaration, with the store's address and a credential to write the table.

    When the credential cannot be issued the declaration is undone, since a retry would otherwise find the name taken.
    """
    response = DeclareTableResponse(location=location, storage_options=store_address(vendor))
    if req.vend_credentials is not False and response.location:
        try:
            vended = await vend_on_spec_door(
                ns,
                context=context,
                resolver=resolver,
                door="declare",
                segments=segments,
                table_uuid=table_uuid,
                location=response.location,
                so=so,
                vendor=vendor,
                judge=judge,
                asked=req.vend_credentials is True,
            )
        except Exception:
            await object_grants.undo_then_take_back(context, await resolver.database(), segments=segments, uuid=table_uuid, undo=undo, reason="vend_failed")
            raise
        response.storage_options = vended or response.storage_options
    response.managed_versioning = True
    return response

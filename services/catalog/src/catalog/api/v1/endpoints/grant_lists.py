"""The endpoints that list grants: those on an object and on all beneath it, and those git declares on it.

An OpenFGA outage is a 503 on every one of them: an empty or partial answer would read as "nobody has access". The
router's guard covers the namespace paths alone, so a route on any other router here must check its own caller, or it is
open to everybody signed in.
"""

from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Query, Request
from lance_namespace import ServiceUnavailableError, UnauthenticatedError
from openfga_sdk import OpenFgaClient
from pydantic import BaseModel, ConfigDict

from catalog.api import declared_grants
from catalog.api.authz import decisions, door_gates, grant_authority
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.authz.objects import named_object
from catalog.api.authz.rungs import DECLARED_GRANTS_SUFFIX
from catalog.api.dependencies import DatabaseDep, Resolver, ResolverDep
from catalog.api.pagination import ListLimit
from catalog.api.v1.endpoints.access import require_warehouse_review
from catalog.core.identifiers import parse_identifier
from catalog.schemas import DeclaredGrant, DeclaredGrantList, GrantKind, ScopedGrant, ScopedGrantPage
from catalog.services import scoped_grants, subject_tuples
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_reads
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.door_caller import caller_subject


namespace_router = APIRouter(prefix="/management/v1/namespace", tags=["access"])
warehouse_router = APIRouter(prefix="/management/v1/warehouse", tags=["access"])
project_router = APIRouter(prefix="/management/v1/projects", tags=["access"])
warehouses_router = APIRouter(prefix="/management/v1/warehouses", tags=["access"])


class _GrantQuery(BaseModel):
    """What a grant listing narrows to, and where its page resumes."""

    model_config = ConfigDict(frozen=True)

    #: The subject whose grants are listed, as the store holds it; `None` lists every subject's.
    user: str | None
    relation: str | None
    kind: GrantKind | None
    limit: int
    page_token: str | None
    #: The relation, by kind, the caller must hold on an object to be shown its grants; `None` where the route's own
    #: check already covers every object beneath.
    judged_by: frozendict[str, str] | None = None
    #: The same for an object in the trash. A name is free once dropped, so a dropped object under this name may have
    #: lain in another namespace of the same name.
    trashed_judged_by: frozendict[str, str] | None = None


#: The relation asked of each dropped object beneath a namespace's name.
_TRASHED_REVIEWED_BY: Final[frozendict[str, str]] = frozendict({"namespace": "can_review_access", "table": "can_review_access"})
#: What a caller must hold on each object of a project to be shown another subject's grants there. Holding
#: `can_read_assignments` on the project gives it on none of the warehouses, namespaces and tables beneath.
_ASSIGNMENTS_READ_BY: Final[frozendict[str, str]] = frozendict(
    {
        "project": "can_read_assignments",
        "role": "can_read",
        "warehouse": "can_read_assignments",
        "namespace": "can_read_assignments",
        "table": "can_read_assignments",
    }
)
#: What a caller must hold on each object to be shown its own grants there. A registrar, maintainer, tagger or classifier
#: may hold a grant on an object it cannot see, and is not told its name.
_SEEN_BY: Final[frozendict[str, str]] = frozendict(
    {"project": "can_get_metadata", "role": "can_read", "warehouse": "can_get_metadata", "namespace": "can_get_metadata", "table": "can_get_metadata"}
)


async def _grants_in(context: AuthzContext, *, database: Database, resolver: Resolver, scope: scoped_grants.Scope, query: _GrantQuery) -> ScopedGrantPage:
    """A page of the grants in `scope`, audited as an access review.

    One subject's are read from that subject's tuples; everybody's are read object by object, for the page's objects.

    Raises:
        InvalidInputError: The query narrows to a relation nobody can be granted there.
        ServiceUnavailableError: OpenFGA, the catalog's database or the store holding an index did not answer.
    """
    client = decisions.require_fga(context.settings, context.client, feature="grant listing")
    scoped_grants.require_grantable(scope, query.relation, query.kind)
    actor = caller_subject(context.token)
    audited_on = next(iter(scope.own))
    reading = scoped_grants.Reading(database=database, settings=context.settings, roots=resolver.warehouse_root)

    def kept(found: list[ScopedGrant]) -> list[ScopedGrant]:
        return [grant for grant in found if (query.relation is None or grant.relation == query.relation) and (query.kind is None or grant.kind == query.kind)]

    async def of_the_scope(names: dict[str, scoped_grants.Named]) -> dict[str, scoped_grants.Named]:
        trashed = [obj for obj, named in names.items() if named.trashed is not None]
        if not trashed or (shown := _shown_to(context, client, query.trashed_judged_by)) is None:
            return names
        reviewed = await shown(trashed)
        return {obj: named for obj, named in names.items() if named.trashed is None or obj in reviewed}

    try:
        if query.user is not None:
            tuples = await subject_tuples.tuples_naming(client, query.user)
            names = await of_the_scope(await scoped_grants.named_in(reading, scope, {t.object for t in tuples}))
            held = kept(scoped_grants.grants(tuples, names))
            objects = sorted({grant.object for grant in held})
            # Judged before paging: a page token names the last object of its page, so an object the caller may not be
            # shown would leak its id through the token.
            if (shown := _shown_to(context, client, query.judged_by)) is not None:
                allowed = await shown(objects)
                objects = [obj for obj in objects if obj in allowed]

            async def grants_of(batch: Sequence[str]) -> list[ScopedGrant]:
                return [grant for grant in held if grant.object in batch]

        else:
            named = await of_the_scope(await scoped_grants.objects_in(reading, scope, kind=query.kind))
            objects = list(named)

            async def grants_of(batch: Sequence[str]) -> list[ScopedGrant]:
                return kept(scoped_grants.grants(await scoped_grants.tuples_on(client, batch), named))

        page, token = await scoped_grants.page_of(objects, grants_of, after=query.page_token, limit=query.limit)
    except ServiceUnavailableError:
        audit(AuditAction.ACCESS_REVIEW, AuditOutcome.FAILURE, subject=actor, resource=audited_on, grantee=query.user, reason="unavailable")
        raise
    audit(AuditAction.ACCESS_REVIEW, AuditOutcome.SUCCESS, subject=actor, resource=audited_on, grantee=query.user, delivered=len(page))
    return ScopedGrantPage(grants=page, page_token=token)


def _shown_to(context: AuthzContext, client: OpenFgaClient, judged_by: frozendict[str, str] | None) -> Callable[[Sequence[str]], Awaitable[set[str]]] | None:
    """A function that keeps the objects the caller holds `judged_by`'s relation on, or `None` where nothing is judged."""
    if judged_by is None or context.token is None:
        return None
    caller, rungs = fga_ids.user_object(context.token.asker.alone), judged_by

    async def shown(objects: Sequence[str]) -> set[str]:
        asked = {obj: fga_reads.CheckQuestion(fga_user=caller, relation=rungs[kind], obj=obj) for obj in objects if (kind := obj.partition(":")[0]) in rungs}
        return {obj for obj, allowed in (await fga_reads.check_each(client, asked)).items() if allowed}

    return shown


#: What narrows a grant listing, read off its query.
_GrantUser = Annotated[
    str | None,
    Query(description="List this subject's grants: a principal key (`<idp-id>~<subject>`), `user:<id>`, or a role's assignees (`role:<id>#assignee`)."),
]
_GrantRelation = Annotated[
    str | None, Query(description="List only grants of this relation. Refused with 400 when nobody can be granted it on the objects listed.")
]
_GrantKindQuery = Annotated[GrantKind | None, Query(description="List only grants on objects of this kind.")]
_PageToken = Annotated[str | None, Query(description="The `page_token` of the previous page.")]


@project_router.get("/{id}/grants")
async def list_project_grants(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    limit: ListLimit,
    user: _GrantUser = None,
    relation: _GrantRelation = None,
    kind: _GrantKindQuery = None,
    page_token: _PageToken = None,
) -> ScopedGrantPage:
    """List what one subject was granted on the project, its roles and warehouses, and every namespace and table in them.

    The subject is the caller unless `user` names another. To ask about yourself requires `can_get_metadata` on the project,
    and you are shown your grants on the objects you can see. To ask about anybody else requires `can_read_assignments` on
    the project, and shows their grants only on objects where you hold that permission too: a security admin of the
    project does not hold it on the warehouses, namespaces and tables by that role. Refused with 400 (code 13) for a
    malformed `user` or a `relation` nobody can be granted there, 406 where authorization is off, and 503 when a store does
    not answer.
    """
    decisions.require_fga(context.settings, context.client, feature="grant listing")
    if context.token is None:
        raise UnauthenticatedError("the grant listing needs an authenticated caller")
    caller = fga_ids.user_object(context.token.asker.alone)
    subject = caller if user is None else fga_ids.grantee_object(user)
    judged_by = _SEEN_BY if subject == caller else _ASSIGNMENTS_READ_BY
    await door_gates.require_relation(context, relation=judged_by["project"], obj=fga_ids.project_object(id))
    scope = await scoped_grants.for_project(database, id)
    return await _grants_in(
        context,
        database=database,
        resolver=resolver,
        scope=scope,
        query=_GrantQuery(
            user=subject,
            relation=relation,
            kind=kind,
            limit=limit,
            page_token=page_token,
            judged_by=judged_by,
        ),
    )


@warehouses_router.get("/{warehouse_id}/grants")
async def list_warehouse_grants(
    *,
    warehouse_id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    limit: ListLimit,
    user: _GrantUser = None,
    relation: _GrantRelation = None,
    kind: _GrantKindQuery = None,
    page_token: _PageToken = None,
) -> ScopedGrantPage:
    """List every grant made on the warehouse and on each namespace and table in it.

    Requires `can_read_assignments` on the warehouse. Refused with 400 (code 13) for a malformed `user` or a `relation`
    nobody can be granted there, 406 where authorization is off, and 503 when a store does not answer.
    """
    await require_warehouse_review(warehouse_id, context)
    subject = None if user is None else fga_ids.grantee_object(user)
    return await _grants_in(
        context,
        database=database,
        resolver=resolver,
        scope=scoped_grants.for_warehouse(warehouse_id),
        query=_GrantQuery(user=subject, relation=relation, kind=kind, limit=limit, page_token=page_token),
    )


@namespace_router.get("/{id}/grants")
async def list_namespace_grants(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
    database: DatabaseDep,
    limit: ListLimit,
    user: _GrantUser = None,
    relation: _GrantRelation = None,
    kind: _GrantKindQuery = None,
    page_token: _PageToken = None,
) -> ScopedGrantPage:
    """List every grant made on the namespace and on each namespace and table beneath it.

    Requires `can_review_access` on the namespace. A dropped object that can still be restored is listed only where you
    hold that permission on it too. Refused with 404 (code 1) for no such namespace or one the caller cannot see, or with
    403 (code 15) where the caller sees nothing above it, 400 (code 13) for a malformed `user` or a `relation` nobody can
    be granted there, 406 where authorization is off, and 503 when a store does not answer.
    """
    obj, name = await named_object(resolver, "namespace", parse_identifier(id))
    subject = None if user is None else fga_ids.grantee_object(user)
    return await _grants_in(
        context,
        database=database,
        resolver=resolver,
        scope=scoped_grants.for_namespace(obj, name or id),
        query=_GrantQuery(user=subject, relation=relation, kind=kind, limit=limit, page_token=page_token, trashed_judged_by=_TRASHED_REVIEWED_BY),
    )


def _grantee_key(user: str) -> str:
    """A stored tuple's user as a grant request spells it: a principal's key, or a userset as written."""
    kind, _, rest = user.partition(":")
    return fga_ids.subject_of(rest) if kind == "user" and "#" not in rest else user


async def _declared_grants(context: AuthzContext, *, database: Database, obj: str) -> DeclaredGrantList:
    """Each relation the declaring identity recorded on `obj`, and whether the store holds its tuple without a time limit.

    Raises:
        UnsupportedOperationError: Authorization is off.
        ServiceUnavailableError: OpenFGA did not answer, or the catalog's database did not.
    """
    client = decisions.require_fga(context.settings, context.client, feature="declared grants")
    recorded = await declared_grants.granted_on(database, obj)
    since = {(t.user, t.relation): t.since for t in await fga_reads.read_object_tuples(client, obj) if t.object == obj and t.condition is None}
    return DeclaredGrantList(
        grants=[
            DeclaredGrant(
                grantee=_grantee_key(user),
                relation=relation,
                held=(user, relation) in since,
                written=recorded[user, relation],
                since=since.get((user, relation)),
            )
            for user, relation in sorted(recorded)
        ]
    )


async def _require_declared_read(request: Request, context: AuthzContext, *, fga_type: str, id: str) -> None:
    """Admit the declaring identity, or a caller holding `can_read_assignments` on the project or warehouse."""
    if await grant_authority.admit_the_declaring_identity(request, context, fga_type=fga_type, segments=parse_identifier(id)):
        return
    await door_gates.require_relation(context, relation="can_read_assignments", obj=fga_ids.addressed_object(fga_type, parse_identifier(id)))


async def require_project_declared_read(id: str, *, request: Request, context: AuthzContextDep) -> None:
    """Check the caller of a project's declared grants."""
    await _require_declared_read(request, context, fga_type="project", id=id)


async def require_warehouse_declared_read(id: str, *, request: Request, context: AuthzContextDep) -> None:
    """Check the caller of a warehouse's declared grants."""
    await _require_declared_read(request, context, fga_type="warehouse", id=id)


@project_router.get(f"/{{id}}/{DECLARED_GRANTS_SUFFIX}", dependencies=[Depends(require_project_declared_read)])
async def list_project_declared_grants(*, id: str, context: AuthzContextDep, database: DatabaseDep) -> DeclaredGrantList:
    """List the grants on the project that git declares.

    Requires `can_read_assignments` on the project, or `can_declare_grants` on the estate, which the identity that applies
    git's declaration holds. `held` says whether the grant stands without a time limit, and `written` whether that
    identity made it: false where the subject already held it. Refused with 406 where authorization is off, and 503 when a
    store does not answer.
    """
    return await _declared_grants(context, database=database, obj=fga_ids.project_object(id))


@warehouse_router.get(f"/{{id}}/{DECLARED_GRANTS_SUFFIX}", dependencies=[Depends(require_warehouse_declared_read)])
async def list_warehouse_declared_grants(*, id: str, context: AuthzContextDep, database: DatabaseDep) -> DeclaredGrantList:
    """List the grants on the warehouse that git declares.

    Requires `can_read_assignments` on the warehouse, or `can_declare_grants` on the estate, which the identity that
    applies git's declaration holds. `held` says whether the grant stands without a time limit, and `written` whether that
    identity made it: false where the subject already held it. Refused with 406 where authorization is off, and 503 when a
    store does not answer.
    """
    return await _declared_grants(context, database=database, obj=fga_ids.warehouse_object(id))


@namespace_router.get(f"/{{id}}/{DECLARED_GRANTS_SUFFIX}")
async def list_namespace_declared_grants(*, id: str, context: AuthzContextDep, resolver: ResolverDep, database: DatabaseDep) -> DeclaredGrantList:
    """List the grants on the namespace that git declares.

    Requires `can_read_assignments` on the namespace, or `can_declare_grants` on the estate, which the identity that
    applies git's declaration holds. `held` says whether the grant stands without a time limit, and `written` whether that
    identity made it: false where the subject already held it. Refused with 404 (code 1) for no such namespace or one the
    caller cannot see, or with 403 (code 15) where the caller sees nothing above it and is not that identity, 406 where
    authorization is off, and 503 when a store does not answer.
    """
    obj, _ = await named_object(resolver, "namespace", parse_identifier(id))
    return await _declared_grants(context, database=database, obj=obj)

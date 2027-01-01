"""The endpoints that tell a caller its own permissions.

An OpenFGA outage is a 503 on every one of them: an empty or partial answer would read as "you may do nothing". The router's
guard covers the table, namespace and classification paths alone, so a route on any other router here must check its own
caller, or it is open to everybody signed in.
"""

from collections.abc import Sequence
from typing import Final

from fastapi import APIRouter, Depends
from lance_namespace import InvalidInputError, UnauthenticatedError
from openfga_sdk import OpenFgaClient
from pydantic import BaseModel, ConfigDict

from catalog.api.authz import decisions, door_gates
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.authz.objects import listed_object, named_object, within
from catalog.api.authz.rungs import MOST_TABLES_IN_A_BATCH, UUID_KEYED
from catalog.api.dependencies import Resolver, ResolverDep
from catalog.api.permit_gate import document_the_header
from catalog.api.v1.endpoints.access import can_relations
from catalog.core.identifiers import parse_identifier, require_names
from catalog.schemas import (
    MOST_SELF_VIEW_QUESTIONS,
    MyPermissionsBatchRequest,
    MyPermissionsBatchResponse,
    MyPermissionsResponse,
    ObjectPermissions,
    SelfViewItem,
)
from lakehouse.governed import fga_ids, fga_reads
from lakehouse.governed.asker import Asker


table_router = APIRouter(prefix="/management/v1/table", tags=["access"])
namespace_router = APIRouter(prefix="/management/v1/namespace", tags=["access"])
warehouse_router = APIRouter(prefix="/management/v1/warehouse", tags=["access"])
project_router = APIRouter(prefix="/management/v1/projects", tags=["access"])
classification_router = APIRouter(prefix="/management/v1/classification", tags=["access"])
self_view_router = APIRouter(prefix="/management/v1/access", tags=["access"])


async def _my_permissions(context: AuthzContext, *, resolver: Resolver, fga_type: str, id: str) -> MyPermissionsResponse:
    """The caller's own verdict on every `can_*` action of the object.

    The subject is the bearer's alone: a `user` parameter here would tell any reader what somebody else may do. Not
    audited, because it says nothing about anybody else.
    """
    client = decisions.require_fga(context.settings, context.client, feature="permission self-view")
    if context.token is None:
        raise UnauthenticatedError("the permission self-view needs an authenticated caller")
    segments = parse_identifier(id)
    obj, name = await named_object(resolver, fga_type, segments)
    asker, relations = context.token.asker, can_relations(fga_type)
    subject = fga_ids.user_object(asker.subject)
    # The route's gate has checked that the caller may see the object.
    if asker.permit is not None:
        permissions = await _permissions_under_a_permit(client, await within(resolver, asker, segments, obj=obj), obj=obj, relations=relations)
    else:
        (permissions,) = await _permissions_of(client, subject, [_SelfQuestion(obj=obj, relations=relations)])
    return MyPermissionsResponse(object=obj, name=name, subject=subject, permissions=permissions)


async def _permissions_under_a_permit(client: OpenFgaClient, asker: Asker, *, obj: str, relations: Sequence[str]) -> dict[str, bool]:
    """Which of `relations` the permit, the account and the person all reach on `obj`, which the route's gate has shown them.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer.
    """
    # A relation the permit does not cover is asked of nobody (`fga_reads.lacking`).
    return {relation: relation == _VISIBLE_BY or await fga_reads.check(client, user=asker, relation=relation, obj=obj) for relation in relations}


class _SelfQuestion(BaseModel):
    """What the caller asks about one object: its `relations`, answered only where it holds `visible_by` there."""

    model_config = ConfigDict(frozen=True)

    #: `None` for a name that resolves to no object, which answers every relation false.
    obj: str | None
    relations: tuple[str, ...]
    #: The relation that shows the object to its holder; `None` where the route's gate has checked it.
    visible_by: str | None = None


async def _permissions_of(client: OpenFgaClient, subject: str, asked: Sequence[_SelfQuestion]) -> list[dict[str, bool]]:
    """`subject`'s verdict on each question's relations, in the order asked.

    An object that does not exist, one with an id OpenFGA does not accept and one the subject may not see all answer every
    relation false, so the answer does not tell them apart.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer an item.
    """
    questions: dict[str, fga_reads.CheckQuestion] = {}
    for question in asked:
        if question.obj is None or not fga_ids.is_object_id(question.obj):
            continue
        for relation in (*question.relations, *(() if question.visible_by is None else (question.visible_by,))):
            # A caller may grant only what it holds without a time limit (`authorize_grant`).
            held = fga_reads.PAST_EVERY_BOX if relation.startswith("can_grant_") else None
            questions.setdefault(_pair(relation, question.obj), fga_reads.CheckQuestion(fga_user=subject, relation=relation, obj=question.obj, context=held))
    answered = await fga_reads.check_each(client, questions)

    def verdicts(question: _SelfQuestion) -> dict[str, bool]:
        obj = question.obj
        if obj is None or not fga_ids.is_object_id(obj):
            return dict.fromkeys(question.relations, False)
        if question.visible_by is not None and not answered[_pair(question.visible_by, obj)]:
            return dict.fromkeys(question.relations, False)
        return {relation: answered[_pair(relation, obj)] for relation in question.relations}

    return [verdicts(question) for question in asked]


def _pair(relation: str, obj: str) -> str:
    """The key of one question. An object id holds no space, so two questions never share one."""
    return f"{relation} {obj}"


@table_router.post("/{id}/access/my-permissions", dependencies=[Depends(document_the_header)])
async def list_my_table_permissions(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> MyPermissionsResponse:
    """Tell the caller which `can_*` actions it holds on the table, or under a permit which of them the permit lets it use.

    Requires `can_get_metadata`. Refused with 404 (code 4) for no such table, 406 where authorization is off, and 503 when
    the authorization service does not answer.
    """
    return await _my_permissions(context, resolver=resolver, fga_type="table", id=id)


@namespace_router.post("/{id}/access/my-permissions", dependencies=[Depends(document_the_header)])
async def list_my_namespace_permissions(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> MyPermissionsResponse:
    """Tell the caller which `can_*` actions it holds on the namespace, or under a permit which of them the permit lets it use.

    Requires `can_get_metadata`. Refused with 404 (code 1) for no such namespace, 406 where authorization is off, and 503
    when the authorization service does not answer.
    """
    return await _my_permissions(context, resolver=resolver, fga_type="namespace", id=id)


@warehouse_router.post("/{id}/access/my-permissions")
async def list_my_warehouse_permissions(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> MyPermissionsResponse:
    """Tell the caller which `can_*` actions it holds on the warehouse.

    Requires `can_get_metadata`. Refused with 406 where authorization is off, and 503 when the authorization service does
    not answer.
    """
    await door_gates.require_relation(context, relation="can_get_metadata", obj=fga_ids.warehouse_object(id))
    return await _my_permissions(context, resolver=resolver, fga_type="warehouse", id=id)


@project_router.post("/{id}/access/my-permissions")
async def list_my_project_permissions(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> MyPermissionsResponse:
    """Tell the caller which `can_*` actions it holds on the project.

    Requires `can_get_metadata`, which whoever may see something in the project holds. Anybody else is refused with 403
    (code 15), whether or not the project exists. Refused with 406 where authorization is off, and 503 when the
    authorization service does not answer.
    """
    await door_gates.require_relation(context, relation="can_get_metadata", obj=fga_ids.project_object(id))
    return await _my_permissions(context, resolver=resolver, fga_type="project", id=id)


@classification_router.post("/{id}/access/my-permissions")
async def list_my_classification_permissions(
    *,
    id: str,
    context: AuthzContextDep,
    resolver: ResolverDep,
) -> MyPermissionsResponse:
    """Tell the caller which `can_*` actions it holds on the classification label.

    Requires `can_get_metadata`, which whoever may apply the label holds. Refused with 406 where authorization is off, and
    503 when the authorization service does not answer.
    """
    return await _my_permissions(context, resolver=resolver, fga_type="classification", id=id)


#: The relation that shows an object to its holder. Holding an action does not imply it: a table's maintainer holds
#: `can_maintain` and not `can_get_metadata`.
_VISIBLE_BY: Final = "can_get_metadata"


def _asked_segments(item: SelfViewItem) -> list[str]:
    """The segments of the name or id `item` asks about.

    Raises:
        InvalidInputError: A table's or namespace's name has a segment that is not a name.
    """
    segments = parse_identifier(item.id)
    if item.kind in ("table", "namespace"):
        require_names(segments)
    return segments


async def _asked_object(resolver: Resolver, item: SelfViewItem, segments: list[str]) -> str | None:
    """The object `item` names, or `None` where no object of the kind has the name or it records no uuid.

    With a uuid that is the object dropped under the name, or standing there, which has that uuid. The uuid is the
    caller's own text, so OpenFGA is asked only about one the catalog holds under the name.

    A namespace name of one segment is a warehouse, and answers `None` here.
    """
    match item.kind:
        case "table" | "namespace" as kind:
            if not segments:
                return None
            wanted = None if item.uuid is None else fga_ids.object_of(kind, item.uuid)
            if wanted is not None and any(record.uuid == item.uuid for record in await resolver.trashed(kind, segments)):
                return wanted
            obj = await listed_object(resolver, kind, item.id, segments=segments)
            return obj if obj is not None and obj.startswith(f"{kind}:") and wanted in (None, obj) else None
        case _:
            return f"{item.kind}:{fga_ids.canonical_object_id(segments)}"


@self_view_router.post("/my-permissions")
async def list_my_permissions(*, context: AuthzContextDep, resolver: ResolverDep, body: MyPermissionsBatchRequest) -> MyPermissionsBatchResponse:
    """Tell the caller which `can_*` actions it holds on each of many objects.

    An item names a table or namespace by its name, with its `uuid` to ask about a dropped one, or a warehouse, project or
    classification label by its id, and the actions to answer: all of them when it names none. Each action is false on an
    object you may not see (`can_get_metadata`) and on a name or uuid the catalog records no
    object under, so the answer does not tell the two apart. An action answered true can still be refused for the state of
    the object: a deactivated warehouse refuses everything beneath it but a revoke of access.

    One request asks about at most 1000 pairs of action and object, where the check that you may see an object counts as
    one pair unless you ask for it yourself, and about at most 100 tables and namespaces. Refused with 400 (code 13) past
    either limit, and for an unknown action, a malformed name or a `uuid` on another kind; 401 when not signed in, 406 where
    authorization is off, and 503 when a store does not answer.
    """
    client = decisions.require_fga(context.settings, context.client, feature="permission self-view")
    if context.token is None:
        raise UnauthenticatedError("the permission self-view needs an authenticated caller")
    asked: list[tuple[str, ...]] = []
    for item in body.items:
        defined = can_relations(item.kind)
        if item.relations is not None and (unknown := sorted(set(item.relations) - set(defined))):
            raise InvalidInputError(f"{', '.join(map(repr, unknown))} is not a can_* relation on {item.kind}")
        if item.uuid is not None and item.kind not in UUID_KEYED:
            raise InvalidInputError(f"a uuid names a table or a namespace, and {item.id!r} is asked as a {item.kind}")
        asked.append(tuple(item.relations) if item.relations is not None else defined)
    # Each object's visibility is asked too, so it counts: the limit is the most checks one request sends at once.
    pairs = sum(len({*relations, _VISIBLE_BY}) for relations in asked)
    if pairs > MOST_SELF_VIEW_QUESTIONS:
        raise InvalidInputError(
            f"the items ask {pairs} (relation, object) pairs, each object's visibility among them; one request asks at most {MOST_SELF_VIEW_QUESTIONS}"
        )
    # A namespace costs a read of the store, and so does a table no settled row holds, so they are counted before any is
    # resolved, and resolved one after another: a request then holds one thread of the pool at a time.
    if (named := sum(item.kind in ("table", "namespace") for item in body.items)) > MOST_TABLES_IN_A_BATCH:
        raise InvalidInputError(f"one request names at most {MOST_TABLES_IN_A_BATCH} tables and namespaces, and this one names {named}")
    named_as = [_asked_segments(item) for item in body.items]
    await resolver.read_settled_tables([segments for item, segments in zip(body.items, named_as, strict=True) if item.kind == "table"])
    objects = [await _asked_object(resolver, item, segments) for item, segments in zip(body.items, named_as, strict=True)]
    subject = fga_ids.user_object(context.token.asker.alone)
    questions = [_SelfQuestion(obj=obj, relations=relations, visible_by=_VISIBLE_BY) for obj, relations in zip(objects, asked, strict=True)]
    verdicts = await _permissions_of(client, subject, questions)
    return MyPermissionsBatchResponse(
        results=[
            ObjectPermissions(kind=item.kind, id=item.id, uuid=item.uuid, permissions=permissions)
            for item, permissions in zip(body.items, verdicts, strict=True)
        ]
    )

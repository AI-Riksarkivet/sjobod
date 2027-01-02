"""The endpoints of the labels a project defines and of their attachment to its tables and namespaces (ADR 0211).

An ordinary label authorizes nothing. A lock is defined and deleted here too, and placed at `catalog.api.v1.endpoints.locks`.
The router authorizes the table and namespace endpoints but not the project ones, so each project endpoint checks its
caller itself.
"""

import logging
from collections.abc import Sequence
from typing import Annotated, Final, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from lance_namespace import InvalidInputError, LanceNamespace, PermissionDeniedError, ServiceUnavailableError

from catalog.api import declared, lock_steps
from catalog.api.authz import decisions, door_gates, hierarchy, objects, visible_pages
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.dependencies import ControlEmitterDep, DatabaseDep, NamespaceDep, ResolvedTableDep, Resolver, ResolverDep
from catalog.api.security import actor_of
from catalog.api.v1.endpoints import locks as lock_doors
from catalog.core.identifiers import parse_identifier
from catalog.core.not_found import ProjectNotFoundError
from catalog.core.rows import PlaceState
from catalog.schemas import (
    LabelDefinition,
    LabelDefinitionRequest,
    LabelledObjectsResponse,
    LabelScope,
    LockLies,
    LockOnObject,
    ObjectLabelsResponse,
    RemoveLabelRequest,
    SetLabelRequest,
)
from catalog.services import input_locks, locks, object_labels
from catalog.services import projects as project_registry
from catalog.services.input_locks import NamedLock
from catalog.services.owed_control import CatalogControl, owe_control
from catalog.services.table_claims import ResolvedTable
from lakehouse.database import Database
from lakehouse.events.control_events import CatalogControlEvent, ControlAction
from lakehouse.governed import fga_ids
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.door_caller import caller_subject
from lakehouse.naming import CONTROL_ID_RE
from lakehouse.process.log_handler import said


log = logging.getLogger(__name__)

table_router = APIRouter(prefix="/management/v1/table", tags=["labels"])
namespace_router = APIRouter(prefix="/management/v1/namespace", tags=["labels"])
projects_router = APIRouter(prefix="/management/v1/projects", tags=["labels"])


def _object(kind: LabelScope, uuid: str) -> str:
    """The OpenFGA object a labelled table or namespace is held by."""
    return fga_ids.table_object(uuid) if kind == "table" else fga_ids.namespace_object(uuid)


#: The control actions that announce an attachment and a removal, by the kind of object labelled.
_LABELLED: Final[frozendict[LabelScope, tuple[ControlAction, ControlAction]]] = frozendict(
    {
        "table": ("table_labelled", "table_unlabelled"),
        "namespace": ("namespace_labelled", "namespace_unlabelled"),
    }
)


async def _project_of(resolver: Resolver, segments: Sequence[str]) -> str:
    """The project of the warehouse the named object lies in.

    Raises:
        InvalidInputError: No project owns the warehouse, so no project's labels can reach the object.
    """
    project = await resolver.project_of(segments[0])
    if project is None:
        raise InvalidInputError(f"{fga_ids.canonical_object_id(list(segments))} lies in no project's warehouse, so no project's labels apply to it")
    return project


def _is_clone(table: ResolvedTable) -> bool:
    """Whether the table may read another's files. One being registered may, and its record does not say so yet."""
    return table.reads_another or table.require_row().owed_step == "register"


async def _locks_told(context: AuthzContext, holding: Sequence[tuple[NamedLock, LockLies, PlaceState]], *, project: str) -> list[LockOnObject]:
    """What the caller is told of the locks that hold for an object of `project`.

    A lock follows files into a project whose people may know nothing of the lock's own. So another project's lock is named only
    to who may see the labels there. The others are told as one for each `lies`, since their number would tell of it too.
    """
    others = {lock.project for lock, _, _ in holding} - {project}
    authz = decisions.authorization(context)
    shown = others if authz is None else await decisions.shown_labels_of(authz, others, root=context.settings.fga_root_object)
    hidden = others - shown
    named = [
        LockOnObject(name=lock.name, project=lock.project, uuid=str(lock.definition), lies=lies, state=state)
        for lock, lies, state in holding
        if lock.project not in hidden
    ]
    unnamed = dict.fromkeys(lies for lock, lies, _ in holding if lock.project in hidden)
    return named + [LockOnObject(lies=lies) for lies in unnamed]


async def _describe(
    context: AuthzContext, database: Database, resolver: Resolver, *, kind: LabelScope, segments: Sequence[str], uuid: str, is_clone: bool
) -> ObjectLabelsResponse:
    """The object's labels, the labels its project defines for its kind, and the locks on it, above it and on what it reads."""
    project = await _project_of(resolver, segments)
    canonical = fga_ids.canonical_object_id(list(segments))
    async with database.reading() as session:
        carried = (await object_labels.labels_of(session, project, [UUID(uuid)])).get(UUID(uuid), object_labels.Carried())
        defined = await object_labels.definitions(session, project)
        lying = await locks.lying_on(session, segments, table_uuid=UUID(uuid) if kind == "table" else None)
        read = await input_locks.on_sources(session, UUID(uuid), name=canonical) if is_clone else set()
    holding: list[tuple[NamedLock, LockLies, PlaceState]] = [
        (
            NamedLock(definition=one.row.of.definition, name=one.lock, project=one.row.of.project),
            "own" if kind == one.kind and one.place == canonical else "above",
            one.row.state,
        )
        for one in lying
    ]
    holding += [(lock, "source", state) for lock, state in sorted(read, key=lambda one: (one[0].name, one[0].project, one[1]))]
    return carried.answer(
        kind,
        id=canonical,
        uuid=uuid,
        available=[d for d in defined if kind in d.scope and not d.locked],
        locks=await _locks_told(context, holding, project=project),
    )


async def _set(
    context: AuthzContext,
    database: Database,
    control: CatalogControl,
    *,
    resolver: Resolver,
    body: SetLabelRequest,
    kind: LabelScope,
    segments: Sequence[str],
    uuid: str,
    is_clone: bool = False,
) -> ObjectLabelsResponse:
    """Attach a label to the object, and announce a change in the same transaction.

    The object's row is held for the write, and its labels are deleted with the row when the object ends, so no label
    outlives its object. A rename or a drop to the trash keeps the row and its labels.
    """
    project = await _project_of(resolver, segments)
    canonical = fga_ids.canonical_object_id(list(segments))
    labelled, _ = _LABELLED[kind]
    actor = actor_of(context.token)
    # Named before the transaction opens, since naming reads the store.
    announced = await control.named(CatalogControlEvent(action=labelled, object_type=kind, object_id=_object(kind, uuid), object_name=canonical, actor=actor))
    async with database.writing() as session:
        attached = await object_labels.set_label(
            session,
            project=project,
            name=object_labels.require_name(body.name),
            kind=kind,
            object_uuid=uuid,
            object_name=canonical,
            value=body.value,
            actor=actor,
        )
        extra = {"label": attached.defined.name} | ({"value": attached.value} if attached.value is not None else {})
        owed = await control.owe(session, announced.model_copy(update={"extra": extra})) if attached.changed else None
    await control.send(owed)
    return await _describe(context, database, resolver, kind=kind, segments=segments, uuid=uuid, is_clone=is_clone)


async def _remove(
    context: AuthzContext,
    database: Database,
    control: CatalogControl,
    *,
    resolver: Resolver,
    body: RemoveLabelRequest,
    kind: LabelScope,
    segments: Sequence[str],
    uuid: str,
    is_clone: bool = False,
) -> ObjectLabelsResponse:
    """Remove a label from the object. Only a removal that took one off is announced, in the same transaction."""
    canonical = fga_ids.canonical_object_id(list(segments))
    project = await _project_of(resolver, segments)
    announced = await control.named(
        CatalogControlEvent(
            action=_LABELLED[kind][1],
            object_type=kind,
            object_id=_object(kind, uuid),
            object_name=canonical,
            actor=actor_of(context.token),
            extra={"label": body.name},
        )
    )
    async with database.writing() as session:
        removed = await object_labels.detach(session, project=project, kind=kind, object_uuid=uuid, object_name=canonical, name=body.name)
        owed = await control.owe(session, announced) if removed else None
    await control.send(owed)
    return await _describe(context, database, resolver, kind=kind, segments=segments, uuid=uuid, is_clone=is_clone)


@table_router.post("/{id}/labels/describe", response_model_exclude_none=True)
async def describe_table_labels(
    *,
    id: str,  # noqa: ARG001
    table: ResolvedTableDep,
    context: AuthzContextDep,
    database: DatabaseDep,
    resolver: ResolverDep,
) -> ObjectLabelsResponse:
    """The labels the table carries, who set each and when, and the labels of its project it could carry.

    Requires `can_get_metadata`. A label that is only a marker has no value. `locks` lists each lock on the table and above it.
    For a shallow clone it also lists those on and above every table whose files it reads.
    """
    return await _describe(context, database, resolver, kind="table", segments=table.segments, uuid=table.require_uuid(), is_clone=_is_clone(table))


@table_router.post("/{id}/labels/set", response_model_exclude_none=True)
async def set_table_label(
    *,
    id: str,  # noqa: ARG001
    body: SetLabelRequest,
    table: ResolvedTableDep,
    context: AuthzContextDep,
    database: DatabaseDep,
    control: ControlEmitterDep,
    resolver: ResolverDep,
) -> ObjectLabelsResponse:
    """Attach a label to the table, or change the value it carries, and answer the table's labels.

    Requires `can_label`, which the table's owner and modifiers hold. Refused with 400 when the table's project does not
    define the label for tables, or the definition does not allow the value. Setting the value the label already has
    changes nothing and is not announced.
    """
    return await _set(
        context,
        database,
        control,
        resolver=resolver,
        body=body,
        kind="table",
        segments=table.segments,
        uuid=table.require_uuid(),
        is_clone=_is_clone(table),
    )


@table_router.post("/{id}/labels/remove", response_model_exclude_none=True)
async def remove_table_label(
    *,
    id: str,  # noqa: ARG001
    body: RemoveLabelRequest,
    table: ResolvedTableDep,
    context: AuthzContextDep,
    database: DatabaseDep,
    control: ControlEmitterDep,
    resolver: ResolverDep,
) -> ObjectLabelsResponse:
    """Remove a label from the table, and answer the labels it still carries.

    Requires `can_label`. A label the table does not carry is answered the same way.
    """
    return await _remove(
        context,
        database,
        control,
        resolver=resolver,
        body=body,
        kind="table",
        segments=table.segments,
        uuid=table.require_uuid(),
        is_clone=_is_clone(table),
    )


async def _namespace(id: str, resolver: Resolver, ns: LanceNamespace) -> objects.GovernedObject:
    segments = parse_identifier(id)
    if len(segments) < 2:
        raise InvalidInputError("labels attach to a namespace inside a warehouse, not to the root or a warehouse")
    return await objects.identify_namespace(resolver, ns, segments)


@namespace_router.post("/{id}/labels/describe", response_model_exclude_none=True)
async def describe_namespace_labels(
    *, id: str, ns: NamespaceDep, context: AuthzContextDep, database: DatabaseDep, resolver: ResolverDep
) -> ObjectLabelsResponse:
    """The labels the namespace carries, who set each and when, and the labels of its project it could carry.

    Requires `can_get_metadata`. The root and a warehouse carry no labels: the root is refused with 403, a warehouse
    with 400.
    """
    namespace = await _namespace(id, resolver, ns)
    return await _describe(context, database, resolver, kind="namespace", segments=namespace.segments, uuid=namespace.uuid, is_clone=False)


@namespace_router.post("/{id}/labels/set", response_model_exclude_none=True)
async def set_namespace_label(
    *, id: str, body: SetLabelRequest, ns: NamespaceDep, context: AuthzContextDep, database: DatabaseDep, control: ControlEmitterDep, resolver: ResolverDep
) -> ObjectLabelsResponse:
    """Attach a label to the namespace, or change the value it carries, and answer the namespace's labels.

    Requires `can_label`. Refused with 400 when the namespace's project does not define the label for namespaces, or the
    definition does not allow the value. Setting the value the label already has changes nothing and is not announced.
    """
    namespace = await _namespace(id, resolver, ns)
    await hierarchy.hold_a_namespace_row(ns, namespace, database=database)
    return await _set(context, database, control, resolver=resolver, body=body, kind="namespace", segments=namespace.segments, uuid=namespace.uuid)


@namespace_router.post("/{id}/labels/remove", response_model_exclude_none=True)
async def remove_namespace_label(
    *, id: str, body: RemoveLabelRequest, ns: NamespaceDep, context: AuthzContextDep, database: DatabaseDep, control: ControlEmitterDep, resolver: ResolverDep
) -> ObjectLabelsResponse:
    """Remove a label from the namespace, and answer the labels it still carries.

    Requires `can_label`. A label the namespace does not carry is answered the same way.
    """
    namespace = await _namespace(id, resolver, ns)
    await hierarchy.require_namespace_as_identified(ns, namespace)
    return await _remove(context, database, control, resolver=resolver, body=body, kind="namespace", segments=namespace.segments, uuid=namespace.uuid)


def _project(id: str) -> str:
    if not CONTROL_ID_RE.match(id):
        raise InvalidInputError(f"invalid project id {id!r}: must match {CONTROL_ID_RE.pattern}")
    return id


async def _registered(database: Database, project: str) -> str:
    """The project's id, if the project exists.

    Raises:
        ProjectNotFoundError: It does not.
    """
    async with database.reading() as session:
        registered = await project_registry.get_project(session, project)
    if registered is None:
        raise ProjectNotFoundError(f"project not found: {project}")
    return project


async def _project_opened_by(
    id: str, context: AuthzContextDep, database: DatabaseDep, *relations: Literal["member", "can_get_metadata", "can_define_lock"]
) -> str:
    """The project's id, for whoever holds one of `relations` on it and for an estate admin.

    Anyone else is answered 404 as for a missing project, so the answer does not say that the project exists.
    """
    project = _project(id)
    obj = fga_ids.project_object(project)
    doors = [
        decisions.Right(relation="can_list_all_projects", obj=context.settings.fga_root_object),
        *(decisions.Right(relation=relation, obj=obj) for relation in relations),
    ]
    try:
        await door_gates.require_any_relation(context, doors=doors, about=obj)
    except PermissionDeniedError as exc:
        raise ProjectNotFoundError(f"project not found: {project}") from exc
    return await _registered(database, project)


async def _definer(
    context: AuthzContextDep, database: DatabaseDep, project: str, *, name: str, locked: bool, verb: Literal["can_update", "can_delete"]
) -> locks.Asked | None:
    """The caller, if it may define, change or delete the lock `name`; `None` for an ordinary label and the project's admin.

    `locked` is whether the caller asks for a lock. One that stands under the name decides too: the project's admin may not
    change it, and is refused as anybody else.

    Raises:
        PermissionDeniedError: The caller may not. It reads the same for a lock and a label.
    """
    async with database.reading() as session:
        standing = await locks.definition_of(session, project, name)
    of_a_lock = locked or standing is not None
    if of_a_lock and await declared.declares(context, verb=lock_doors.DECLARES_LOCKS):
        return locks.Asked(by=caller_subject(context.token), for_git=True)
    relation, obj = "can_define_lock" if of_a_lock else "can_administer", fga_ids.project_object(project)
    if standing is not None:
        relation, obj = verb, locks.lock_object(standing)
    try:
        await door_gates.require_relation(context, relation=relation, obj=obj)
    except PermissionDeniedError:
        raise PermissionDeniedError(
            f"you may not change {name!r} in project {project!r}: its admin defines and deletes labels, and its lock managers locks"
        ) from None
    return locks.Asked(by=caller_subject(context.token), for_git=False) if of_a_lock else None


@projects_router.get("/{id}/labels", response_model_exclude_none=True)
async def list_label_definitions(*, id: str, context: AuthzContextDep, database: DatabaseDep) -> list[LabelDefinition]:
    """Every label and lock the project defines, in the order of their names.

    Open to a member of the project, to its lock managers and to whoever may list every project; anyone else is answered
    404.
    """
    project = await _project_opened_by(id, context, database, "member", "can_define_lock")
    async with database.reading() as session:
        return await object_labels.definitions(session, project)


@projects_router.post("/{id}/labels/define", response_model_exclude_none=True)
async def define_label(
    *, id: str, body: LabelDefinitionRequest, context: AuthzContextDep, database: DatabaseDep, resolver: ResolverDep, control: ControlEmitterDep
) -> LabelDefinition:
    """Define a label in the project, extend the definition of that name, or rename one.

    Requires `can_administer` on the project. Labels already attached must stay valid, so a change of the label's kind, or
    a smaller scope or set of allowed values, is refused with 400. Sending the definition again as it stands changes
    nothing.

    `renamed_from` names the label to rename to `name`, and the rest of the body is its definition from then on, under the
    same rules. The objects that carry the label keep it. Refused with 404 when the project defines no label of that name,
    and with 409 (code 2) when it defines another one named `name`.

    With `locked`, define or change a lock instead, which requires `can_define_lock` on the project, or `can_update` on the
    lock that stands. The project's admin holds neither. It lies nowhere until it is placed.

    `places` is for the identity that applies git's declaration (`can_declare_locks` on the estate): every namespace the lock is
    to lie on, in place of those it named before. It places nothing. A project that expects the lock waits until it lies on each
    of them. Neither the namespace nor its warehouse need be there yet. Refused with 400 from anybody else, for a label and
    for a whole warehouse, and with 404 for a namespace in another project's warehouse.
    """
    project = _project(id)
    current = object_labels.require_name(body.renamed_from) if body.renamed_from is not None else None
    by = await _definer(context, database, project, name=current or body.name, locked=body.locked, verb="can_update")
    if by is not None and not body.locked:
        # Here, and not by the row that stands: once the lock is deleted, the change would make a label, which only the
        # project's admin may define.
        raise InvalidInputError(f"{current or body.name!r} is a lock, and a lock never becomes a label; send `locked` as true")
    if body.places is not None and (by is None or not by.for_git):
        raise InvalidInputError("only git's definition of a lock names `places`; place the lock at its own endpoint")
    settling = lock_doors.settling_of(context, database, control) if by is not None else None
    await _registered(database, project)
    asked = object_labels.proposed(
        project=project,
        name=body.name,
        description=body.description,
        scope=body.scope,
        kind=body.kind,
        allowed_values=body.allowed_values,
        actor=actor_of(context.token),
        locked=body.locked,
        managed_by=by.managed_by if by is not None else None,
        declared_places=await lock_doors.declared_places(resolver, project, body.places or []),
    )
    async with lock_doors.changing(context, database, project=project, obj=fga_ids.project_object(project)) as session:
        defined, changed = await (object_labels.define(session, asked) if current is None else object_labels.rename(session, asked, current=current))
        if changed and by is not None and settling is not None:
            # Before the commit, so that no lock has a row and cannot refuse.
            await lock_steps.switch_on(settling.client, project, UUID(defined.uuid), by=by.by)
        owed = (
            await owe_control(
                control,
                session,
                action="label_defined",
                object_type="label",
                object_id=object_labels.label_object(defined.uuid),
                actor=actor_of(context.token),
                extra=_told(defined) | ({"renamed_from": current} if current not in (None, defined.name) else {}),
            )
            if changed
            else None
        )
    await control.send(owed)
    if changed and by is not None:
        _audit_lock(defined, by, change="define" if current in (None, defined.name) else "rename")
        await lock_doors.open_what_waited(context, database, project)
    return defined


def _told(defined: LabelDefinition) -> dict[str, str | bool]:
    """What an event says of a label, or of a lock."""
    return {"project": defined.project, "name": defined.name} | ({"locked": True} if defined.locked else {})


def _audit_lock(defined: LabelDefinition, by: locks.Asked, *, change: Literal["define", "rename", "delete"]) -> None:
    audit(
        AuditAction.LOCK_CHANGE,
        AuditOutcome.SUCCESS,
        subject=by.by,
        resource=locks.lock_object(UUID(defined.uuid)),
        change=change,
        project=defined.project,
        lock=defined.name,
    )


@projects_router.post("/{id}/labels/{name}/delete", response_model_exclude_none=True)
async def delete_label_definition(*, id: str, name: str, context: AuthzContextDep, database: DatabaseDep, control: ControlEmitterDep) -> LabelDefinition:
    """Delete a label definition of the project.

    Requires `can_administer` on the project. Refused with 409 while a table or namespace of the project carries the
    label; the refusal says how many and names up to five. An object in the trash does not count, and has lost the
    label if it is restored later.

    A lock requires `can_delete` on it instead, and is refused with 409 while it lies anywhere, the trash included. Its
    clearances end with it, each announced as `grant_revoked`.
    """
    project = _project(id)
    by = await _definer(context, database, project, name=object_labels.require_name(name), locked=False, verb="can_delete")
    settling = lock_doors.settling_of(context, database, control) if by is not None else None
    await _registered(database, project)
    async with lock_doors.changing(context, database, project=project, obj=fga_ids.project_object(project)) as session:
        if by is not None and (lock := await locks.definition_of(session, project, name)) is not None:
            await lock_steps.tell_that_it_ends(control, session, lock, project=project, by=by.by)
        deleted = await object_labels.delete_definition(session, project, name=name, by=by)
        owed = await owe_control(
            control,
            session,
            action="label_deleted",
            object_type="label",
            object_id=object_labels.label_object(deleted.uuid),
            actor=actor_of(context.token),
            extra=_told(deleted),
        )
    await control.send(owed)
    if by is not None and settling is not None:
        _audit_lock(deleted, by, change="delete")
        try:
            await lock_steps.end_lock(settling.client, UUID(deleted.uuid), by=by.by)
        except ServiceUnavailableError as exc:
            # The lock is deleted and lies nowhere, so what is left of it in OpenFGA gives nobody anything.
            log.error("deleted_lock_keeps_its_tuples", extra={"lock": deleted.uuid, "error": said(exc)})
    return deleted


@projects_router.get("/{id}/labels/objects", response_model_exclude_none=True)
async def list_labelled_objects(
    *,
    id: str,
    context: AuthzContextDep,
    database: DatabaseDep,
    label: Annotated[str | None, Query(description="Only the objects carrying this label.")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    page_token: Annotated[str | None, Query(description="Continue after this object (the previous page's `page_token`).")] = None,
) -> LabelledObjectsResponse:
    """The project's labelled tables and namespaces with their labels, a page at a time.

    Open to whoever may see something in the project (`can_get_metadata`) and to whoever may list every project; anyone else
    is answered 404. An object is listed when the caller holds `can_get_metadata` on it, under its current name. One in the
    trash is not listed. A label the project does not define answers an empty list. A page may be short, or empty, while
    more objects follow: read on while the answer has a `page_token`.
    """
    project = await _project_opened_by(id, context, database, "can_get_metadata")

    async def fetch(after: str | None, size: int) -> list[tuple[str, ObjectLabelsResponse]]:
        async with database.reading() as session:
            found = await object_labels.labelled(session, project, label=label, after=after, size=size)
        return [(item.key, item.labels) for item in found]

    async def judged_on(batch: Sequence[ObjectLabelsResponse]) -> list[str | None]:
        return [_object(item.kind, item.uuid) for item in batch]

    page, next_token = await visible_pages.judged_rows(
        decisions.authorization(context),
        relation="can_get_metadata",
        fetch=fetch,
        objects_of=judged_on,
        after=page_token or None,
        limit=limit,
    )
    return LabelledObjectsResponse(project=project, objects=list(page), page_token=next_token)

"""The endpoints of a project's locks: who manages them, where each lies and whom it lets in.

The router leaves the project endpoints open, so each checks its caller itself. Each answers once OpenFGA holds the change:
a clearance that was taken away refuses the next request. A lock is defined and deleted at the label endpoints.
"""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Path
from lance_namespace import (
    ConcurrentModificationError,
    InvalidInputError,
    LanceNamespaceError,
    NamespaceNotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
    TableNotFoundError,
)
from pydantic import BaseModel, ConfigDict
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.api import declared, gate_steps, lock_steps
from catalog.api.authz import decisions, door_gates, hierarchy
from catalog.api.authz.context import AuthzContext, AuthzContextDep
from catalog.api.dependencies import ControlEmitterDep, DatabaseDep, Resolver, ResolverDep
from catalog.api.v1.endpoints.members import ProjectId
from catalog.core.identifiers import parse_identifier
from catalog.core.not_found import LabelNotFoundError
from catalog.schemas import (
    ClearedHolder,
    ExpectedLocks,
    ExpectedLocksRequest,
    Lock,
    LockHolder,
    LockHolderName,
    LockHolderRequest,
    LockLiftRequest,
    LockManager,
    LockManagers,
    LockPlace,
    LockPlaceRequest,
    LockReleaseRequest,
)
from catalog.services import locks, object_labels, project_gates, projects
from catalog.services.owed_control import CatalogControl
from catalog.services.registries import GIT
from catalog.services.row_locks import waiting_at_most
from lakehouse.database import Database
from lakehouse.governed import fga_ids
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.door_caller import caller_subject
from lakehouse.governed.principal import Principal
from lakehouse.records.project_records import ProjectRecord


management_router = APIRouter(prefix="/management/v1/projects", tags=["locks"])

#: What makes a caller the identity that applies the locks git declares, asked on the estate root.
DECLARES_LOCKS: Final = "can_declare_locks"
_APPOINTS: Final = "can_appoint_lock_manager"
#: A lock lies within a warehouse: a namespace there has two segments or more, a table three.
_FEWEST_SEGMENTS: Final = frozendict({"namespace": 2, "table": 3})

type LockName = Annotated[str, Path(description="The lock's name.")]
type LockVerb = Literal["can_read_clearances", "can_place", "can_lift", "can_clear", "can_name_upkeep"]


def settling_of(context: AuthzContext, database: Database, control: CatalogControl) -> lock_steps.Settling:
    """What a change is written to OpenFGA with.

    Raises:
        ServiceUnavailableError: Authorization is off, so there is nothing a lock could refuse.
    """
    if (client := decisions.wired(context.settings, context.client)) is None:
        raise ServiceUnavailableError("authorization is not configured on this deployment, so it has no locks")
    return lock_steps.Settling(client=client, database=database, control=control)


@asynccontextmanager
async def changing(context: AuthzContext, database: Database, *, project: str, obj: str) -> AsyncGenerator[AsyncSession]:
    """The transaction of a change's first step, which waits for the other changes of the project's locks.

    A change of what git declares is refused in it, and audited here as a denial.
    """
    try:
        async with database.writing() as session, waiting_at_most(session, what=f"the locks of project {project!r}"):
            await locks.hold_project(session, project)
            yield session
    except PermissionDeniedError:
        audit(AuditAction.AUTHZ, AuditOutcome.DENY, subject=caller_subject(context.token), resource=obj, reason="managed_by_git")
        raise


def _require_it_stands(state: str | None) -> None:
    """Refuse to answer a change that another request took back before it was written."""
    if state is None:
        raise ConcurrentModificationError("another request took this back meanwhile; read it again")


# The managers of every lock of a project


async def _appointed(database: Database, project: str) -> LockManagers:
    async with database.reading() as session:
        managers = await locks.holders(session, project)
    return LockManagers(project=project, managers=[LockHolder.model_validate(row) for row in managers])


async def _appointing(context: AuthzContext) -> locks.Asked:
    """The caller, if it may appoint a project's lock managers.

    Raises:
        PermissionDeniedError: It may not.
    """
    for_git = await declared.declares(context, verb=DECLARES_LOCKS)
    if not for_git:
        await door_gates.require_relation(context, relation=_APPOINTS, obj=context.settings.fga_root_object)
    return locks.Asked(by=caller_subject(context.token), for_git=for_git)


@management_router.get("/{project_id}/lock-managers", response_model_exclude_none=True)
async def list_lock_managers(*, project_id: ProjectId, context: AuthzContextDep, database: DatabaseDep) -> LockManagers:
    """Who places and lifts the project's locks and decides whom they let in.

    Open to the project's lock managers (`can_define_lock`), to whoever may appoint them (`can_appoint_lock_manager` on the
    estate) and to the identity that applies git's declaration. An empty list beside a lock that lies somewhere means that
    nobody can change that lock until the estate's admin appoints a manager.
    """
    root, obj = context.settings.fga_root_object, fga_ids.project_object(project_id)
    doors = [
        decisions.Right(relation="can_define_lock", obj=obj),
        decisions.Right(relation=_APPOINTS, obj=root),
        decisions.Right(relation=DECLARES_LOCKS, obj=root),
    ]
    await door_gates.require_any_relation(context, doors=doors, about=obj)
    return await _appointed(database, project_id)


@management_router.put("/{project_id}/lock-managers", response_model_exclude_none=True)
async def appoint_lock_manager(
    *, project_id: ProjectId, body: LockManager, context: AuthzContextDep, database: DatabaseDep, control: ControlEmitterDep
) -> LockManagers:
    """Appoint a manager of the project's locks, and answer all of them.

    Requires `can_appoint_lock_manager` on the estate, which the estate's admin holds and a project's admin does not. A
    manager is a person or an account, never a role. Appointing one again changes nothing. Each appointment that git does not
    declare raises an alarm, since whoever appoints can appoint themselves.

    Refused with 404 when the project does not exist, and with 409 (code 14) for a principal that was offboarded or is being
    removed.
    """
    asked = await _appointing(context)
    settling = settling_of(context, database, control)
    fga_ids.require_a_named_issuer(fga_ids.user_object(body.principal), context.settings.named_idp_ids)
    holding = locks.Holding(project=project_id, role="manager", principal=body.principal)
    async with changing(context, database, project=project_id, obj=fga_ids.project_object(project_id)) as session:
        row_id = await locks.let_in(session, holding, asked=asked)
    _require_it_stands(await lock_steps.settle_holder(settling, row_id))
    await open_what_waited(context, database, project_id)
    return await _appointed(database, project_id)


@management_router.delete("/{project_id}/lock-managers", response_model_exclude_none=True)
async def remove_lock_manager(
    *, project_id: ProjectId, body: LockManager, context: AuthzContextDep, database: DatabaseDep, control: ControlEmitterDep
) -> LockManagers:
    """Take a manager of the project's locks away, and answer those left.

    Requires `can_appoint_lock_manager` on the estate. Removing one who is not a manager changes nothing.

    Refused with 409 (code 14) for the last manager while a lock lies somewhere in the project: nobody could lift it then.
    Git's identity is refused the same, and removes only whom git appointed. Offboarding a person is never refused for it.
    """
    asked = await _appointing(context)
    settling = settling_of(context, database, control)
    holding = locks.Holding(project=project_id, role="manager", principal=body.principal)
    async with changing(context, database, project=project_id, obj=fga_ids.project_object(project_id)) as session:
        row_id = await locks.let_go(session, holding, asked=asked)
    if row_id is not None:
        await lock_steps.settle_holder(settling, row_id)
    return await _appointed(database, project_id)


# The locks a project expects


@management_router.put("/{project_id}/expected-locks")
async def expect_locks(*, project_id: ProjectId, body: ExpectedLocksRequest, context: AuthzContextDep, database: DatabaseDep) -> ExpectedLocks:
    """Name the locks the project expects, in place of those it expected, and answer which are missing.

    A name that is added and whose lock does not stand yet stops the project until it does: nobody reads or writes a row,
    gets a credential for files or makes a table, the cleared and the estate's admin included, and no table ends. So in a
    project that is in use, place the lock first. A lock stands when it is defined, the project has a lock manager, and it
    lies settled on a namespace or a table, and on every namespace that git's definition names. A lock made by hand names
    none, so its first place counts: place it everywhere before you name it here. Names, settings, grants and the locks
    themselves can be changed meanwhile.

    The project stops waiting as soon as all of them stand, or the missing names are taken off. It does not wait again when
    a lock stops standing later.

    Requires `can_define_lock` on the project, which its lock managers hold and its admin does not, or `can_declare_locks`
    on the estate. In a project that git declares it takes git's identity (`can_declare_projects` and `can_declare_locks`),
    and everybody else is refused with 403.

    Refused with 400 for more than 20 names, a name given twice or one that cannot name a label; with 404 when the project
    does not exist; and with 409 (code 14) when the project would wait while a table of it is in a chain of more than 8
    shallow clones, or in one that leads back to itself, or while the catalog finishes the end of a table of it, which takes a
    minute, and up to 15 where a catalog pod was stopped meanwhile. A request that stops before its answer is finished within a
    minute, and until then rows may still be read.
    """
    record = await _may_expect(context, database, project_id)
    client = gate_steps.client_of(context)
    names = project_gates.require_names(body.names)
    caller = caller_subject(context.token)
    async with database.writing() as session:
        held = await project_gates.hold(session, project_id)
        if held.managed_by != record.managed_by:
            raise ConcurrentModificationError(f"who declares project {project_id!r} changed meanwhile; retry")
        await project_gates.expect(session, held, names)
    audit(
        AuditAction.LOCK_CHANGE,
        AuditOutcome.SUCCESS,
        subject=caller,
        resource=fga_ids.project_object(project_id),
        change="expect",
        project=project_id,
        expected=names,
    )
    await gate_steps.settle(client, database, project_id, by=caller)
    async with database.reading() as session:
        if (answer := await projects.get_project(session, project_id)) is None:
            raise hierarchy.project_not_found(project_id)
        return (await project_gates.shown(session, [answer]))[project_id]


async def _may_expect(context: AuthzContext, database: Database, project: str) -> ProjectRecord:
    """The project, for a caller who may say which locks it expects.

    Raises:
        PermissionDeniedError: The caller may not. It reads the same when there is no such project.
        ProjectNotFoundError: There is no such project, and the caller may declare locks.
    """
    root, obj = context.settings.fga_root_object, fga_ids.project_object(project)
    declares_locks = decisions.Right(relation=DECLARES_LOCKS, obj=root)
    record = await hierarchy.standing_project(database, project)
    manager = None if record is None else record.managed_by

    async def at_its_door() -> None:
        await door_gates.require_any_relation(context, doors=[decisions.Right(relation="can_define_lock", obj=obj), declares_locks], about=obj)

    await declared.admit_change(context, manager=manager, obj=obj, verb=declared.DECLARES_PROJECTS, at_its_door=at_its_door)
    if manager == GIT:
        # To take a name off can open rows, which the identity that declares projects has no say in.
        await door_gates.require_any_relation(context, doors=[declares_locks], about=obj)
    if record is None:
        raise hierarchy.project_not_found(project)
    return record


async def open_what_waited(context: AuthzContext, database: Database, project: str) -> None:
    """Judge again whether the project waits, after a change that may have brought the last thing it waited for."""
    async with database.reading() as session:
        waits = await project_gates.is_shut(session, project)
    if waits:
        await gate_steps.settle(gate_steps.client_of(context), database, project, by=caller_subject(context.token))


# One lock


class _Opened(BaseModel):
    """The lock a request names, and the caller that may do what it asks."""

    model_config = ConfigDict(frozen=True)

    project: str
    definition: uuid.UUID
    asked: locks.Asked

    @property
    def obj(self) -> str:
        return locks.lock_object(self.definition)


async def _opened(context: AuthzContext, database: Database, *, project: str, name: str, verb: LockVerb) -> _Opened:
    """The lock, for a caller who holds `verb` on it, and for git's identity.

    Raises:
        PermissionDeniedError: The caller holds no such right. It reads the same when there is no such lock.
        LabelNotFoundError: The project has no such lock, and the caller manages its locks.
    """
    async with database.reading() as session:
        definition = await locks.definition_of(session, project, name)
    for_git = await declared.declares(context, verb=DECLARES_LOCKS)
    if not for_git:
        relation, obj = ("can_define_lock", fga_ids.project_object(project)) if definition is None else (verb, locks.lock_object(definition))
        try:
            await door_gates.require_relation(context, relation=relation, obj=obj)
        except PermissionDeniedError:
            raise PermissionDeniedError(f"only a lock manager of project {project!r} may do this to a lock of it") from None
    if definition is None:
        raise LabelNotFoundError(f"lock not found: {name}")
    return _Opened(project=project, definition=definition, asked=locks.Asked(by=caller_subject(context.token), for_git=for_git))


async def _place_shown(resolver: Resolver, lies: locks.Lying) -> LockPlace:
    exists: bool | None = None
    if lies.kind == "namespace":
        segments = parse_identifier(lies.place)
        # A change of the lock has landed by now, so a store that does not answer leaves only this out.
        with suppress(LanceNamespaceError, OSError):
            exists = await resolver.unless_bucket_missing(segments, resolver.namespace_uuid(segments), absent=None) is not None
    told = {"kind": lies.kind, "id": lies.place, "trashed": lies.trashed, "exists": exists}
    return LockPlace.model_validate(lies.row.model_dump(exclude={"id"}) | told)


async def _shown(database: Database, resolver: Resolver, lock: _Opened) -> Lock:
    async with database.reading() as session:
        definition = await object_labels.definition(session, lock.definition)
        places = await locks.places_of(session, lock.definition)
        named = await locks.holders(session, lock.project, definition=lock.definition)
    return Lock(
        definition=definition,
        places=[await _place_shown(resolver, one) for one in places],
        cleared=[ClearedHolder.model_validate(row) for row in named if row.role == "cleared"],
        upkeep=[LockHolder.model_validate(row) for row in named if row.role == "upkeep"],
    )


@management_router.get("/{project_id}/locks/{name}", response_model_exclude_none=True)
async def describe_lock(*, project_id: ProjectId, name: LockName, context: AuthzContextDep, database: DatabaseDep, resolver: ResolverDep) -> Lock:
    """Where the lock lies, whom it lets in, and the accounts it names for upkeep.

    Requires `can_read_clearances` on the lock, which the project's lock managers hold; open to the identity that applies
    git's declaration too. A lock manager who finds no such lock is answered 404, and anyone else 403 either way.
    """
    return await _shown(database, resolver, await _opened(context, database, project=project_id, name=name, verb="can_read_clearances"))


@management_router.post("/{project_id}/locks/{name}/release", response_model_exclude_none=True)
async def release_lock(
    *, project_id: ProjectId, name: LockName, body: LockReleaseRequest, context: AuthzContextDep, database: DatabaseDep, resolver: ResolverDep
) -> Lock:
    """Stop managing a lock from git, lifting nothing and removing nobody, and answer the lock.

    The lock, its places, whom it lets in and its upkeep accounts can then be changed at the lock endpoints, and so can the
    named managers of the project. Any other manager stays git's. What is not finished is finished as it was asked for.
    Whatever git does not declare stays as it is, so a request can be repeated. The namespaces that git's definition named in
    `places` are forgotten, so a project that waited for one of them alone stops waiting.

    Requires `can_declare_locks` on the estate. Refused with 404 when the project has no such lock, and with 409 (code 14)
    while a named manager is still being appointed, which takes a minute at most.
    """
    await door_gates.require_relation(context, relation=DECLARES_LOCKS, obj=context.settings.fga_root_object)
    gate_steps.client_of(context)
    obj, caller = fga_ids.project_object(project_id), caller_subject(context.token)
    async with changing(context, database, project=project_id, obj=obj) as session:
        if (definition := await locks.definition_of(session, project_id, name)) is None:
            raise LabelNotFoundError(f"lock not found: {name}")
        managers = await locks.release(session, project_id, definition, managers=body.managers)
    lock = _Opened(project=project_id, definition=definition, asked=locks.Asked(by=caller, for_git=True))
    audit(AuditAction.LOCK_CHANGE, AuditOutcome.SUCCESS, subject=caller, resource=lock.obj, change="release", project=project_id, lock=name)
    for manager in managers:
        audit(
            AuditAction.LOCK_CHANGE,
            AuditOutcome.SUCCESS,
            subject=caller,
            resource=obj,
            change="release",
            project=project_id,
            role="manager",
            grantee=manager,
        )
    await open_what_waited(context, database, project_id)
    return await _shown(database, resolver, lock)


def _segments_within(name: str, kind: Literal["namespace", "table"]) -> list[str]:
    """The segments of an object inside a warehouse; `InvalidInputError` for any other id."""
    segments = parse_identifier(name)
    if len(segments) < _FEWEST_SEGMENTS[kind]:
        raise InvalidInputError(f"{name!r} names no {kind} inside a warehouse: a lock lies on a namespace or a table there, never on a whole warehouse")
    return segments


async def declared_places(resolver: Resolver, project: str, names: list[str]) -> list[str]:
    """The namespaces git says a lock of the project lies on, as their places are named. Neither they nor their warehouses need be there.

    Raises:
        InvalidInputError: One names the root or a whole warehouse.
        NamespaceNotFoundError: One lies in a warehouse of another project.
    """
    places = []
    for name in names:
        segments = _segments_within(name, "namespace")
        if await resolver.warehouse_root(segments[0]) is not None and await resolver.project_of(segments[0]) != project:
            raise NamespaceNotFoundError(f"namespace not found: {name}")
        places.append(fga_ids.canonical_object_id(segments))
    return places


async def _spot(resolver: Resolver, project: str, body: LockPlaceRequest, *, for_git: bool) -> locks.Spot:
    """The place `body` names in the project, where a lock is to lie. Git may name a namespace that is not made yet.

    Raises:
        InvalidInputError: It names the root or a whole warehouse, or too few segments for a table.
        NamespaceNotFoundError: No such namespace in the project, or for git no such warehouse.
        TableNotFoundError: No such table in the project.
        TableChangedError: The table's registration has not admitted its dataset yet.
    """
    segments = _segments_within(body.id, body.kind)
    absent = (TableNotFoundError if body.kind == "table" else NamespaceNotFoundError)(f"{body.kind} not found: {body.id}")
    if await resolver.project_of(segments[0]) != project:
        raise absent
    if body.kind == "table":
        table = await resolver.table(segments)
        if table.location is None:
            raise absent
        table.require_admitted()
        return locks.Spot(warehouse=segments[0], table_uuid=uuid.UUID(table.require_uuid()))
    if not for_git and await resolver.namespace_uuid(segments) is None:
        raise absent
    return locks.Spot(warehouse=segments[0], namespace=fga_ids.canonical_object_id(segments))


@management_router.put("/{project_id}/locks/{name}/places", response_model_exclude_none=True)
async def place_lock(
    *,
    project_id: ProjectId,
    name: LockName,
    body: LockPlaceRequest,
    context: AuthzContextDep,
    database: DatabaseDep,
    resolver: ResolverDep,
    control: ControlEmitterDep,
) -> Lock:
    """Lock a namespace with everything beneath it, or a table, and answer the lock.

    Requires `can_place` on the lock. From the answer on, whoever the lock does not let in is refused there, whatever
    grants they hold. A request that stops before its answer is finished within a minute. Placing a lock where it lies
    changes nothing.

    The identity that applies git's declaration may name a namespace that is not there yet, if its warehouse is. The namespace
    is under the lock once it is made, and `exists` says of each namespace whether it is there.

    Refused with 400 for a whole warehouse; with 404 when the project has no such namespace or table; and with 409 (code 14)
    while the lock is being lifted from there, while the table's registration is unfinished, while the catalog finishes the
    end of a table of the project, when the project has no lock manager, who alone could lift it, or when a table of the
    project is in a chain of more than 8 shallow clones, or in one that leads back to itself, where a lock could miss a clone.
    Refused with 409 too while the table, or a table into or out of the namespace, is being moved. The lock then
    holds all the same, and the catalog finishes the request after the move.
    """
    lock = await _opened(context, database, project=project_id, name=name, verb="can_place")
    settling = settling_of(context, database, control)
    spot = await _spot(resolver, project_id, body, for_git=lock.asked.for_git)
    async with changing(context, database, project=project_id, obj=lock.obj) as session:
        await object_labels.definition(session, lock.definition)
        row_id = await locks.place(session, lock.definition, spot, project=project_id, asked=lock.asked)
    _require_it_stands(await lock_steps.settle_place(settling, resolver, row_id))
    await open_what_waited(context, database, project_id)
    return await _shown(database, resolver, lock)


@management_router.delete("/{project_id}/locks/{name}/places", response_model_exclude_none=True)
async def lift_lock(
    *,
    project_id: ProjectId,
    name: LockName,
    body: LockLiftRequest,
    context: AuthzContextDep,
    database: DatabaseDep,
    resolver: ResolverDep,
    control: ControlEmitterDep,
) -> Lock:
    """Lift the lock from a namespace, a table or files that a locked table left, and answer the lock.

    Requires `can_lift` on the lock. Name the place by its `kind`, `id` and `trashed` as `GET` shows them. Its bucket may be
    gone. `trashed` lifts the lock from every table of that name in the trash, and without it none of them is reached.
    Lifting the lock from where it does not lie changes nothing, so a request can be repeated. Files it is lifted from may be
    registered again by whoever may register a table there, and the new table is then not under the lock.

    Refused with 400 for a namespace or files with `trashed`, with 403 for a place that git declares, which its identity alone lifts,
    and with 409 (code 14) while the table, or a table into or out of the namespace, is being moved. The lock then holds until
    the move is over, and the catalog lifts it.
    """
    lock = await _opened(context, database, project=project_id, name=name, verb="can_lift")
    settling = settling_of(context, database, control)
    if body.trashed and body.kind != "table":
        raise InvalidInputError(f"only a table is lifted from in the trash: leave 'trashed' out for a {body.kind}")
    name_shown = body.id if body.kind == "location" else fga_ids.canonical_object_id(parse_identifier(body.id))
    async with changing(context, database, project=project_id, obj=lock.obj) as session:
        lifted = await locks.lift(session, lock.definition, kind=body.kind, name=name_shown, trashed=body.trashed, asked=lock.asked)
    for row_id in lifted:
        await lock_steps.settle_place(settling, resolver, row_id)
    return await _shown(database, resolver, lock)


_NAMES: Final[frozendict[Literal["cleared", "upkeep"], LockVerb]] = frozendict({"cleared": "can_clear", "upkeep": "can_name_upkeep"})


@management_router.put("/{project_id}/locks/{name}/holders", response_model_exclude_none=True)
async def add_lock_holder(
    *,
    project_id: ProjectId,
    name: LockName,
    body: LockHolderRequest,
    context: AuthzContextDep,
    database: DatabaseDep,
    resolver: ResolverDep,
    control: ControlEmitterDep,
) -> Lock:
    """Let a principal past the lock, or name a machine account for the upkeep of the files, and answer the lock.

    Requires `can_clear` or `can_name_upkeep` on the lock. A clearance gives no right of its own: whoever holds one still
    needs a grant. Naming somebody again with another `ends_at` moves the end.

    Refused with 400 for a role, for an `ends_at` gone by or more than 270 years off, and for a person or an `ends_at` under
    `upkeep`; and with 409 (code 14) for a principal that was offboarded or is being removed.
    """
    lock = await _opened(context, database, project=project_id, name=name, verb=_NAMES[body.role])
    settling = settling_of(context, database, control)
    _require_it_may_hold(body)
    fga_ids.require_a_named_issuer(fga_ids.user_object(body.principal), context.settings.named_idp_ids)
    holding = locks.Holding(project=project_id, role=body.role, principal=body.principal, definition=lock.definition)
    async with changing(context, database, project=project_id, obj=lock.obj) as session:
        await object_labels.definition(session, lock.definition)
        row_id = await locks.let_in(session, holding, asked=lock.asked, ends_at=body.ends_at)
    _require_it_stands(await lock_steps.settle_holder(settling, row_id))
    return await _shown(database, resolver, lock)


def _require_it_may_hold(body: LockHolderRequest) -> None:
    if body.role == "upkeep":
        if not Principal.parse(body.principal).is_machine:
            raise InvalidInputError(f"{body.principal} is a person: only a machine account tends the files. Clear a person instead")
        if body.ends_at is not None:
            raise InvalidInputError("an upkeep account has no end: remove it when its work is over")
    elif body.ends_at is not None:
        lasting = body.ends_at - datetime.now(UTC)
        if lasting <= timedelta(0):
            raise InvalidInputError("'ends_at' has gone by")
        if lasting > locks.LONGEST_CLEARANCE:
            raise InvalidInputError("'ends_at' is more than 270 years off; leave it out for a clearance with no end")


@management_router.delete("/{project_id}/locks/{name}/holders", response_model_exclude_none=True)
async def remove_lock_holder(
    *,
    project_id: ProjectId,
    name: LockName,
    body: LockHolderName,
    context: AuthzContextDep,
    database: DatabaseDep,
    resolver: ResolverDep,
    control: ControlEmitterDep,
) -> Lock:
    """Take a clearance back, or name an account for upkeep no longer, and answer the lock.

    Requires `can_clear` or `can_name_upkeep` on the lock. The lock refuses the principal's next request. A credential for
    the files that an upkeep account already holds works until it expires. Removing somebody the lock does not name changes
    nothing.
    """
    lock = await _opened(context, database, project=project_id, name=name, verb=_NAMES[body.role])
    settling = settling_of(context, database, control)
    holding = locks.Holding(project=project_id, role=body.role, principal=body.principal, definition=lock.definition)
    async with changing(context, database, project=project_id, obj=lock.obj) as session:
        row_id = await locks.let_go(session, holding, asked=lock.asked)
    if row_id is not None:
        await lock_steps.settle_holder(settling, row_id)
    return await _shown(database, resolver, lock)

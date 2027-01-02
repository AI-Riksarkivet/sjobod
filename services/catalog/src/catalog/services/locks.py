"""The rows of a project's locks: who manages them, whom each lets in, and where each lies.

OpenFGA decides who passes a lock, and the rows say what it should hold. So a change is two steps. The first, here, writes
what is wanted in the row, with a state that owes the step to OpenFGA. The second, `catalog.api.lock_steps`, writes OpenFGA
and then settles the row. Where a request stops between them, the catalog's timer takes the second step.

A lock is a label definition that is `locked` (`catalog.services.object_labels` defines and deletes it).

Every function runs in its caller's transaction.
"""

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from typing import Final, Literal, cast

from lance_namespace import ConcurrentModificationError, PermissionDeniedError, TableNotFoundError
from openfga_sdk.client.models import ClientTuple
from pydantic import BaseModel, ConfigDict
from sqlalchemy import ColumnElement, func
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import and_, col, not_, or_, select, update
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlmodel.sql.expression import Select

from catalog.core.not_found import WarehouseNotFoundError
from catalog.core.rows import HolderRole, LabelDefinitionRow, LockHolderRow, LockPlaceRow, PlaceState
from catalog.services import principal_profiles, principals, projects, source_edges, warehouses
from catalog.services.registries import GIT
from catalog.services.row_locks import hold_key
from lakehouse.governed import fga_ids, fga_writes
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records.governed_objects import GovernedObjectRow
from lakehouse.records.project_records import ProjectRow
from lakehouse.records.table_rows import beneath
from lakehouse.records.warehouse_records import WarehouseRow


__all__ = [
    "LONGEST_CLEARANCE",
    "THE_CLOCK",
    "Asked",
    "Crossing",
    "Ended",
    "Holding",
    "LockLiesAboveError",
    "Lying",
    "Measured",
    "MoveCrossesLocksError",
    "Spot",
    "Stopped",
    "above_the_table",
    "at_row",
    "definition_of",
    "edges",
    "end_lapsed",
    "end_those_of",
    "hold_changes",
    "hold_places_at",
    "hold_project",
    "holder_tuple",
    "holders",
    "holding_on",
    "is_named",
    "keep_owed",
    "let_go",
    "let_in",
    "lies_at",
    "lift",
    "lift_all_of",
    "lift_from_names",
    "lock_object",
    "lying_on",
    "measure",
    "names_in_or_left_in",
    "names_in_warehouse",
    "names_of_project_lying",
    "place",
    "places_of",
    "projects_to_release",
    "refuse_a_hand",
    "refuse_beneath_a_place",
    "release",
    "release_declared",
    "require_judged",
    "stopped",
    "switch_tuples",
    "trashed_at",
]

#: Who ended a clearance whose time was up.
THE_CLOCK: Final = "system:catalog"
#: How far off a clearance may end, 270 years. OpenFGA holds the length as 64-bit nanoseconds and refuses more than 292 years
#: (measured: 9223372036.854775s is taken, .854776s is not). Under 272, its seconds as a float still keep each microsecond.
LONGEST_CLEARANCE: Final = timedelta(days=270 * 365)
#: Orders the changes of one project's locks. Judging a last manager needs it: a place and a removal write different rows.
_PROJECT_KEY: Final = "sjobod.locks:"
#: Stands where a lock's name would. The project may be deleted, and its lock with it.
_OF_ANOTHER_PROJECT: Final = "a lock of another project"

_RELATIONS: Final[frozendict[HolderRole, str]] = frozendict({"manager": "lock_manager", "cleared": "cleared", "upkeep": "upkeep"})


class Asked(BaseModel):
    """Who asks for a change."""

    model_config = ConfigDict(frozen=True)

    #: The caller's principal key.
    by: str
    #: Whether it is the identity that applies git's declaration.
    for_git: bool

    @property
    def managed_by(self) -> Literal["git"] | None:
        return GIT if self.for_git else None


class Holding(BaseModel):
    """One principal in one role: a manager of every lock of the project, or somebody one lock names."""

    model_config = ConfigDict(frozen=True)

    project: str
    role: HolderRole
    principal: str
    #: `None` for a manager.
    definition: uuid.UUID | None = None


class Spot(BaseModel):
    """Where a lock is to lie: a namespace by its canonical name, or a table by its uuid."""

    model_config = ConfigDict(frozen=True)

    warehouse: str
    namespace: str | None = None
    table_uuid: uuid.UUID | None = None


class Lying(BaseModel):
    """One lock at one of its places."""

    model_config = ConfigDict(frozen=True)

    lock: str
    row: LockPlaceRow
    #: The namespace's or the table's name, or the path of the files. A table in the trash goes by its last name.
    place: str
    #: Whether it is a table in the trash.
    trashed: bool

    @property
    def kind(self) -> Literal["namespace", "table", "location"]:
        if self.row.location is not None:
            return "location"
        return "table" if self.row.namespace is None else "namespace"


class Crossing(BaseModel):
    """The locks a table's move crosses, each by its definition. A lock that lies on the table itself goes with it."""

    model_config = ConfigDict(frozen=True)

    #: Those that hold for the table now and would no longer.
    left: frozenset[uuid.UUID] = frozenset()
    #: Those that lie above its new name.
    entered: frozenset[uuid.UUID] = frozenset()


class MoveCrossesLocksError(ConcurrentModificationError):
    """A move crosses locks that nobody has judged yet. Nothing was changed."""

    def __init__(self, crossing: Crossing) -> None:
        super().__init__("the locks around the table changed while it was being moved; retry")
        self.crossing = crossing


class LockLiesAboveError(PermissionDeniedError):
    """A lock covers a table that no uuid identifies, which therefore stays where it is. Nothing was changed."""


class Ended(BaseModel):
    """What an offboarding takes from a principal."""

    model_config = ConfigDict(frozen=True)

    #: The rows that are to be settled.
    rows: list[uuid.UUID]
    #: Every project of the estate in which a lock lies and that has no manager, whoever managed it before.
    unmanaged: list[str]


def lock_object(definition: uuid.UUID) -> str:
    """The lock as OpenFGA names it. A rename keeps it."""
    return f"lock:{definition}"


def switch_tuples(project: str, definition: uuid.UUID) -> list[ClientTuple]:
    """What makes the lock refuse, and gives it to the project's managers. A lock without them refuses nobody."""
    lock = lock_object(definition)
    return [
        ClientTuple(user=fga_ids.project_object(project), relation="project", object=lock),
        ClientTuple(user=fga_ids.USER_WILDCARD, relation="everyone", object=lock),
    ]


def holder_tuple(row: LockHolderRow) -> ClientTuple:
    """The tuple that lets OpenFGA know of the holder.

    Its condition starts at `changed_at`, which moves with every change of the row, and always ends at `ends_at`. So compare a
    stored tuple with the row by its end (`fga_reads.end_of`), never by its start.
    """
    obj = fga_ids.project_object(row.project) if row.definition is None else lock_object(row.definition)
    condition = None
    if row.ends_at is not None and row.changed_at is not None:
        lasting = max(row.ends_at - row.changed_at, timedelta(0))
        context = {"grant_time": row.changed_at.isoformat(), "grant_duration": f"{lasting.total_seconds():.6f}s"}
        condition = fga_writes.RelationshipCondition(name="non_expired_grant", context=context)
    return ClientTuple(user=fga_ids.user_object(row.principal), relation=_RELATIONS[row.role], object=obj, condition=condition)


def refuse_a_hand(managed_by: str | None, asked: Asked, *, what: str) -> None:
    """Refuse a change of what git declares to everybody but the identity that applies it.

    Raises:
        PermissionDeniedError: Git declares it, and `asked` is not for git.
    """
    if managed_by == GIT and not asked.for_git:
        raise PermissionDeniedError(f"{what} is declared in git. Change its declaration in git; a door admits only the identity that reconciles it.")


async def hold_project(session: AsyncSession, project: str) -> None:
    """Wait for the other changes of the project's locks, and keep them waiting until this transaction ends.

    Raises:
        ProjectNotFoundError: The project does not exist, or is being deleted.
        ConcurrentModificationError: Another transaction held the project past the wait.
    """
    await hold_changes(session, project)
    await projects.require_held(session, project)


async def hold_changes(session: AsyncSession, project: str) -> None:
    """Wait for the other changes of the project's locks, whether or not it stands, and keep them waiting."""
    await hold_key(session, f"{_PROJECT_KEY}{project}")


async def definition_of(session: AsyncSession, project: str, name: str) -> uuid.UUID | None:
    """The lock of that name, or `None` where the project has none. An ordinary label is none."""
    found = await session.exec(
        select(LabelDefinitionRow.id).where(
            col(LabelDefinitionRow.project) == project, col(LabelDefinitionRow.name) == name, col(LabelDefinitionRow.locked).is_(True)
        )
    )
    return found.first()


# Holders


async def holders(session: AsyncSession, project: str, *, definition: uuid.UUID | None = None) -> Sequence[LockHolderRow]:
    """Everybody a lock names, or with no `definition` the project's managers, in the order of their principals."""
    of_it = col(LockHolderRow.definition).is_not_distinct_from(definition)
    found = await session.exec(select(LockHolderRow).where(col(LockHolderRow.project) == project, of_it).order_by(col(LockHolderRow.principal)))
    return found.all()


async def _held(session: AsyncSession, holding: Holding) -> LockHolderRow | None:
    found = await session.exec(
        select(LockHolderRow)
        .where(
            col(LockHolderRow.project) == holding.project,
            col(LockHolderRow.definition).is_not_distinct_from(holding.definition),
            col(LockHolderRow.role) == holding.role,
            col(LockHolderRow.principal) == holding.principal,
        )
        .with_for_update()
    )
    return found.first()


async def _change_holder(session: AsyncSession, row: LockHolderRow, **values: object) -> None:
    await session.exec(update(LockHolderRow).where(col(LockHolderRow.id) == row.id).values(**values, changed_at=func.clock_timestamp()))


async def let_in(session: AsyncSession, holding: Holding, *, asked: Asked, ends_at: datetime | None = None) -> uuid.UUID:
    """Want the holder, until `ends_at` where it is given, and answer the row to settle. Call `hold_project` first.

    Raises:
        ConcurrentModificationError: The principal was offboarded, or the holder is being removed.
        PermissionDeniedError: Git declares the holder, and `asked` is not for git.
    """
    # The offboarding takes the same lock, so it either sees this row or has left its record.
    await principal_profiles.hold_principal(session, holding.principal)
    if await principals.read_record(session, holding.principal) is not None:
        raise ConcurrentModificationError(f"{holding.principal} was offboarded, and is given nothing")
    row = await _held(session, holding)
    if row is None:
        wanted = LockHolderRow(id=uuid.uuid4(), **holding.model_dump(), ends_at=ends_at, state="adding", changed_by=asked.by, managed_by=asked.managed_by)
        session.add(wanted)
        return wanted.id
    if row.state == "removing":
        raise ConcurrentModificationError(f"{holding.principal} is being removed; retry shortly")
    refuse_a_hand(row.managed_by, asked, what=f"{holding.principal}'s place at the lock")
    if row.ends_at != ends_at:
        await _change_holder(session, row, ends_at=ends_at, state="adding", changed_by=asked.by, managed_by=asked.managed_by)
    elif row.managed_by != asked.managed_by:
        await _change_holder(session, row, changed_by=asked.by, managed_by=asked.managed_by)
    return row.id


async def let_go(session: AsyncSession, holding: Holding, *, asked: Asked) -> uuid.UUID | None:
    """Want the holder gone, and answer the row to settle, or `None` where there is nothing to remove. Call `hold_project` first.

    Git removes only what git declared.

    Raises:
        ConcurrentModificationError: It is the last manager of a project in which a lock lies.
        PermissionDeniedError: Git declares the holder, and `asked` is not for git.
    """
    row = await _held(session, holding)
    if row is None or (asked.for_git and row.managed_by != GIT):
        return None
    refuse_a_hand(row.managed_by, asked, what=f"{holding.principal}'s place at the lock")
    await _change_holder(session, row, state="removing", changed_by=asked.by)
    if holding.role == "manager" and holding.project in await _unmanaged(session):
        raise ConcurrentModificationError(
            f"{holding.principal} is the last lock manager of project {holding.project!r}, in which a lock lies; appoint another first"
        )
    return row.id


async def _unmanaged(session: AsyncSession) -> list[str]:
    """Every project in which a lock lies and that has no manager OpenFGA knows of."""
    managed = select(LockHolderRow.project).where(col(LockHolderRow.role) == "manager", col(LockHolderRow.state) == "held")
    found = await session.exec(select(LockPlaceRow.project).where(col(LockPlaceRow.project).not_in(managed)).distinct().order_by(col(LockPlaceRow.project)))
    return [project for project in found.all() if project is not None]


async def is_named(session: AsyncSession, principal: str) -> bool:
    """Whether some lock lets `principal` in, or has them as its manager or for upkeep."""
    return (await session.exec(select(LockHolderRow.id).where(col(LockHolderRow.principal) == principal).limit(1))).first() is not None


async def end_those_of(session: AsyncSession, principal: str, *, by: str) -> Ended:
    """Want `principal` gone from every lock, whoever declared it and even as the last manager.

    Somebody who leaves must lose their access at once. The locks stay, and the estate's admin appoints another manager.
    """
    of_them = col(LockHolderRow.principal) == principal
    for project in (await session.exec(select(LockHolderRow.project).where(of_them).distinct().order_by(col(LockHolderRow.project)))).all():
        await hold_changes(session, project)
    await principal_profiles.hold_principal(session, principal)
    marked = await session.exec(
        update(LockHolderRow).where(of_them).values(state="removing", changed_by=by, changed_at=func.clock_timestamp()).returning(col(LockHolderRow.id))
    )
    return Ended(rows=list(marked.scalars().all()), unmanaged=await _unmanaged(session))


async def end_lapsed(session: AsyncSession, *, limit: int) -> None:
    """Want each clearance gone whose time is up, at most `limit` of them. OpenFGA lets nobody in by it since its end."""
    lapsed = (
        select(LockHolderRow.id)
        .where(col(LockHolderRow.ends_at) <= func.clock_timestamp(), col(LockHolderRow.state) == "held")
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    ended = update(LockHolderRow).where(col(LockHolderRow.id).in_(lapsed))
    await session.exec(ended.values(state="removing", changed_by=THE_CLOCK, changed_at=func.clock_timestamp()))


# What git hands to the lock doors


#: A manager whose appointment is under way stays git's, or it would be told as one made by hand.
_APPOINTING: Final = and_(col(LockHolderRow.role) == "manager", col(LockHolderRow.state) == "adding")


async def release(session: AsyncSession, project: str, definition: uuid.UUID, *, managers: Collection[str]) -> list[str]:
    """Hand the lock, its places and whom it names to the lock doors, and those of `managers` whom git appointed, who are answered.

    Nothing is lifted and nobody is removed. A step that is owed stays owed. Call `hold_project` first.

    Raises:
        ConcurrentModificationError: One of `managers` is still being appointed.
    """
    named = and_(
        col(LockHolderRow.project) == project,
        col(LockHolderRow.role) == "manager",
        col(LockHolderRow.managed_by) == GIT,
        col(LockHolderRow.principal).in_(managers),
    )
    if appointing := (await session.exec(select(LockHolderRow.principal).where(named, _APPOINTING))).all():
        raise ConcurrentModificationError(f"{', '.join(sorted(appointing))} is still being appointed; retry shortly")
    released = (await session.exec(select(LockHolderRow.principal).where(named).order_by(col(LockHolderRow.principal)))).all()
    await _hand_over(
        session,
        definitions=col(LabelDefinitionRow.id) == definition,
        places=col(LockPlaceRow.definition) == definition,
        holders=or_(col(LockHolderRow.definition) == definition, named),
    )
    return list(released)


async def release_declared(session: AsyncSession, project: str) -> None:
    """Hand every lock that git declares in the project to the lock doors, and its managers. Call `hold_changes` first."""
    await _hand_over(
        session,
        definitions=col(LabelDefinitionRow.project) == project,
        places=col(LockPlaceRow.project) == project,
        holders=and_(col(LockHolderRow.project) == project, not_(_APPOINTING)),
    )


async def _hand_over(session: AsyncSession, *, definitions: ColumnElement[bool], places: ColumnElement[bool], holders: ColumnElement[bool]) -> None:
    await session.exec(update(LabelDefinitionRow).where(definitions).values(managed_by=None, declared_places=[]))
    await session.exec(update(LockPlaceRow).where(places).values(managed_by=None))
    await session.exec(update(LockHolderRow).where(holders).values(managed_by=None))


async def projects_to_release(session: AsyncSession) -> list[str]:
    """Every project in which `release_declared` has something to hand over."""
    found: set[str | None] = set()
    for project in (
        select(LabelDefinitionRow.project).where(col(LabelDefinitionRow.managed_by) == GIT),
        select(LockPlaceRow.project).where(col(LockPlaceRow.managed_by) == GIT),
        select(LockHolderRow.project).where(col(LockHolderRow.managed_by) == GIT, not_(_APPOINTING)),
    ):
        found.update((await session.exec(project.distinct())).all())
    return sorted(project for project in found if project is not None)


# Places


def _at(spot: Spot) -> tuple[ColumnElement[bool], ...]:
    return (col(LockPlaceRow.namespace).is_not_distinct_from(spot.namespace), col(LockPlaceRow.table_uuid).is_not_distinct_from(spot.table_uuid))


async def _placed(session: AsyncSession, definition: uuid.UUID, spot: Spot) -> LockPlaceRow | None:
    found = await session.exec(select(LockPlaceRow).where(col(LockPlaceRow.definition) == definition, *_at(spot)).with_for_update())
    return found.first()


async def _change_place(session: AsyncSession, row: LockPlaceRow, **values: object) -> None:
    await session.exec(update(LockPlaceRow).where(col(LockPlaceRow.id) == row.id).values(**values, changed_at=func.clock_timestamp()))


async def place(session: AsyncSession, definition: uuid.UUID, spot: Spot, *, project: str, asked: Asked) -> uuid.UUID:
    """Want the lock at `spot`, and answer the row to settle. Call `hold_project` first, which keeps the lock too.

    Raises:
        ConcurrentModificationError: The lock is being lifted from there, the project has no lock manager, or a table of the
            project is being ended or in a chain of clones that is too long for a lock to follow.
        WarehouseNotFoundError: The warehouse is gone, or is being deleted.
        TableNotFoundError: The table has ended.
        PermissionDeniedError: Git declares the place, and `asked` is not for git.
    """
    row = await _placed(session, definition, spot)
    if row is not None:
        if row.state == "unlocking":
            raise ConcurrentModificationError("the lock is being lifted from there; retry shortly")
        refuse_a_hand(row.managed_by, asked, what="this place of the lock")
        if row.managed_by != asked.managed_by:
            await _change_place(session, row, changed_by=asked.by, managed_by=asked.managed_by)
        return row.id
    managers = await holders(session, project)
    if not any(manager.state == "held" for manager in managers):
        raise ConcurrentModificationError(f"project {project!r} has no lock manager, so nobody could lift the lock; the estate's admin appoints one first")
    if (beyond := (await source_edges.tables_out_of_reach(session, [project])).get(project)) is not None:
        raise ConcurrentModificationError(
            f"table {beyond!r} is in a chain of more than {source_edges.LONGEST_CHAIN} shallow clones, or in one that leads back to itself, "
            f"so a lock in project {project!r} could miss a clone; end a clone of the chain first"
        )
    await source_edges.refuse_while_one_ends(session, project)
    # A delete of the warehouse looks for places once it has marked the row, and waits for this.
    if await warehouses.hold_while_granted(session, spot.warehouse) is None:
        raise WarehouseNotFoundError(f"warehouse not found: {spot.warehouse}")
    # A table that is ending hands its places on to its clones, and would miss one that is written after that.
    if spot.table_uuid is not None and not await source_edges.hold_relations(session, fga_ids.table_object(str(spot.table_uuid))):
        raise TableNotFoundError("the table has ended")
    row_id = uuid.uuid4()
    wanted = insert(LockPlaceRow).values(
        id=row_id, definition=definition, project=project, **spot.model_dump(), state="locking", changed_by=asked.by, managed_by=asked.managed_by
    )
    if (await session.exec(wanted.on_conflict_do_nothing().returning(col(LockPlaceRow.id)))).first() is None:
        # The end of a table that the clone at `spot` reads does not wait for the project's other changes, and placed the lock there.
        return await place(session, definition, spot, project=project, asked=asked)
    return row_id


async def lift(
    session: AsyncSession, definition: uuid.UUID, *, kind: Literal["namespace", "table", "location"], name: str, trashed: bool, asked: Asked
) -> list[uuid.UUID]:
    """Want the lock gone from what `places_of` shows by this `kind`, `name` and `trashed`, and answer the rows to settle.

    That is one place at most, or every table of the name in the trash. Git lifts only what git placed. Call `hold_project`
    first.

    Raises:
        PermissionDeniedError: Git declares a place, and `asked` is not for git.
    """
    there = [one.row.id for one in await places_of(session, definition) if (one.kind, one.place, one.trashed) == (kind, name, trashed)]
    rows = (await session.exec(select(LockPlaceRow).where(col(LockPlaceRow.id).in_(there)).order_by(col(LockPlaceRow.id)).with_for_update())).all()
    lifted = [row for row in rows if not asked.for_git or row.managed_by == GIT]
    for row in lifted:
        refuse_a_hand(row.managed_by, asked, what="this place of the lock")
        await _change_place(session, row, state="unlocking", changed_by=asked.by)
    return [row.id for row in lifted]


async def lift_from_names(session: AsyncSession, warehouse: str, *, by: str) -> list[uuid.UUID]:
    """Want every lock gone from the namespace names of a warehouse whose delete has ended the namespaces. Answers the rows to settle."""
    return await _lift_all(session, col(LockPlaceRow.warehouse) == warehouse, col(LockPlaceRow.namespace).is_not(None), by=by)


async def lift_all_of(session: AsyncSession, project: str, *, by: str) -> list[uuid.UUID]:
    """Want the locks of a project being deleted gone from every table and namespace, and answer the rows to settle.

    The files they are kept on stay locked, by no project's lock any more.
    """
    its_own = col(LockPlaceRow.project) == project
    await session.exec(select(LockPlaceRow.id).where(its_own).order_by(col(LockPlaceRow.id)).with_for_update())
    lifted = await _lift_all(session, its_own, col(LockPlaceRow.location).is_(None), by=by)
    files = update(LockPlaceRow).where(its_own, col(LockPlaceRow.location).is_not(None))
    # A lift of one that is not finished is dropped: without its lock nothing is left to finish it with.
    await session.exec(files.values(definition=None, project=None, state="locked"))
    return lifted


def above_the_table() -> ColumnElement[bool]:
    """Whether a place is a namespace above the table whose row the statement joins, by its name now or when it was dropped."""
    name = func.coalesce(col(GovernedObjectRow.name), col(GovernedObjectRow.dropped_as))
    in_its_warehouse = col(LockPlaceRow.warehouse) == func.split_part(name, CATALOG_DELIMITER, 1)
    return and_(in_its_warehouse, func.starts_with(name, col(LockPlaceRow.namespace).concat(CATALOG_DELIMITER)))


def holding_on(tables: ColumnElement[bool]) -> Select[uuid.UUID, str]:
    """Each lock, once with its project, that lies on or above a table whose row `tables` picks. One being lifted is left out."""
    lies = or_(col(LockPlaceRow.table_uuid) == col(GovernedObjectRow.object_uuid), above_the_table())
    held = select(LockPlaceRow.definition, LockPlaceRow.project).join(GovernedObjectRow, lies)
    lying = held.where(col(GovernedObjectRow.kind) == "table", tables, col(LockPlaceRow.state) != "unlocking").distinct()
    # Only a place on files can outlast its lock.
    return cast("Select[uuid.UUID, str]", lying)


async def _lift_all(session: AsyncSession, *where: ColumnElement[bool], by: str) -> list[uuid.UUID]:
    held = select(LockPlaceRow.id).where(*where).order_by(col(LockPlaceRow.id)).with_for_update()
    lifted = update(LockPlaceRow).where(col(LockPlaceRow.id).in_(held)).values(state="unlocking", changed_by=by, changed_at=func.clock_timestamp())
    return list((await session.exec(lifted.returning(col(LockPlaceRow.id)))).scalars().all())


async def trashed_at(session: AsyncSession, namespace: str) -> list[str]:
    """The uuids of the namespaces in the trash that had the name. An undrop brings each back with its uuid."""
    found = await session.exec(
        select(GovernedObjectRow.object_uuid).where(
            col(GovernedObjectRow.kind) == "namespace", col(GovernedObjectRow.dropped_at).is_not(None), col(GovernedObjectRow.dropped_as) == namespace
        )
    )
    return [str(one) for one in found.all()]


def edges(row: LockPlaceRow, *, namespaces: Collection[str]) -> list[ClientTuple]:
    """The tuples that lay the lock on its place: on its table, or on each of `namespaces`, the uuids its name leads to.

    Files have none, and no name leads from them to a namespace.
    """
    objects = map(fga_ids.namespace_object, dict.fromkeys(namespaces)) if row.table_uuid is None else [fga_ids.table_object(str(row.table_uuid))]
    return [ClientTuple(user=lock_object(row.of.definition), relation="lock", object=obj) for obj in objects]


async def _lying(session: AsyncSession, *where: ColumnElement[bool]) -> list[Lying]:
    """The places that match, each with the lock's name and its own, in the order of both."""
    found = await session.exec(
        select(LockPlaceRow, LabelDefinitionRow.name, GovernedObjectRow.name, GovernedObjectRow.dropped_as)
        .join(LabelDefinitionRow, col(LabelDefinitionRow.id) == col(LockPlaceRow.definition))
        .outerjoin(GovernedObjectRow, col(GovernedObjectRow.object_uuid) == col(LockPlaceRow.table_uuid))
        .where(*where)
    )
    lying = [
        Lying(lock=lock, row=row, place=row.namespace or row.location or table or dropped_as or str(row.table_uuid), trashed=dropped_as is not None)
        for row, lock, table, dropped_as in found.all()
    ]
    return sorted(lying, key=lambda one: (one.lock, one.place))


async def at_row(session: AsyncSession, place_id: uuid.UUID) -> Lying:
    """The place of a row that this transaction holds."""
    [lying] = await _lying(session, col(LockPlaceRow.id) == place_id)
    return lying


async def places_of(session: AsyncSession, definition: uuid.UUID) -> list[Lying]:
    """Where the lock lies, the trash included."""
    return await _lying(session, col(LockPlaceRow.definition) == definition)


async def lying_on(session: AsyncSession, segments: Sequence[str], *, table_uuid: uuid.UUID | None = None) -> list[Lying]:
    """The locks on an object and on every namespace above it. A namespace is given by `segments`, a table by its uuid too."""
    names = _names_from_the_top(segments if table_uuid is None else segments[:-1])
    # By the warehouse too, which has an index. The name alone has none.
    at_or_above = and_(col(LockPlaceRow.warehouse) == segments[0], col(LockPlaceRow.namespace).in_(names))
    # Left out for a namespace: compared with no uuid, the column matches every place that is a namespace.
    return await _lying(session, at_or_above if table_uuid is None else or_(at_or_above, col(LockPlaceRow.table_uuid) == table_uuid))


def _at_the_name(segments: Sequence[str]) -> ColumnElement[bool]:
    return and_(col(LockPlaceRow.warehouse) == segments[0], col(LockPlaceRow.namespace) == fga_ids.canonical_object_id(list(segments)))


async def lies_at(session: AsyncSession, segments: Sequence[str]) -> bool:
    """Whether a row places a lock at the namespace's own name, in whatever state the row is."""
    return (await session.exec(select(LockPlaceRow.id).where(_at_the_name(segments)).limit(1))).first() is not None


async def hold_places_at(session: AsyncSession, segments: Sequence[str]) -> Sequence[LockPlaceRow]:
    """The places at the namespace's own name, none of which is lifted or settled before this transaction ends.

    Raises:
        ConcurrentModificationError: A lock is being lifted from there.
    """
    found = await session.exec(select(LockPlaceRow).where(_at_the_name(segments)).order_by(col(LockPlaceRow.id)).with_for_update(read=True))
    rows = found.all()
    if any(row.state == "unlocking" for row in rows):
        raise ConcurrentModificationError("a lock is being lifted from there; retry shortly")
    return rows


async def refuse_beneath_a_place(session: AsyncSession, table: Sequence[str]) -> None:
    """Refuse what would take the table named `table` from where a lock covers it, for a table that no uuid identifies.

    OpenFGA knows no such table, so nobody can be shown to be cleared for it.

    Raises:
        LockLiesAboveError: A lock lies on a namespace above the table, or its project waits for the locks it expects.
    """
    if lying := await lying_on(session, table[:-1]):
        name = fga_ids.canonical_object_id(list(table))
        raise LockLiesAboveError(
            f"the catalog holds no identity for the table {name!r}, and a lock lies on {lying[0].place!r} above it; a lock manager lifts the lock first"
        )
    gate = select(ProjectRow.id).join(WarehouseRow, col(WarehouseRow.project) == col(ProjectRow.id)).where(col(WarehouseRow.id) == table[0])
    if (await session.exec(gate.where(col(ProjectRow.gate_shut)))).first() is not None:
        name = fga_ids.canonical_object_id(list(table))
        raise LockLiesAboveError(f"the catalog holds no identity for the table {name!r}, and its project waits for the locks it expects")


def _names_from_the_top(namespace: Sequence[str]) -> list[str]:
    """The names of the namespace and of each one above it."""
    return [fga_ids.canonical_object_id(list(namespace[:depth])) for depth in range(2, len(namespace) + 1)]


async def require_judged(session: AsyncSession, table_uuid: uuid.UUID, *, source: Sequence[str], destination: Sequence[str], judged: Crossing) -> None:
    """Refuse a table's move between two names of one warehouse unless every lock it crosses was `judged`.

    Call it in the transaction that records the move, once that holds the warehouse's row: a step of a place waits for the
    row, and then finds the move.

    Raises:
        MoveCrossesLocksError: The move crosses a lock that was not judged.
        ConcurrentModificationError: A lock is being placed or lifted there, so nobody can say yet whether it holds.
    """
    left, entered = set(_names_from_the_top(source[:-1])), set(_names_from_the_top(destination[:-1]))
    above = and_(col(LockPlaceRow.warehouse) == source[0], col(LockPlaceRow.namespace).in_(sorted(left | entered)))
    rows = (await session.exec(select(LockPlaceRow).where(or_(above, col(LockPlaceRow.table_uuid) == table_uuid)))).all()
    if any(row.state != "locked" for row in rows):
        raise ConcurrentModificationError("a lock is being placed or lifted where the table is or is to go; retry shortly")
    entering = {row.of.definition for row in rows if row.namespace in entered}
    staying = entering | {row.of.definition for row in rows if row.table_uuid is not None}
    crossing = Crossing(left=frozenset(row.of.definition for row in rows if row.namespace in left) - staying, entered=frozenset(entering))
    if not (crossing.left <= judged.left and crossing.entered <= judged.entered):
        raise MoveCrossesLocksError(crossing)


async def names_in_warehouse(session: AsyncSession, warehouse: str) -> list[str]:
    """The names of the locks that lie somewhere in the warehouse."""
    return sorted({one.lock for one in await _lying(session, col(LockPlaceRow.warehouse) == warehouse)})


async def names_in_or_left_in(session: AsyncSession, warehouse: str, *, project: str, bucket: str) -> list[str]:
    """The names of the locks that lie in the warehouse or on files in its `bucket`, whichever warehouse had those files.

    Only the locks of `project`, the warehouse's own, are named: who may delete the warehouse may not see another's.
    """
    in_bucket = or_(col(LockPlaceRow.location) == bucket, beneath(col(LockPlaceRow.location), bucket))
    lying = or_(and_(col(LockPlaceRow.warehouse) == warehouse, col(LockPlaceRow.location).is_(None)), in_bucket)
    of_it = and_(col(LabelDefinitionRow.id) == col(LockPlaceRow.definition), col(LabelDefinitionRow.project) == project)
    found = await session.exec(select(LabelDefinitionRow.name).select_from(LockPlaceRow).outerjoin(LabelDefinitionRow, of_it).where(lying).distinct())
    return sorted(name or _OF_ANOTHER_PROJECT for name in found.all())


async def names_of_project_lying(session: AsyncSession, project: str) -> list[str]:
    """The names of the project's locks that lie somewhere, in any project."""
    return sorted({one.lock for one in await _lying(session, col(LockPlaceRow.project) == project)})


class Stopped(BaseModel):
    """The rows whose step to OpenFGA is owed."""

    model_config = ConfigDict(frozen=True)

    places: list[uuid.UUID]
    holders: list[uuid.UUID]


async def stopped(session: AsyncSession, *, older_than: timedelta, limit: int) -> Stopped:
    """The rows that have owed their step for longer than `older_than`, the oldest first, at most `limit` of each kind."""
    before = func.clock_timestamp() - older_than
    settled_place: PlaceState = "locked"
    places = select(LockPlaceRow.id).where(col(LockPlaceRow.state) != settled_place, col(LockPlaceRow.changed_at) <= before)
    left = select(LockHolderRow.id).where(
        col(LockHolderRow.state) != "held", or_(col(LockHolderRow.changed_at) <= before, col(LockHolderRow.changed_by) == THE_CLOCK)
    )
    return Stopped(
        places=list((await session.exec(places.order_by(col(LockPlaceRow.changed_at)).limit(limit))).all()),
        holders=list((await session.exec(left.order_by(col(LockHolderRow.changed_at)).limit(limit))).all()),
    )


class Measured(BaseModel):
    """How much of the estate's locks waits for somebody."""

    model_config = ConfigDict(frozen=True)

    #: The projects in which a lock lies that could miss a clone are among them.
    steps_owed: int
    unmanaged_projects: int
    waiting_projects: int


async def measure(session: AsyncSession, *, older_than: timedelta) -> Measured:
    """Count the steps owed for longer than `older_than`, the projects in which a lock lies and that have no manager, and those waiting for locks.

    A project in which a lock lies beside a chain of clones it cannot follow counts as a step: a clone there stands open.

    How long a step has been owed is not known: `keep_owed` moves `changed_at`.
    """
    before = func.clock_timestamp() - older_than
    settled_place: PlaceState = "locked"
    places = select(func.count()).where(col(LockPlaceRow.state) != settled_place, col(LockPlaceRow.changed_at) <= before)
    left = select(func.count()).where(col(LockHolderRow.state) != "held", col(LockHolderRow.changed_at) <= before)
    out_of_reach = await source_edges.tables_out_of_reach(session, await source_edges.projects_with_a_lock(session))
    steps_owed = (await session.exec(places)).one() + (await session.exec(left)).one() + len(out_of_reach)
    waiting = (await session.exec(select(func.count()).where(col(ProjectRow.gate_shut).is_(True)))).one()
    return Measured(steps_owed=steps_owed, unmanaged_projects=len(await _unmanaged(session)), waiting_projects=waiting)


async def keep_owed(session: AsyncSession, of: type[LockPlaceRow | LockHolderRow], row_id: uuid.UUID, *, older_than: timedelta) -> None:
    """Leave the step a row owes for the next tick, behind the others, so that it does not keep them waiting.

    A row that a request changed meanwhile stays as it is.
    """
    before = func.clock_timestamp() - older_than
    still_owed = col(of.state).not_in(("locked", "held"))
    await session.exec(update(of).where(col(of.id) == row_id, still_owed, col(of.changed_at) <= before).values(changed_at=before))

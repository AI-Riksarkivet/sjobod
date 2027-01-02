"""The locks that reach a table from another: from an input of a write to its target, and from what a clone reads to the clone.

The rows say where a lock lies. A lock reaches a table from its own place, from a namespace above it, and from each table whose
files it reads.
"""

import uuid
from collections.abc import Collection, Iterable
from typing import cast

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Text, Uuid, and_, exists, false, func, literal, null, or_, true, union_all
from sqlalchemy import select as core_select
from sqlmodel import col
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.rows import LabelDefinitionRow, LockPlaceRow, PlaceState
from catalog.services import source_edges
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records.base_registry import BaseEntryRow, BaseRole
from lakehouse.records.governed_objects import GovernedObjectRow


__all__ = ["LockedInput", "NamedLock", "on_inputs", "on_sources"]


class NamedLock(BaseModel):
    """A lock, by its definition, with the name and the project it has now."""

    model_config = ConfigDict(frozen=True)

    definition: uuid.UUID
    name: str
    project: str


class LockedInput(BaseModel):
    """What the rows say of the locks on one input."""

    model_config = ConfigDict(frozen=True)

    #: Whether any lock lies on it, above it or on what it reads.
    recorded: bool
    #: Those of them that the target is not under.
    lacking: frozenset[NamedLock]


class _Place(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    lock: NamedLock
    state: PlaceState


class _Reached(BaseModel):
    """One table, and the places on it and above it."""

    is_target: bool
    is_clone: bool
    places: set[_Place] = Field(default_factory=set)


async def on_inputs(session: AsyncSession, inputs: Collection[uuid.UUID], *, name: str, target: uuid.UUID | None) -> dict[uuid.UUID, LockedInput]:
    """What lies on each of `inputs`, and what of it the table `target` is not under, which was found at `name`.

    Where `target` is `None` no table was found there, and only what lies above the name counts.

    A lock that is being laid or lifted counts on an input and not on the target, unless one place covers both. An input that has
    ended is left out of the answer. One statement, and where the target or an input is a clone those of `recorded_sources` and
    one more, however many of them are clones.
    """
    reached = await _reached(session, inputs, name_of_target=name, target=target)
    clones = [table for table, one in reached.items() if table is not None and one.is_clone]
    read = await source_edges.recorded_sources(session, clones) if clones else {}
    behind = await _reached(session, set().union(*read.values()), name_of_target=name, target=target) if read else {}

    def lying_over(tables: Iterable[uuid.UUID | None]) -> set[_Place]:
        over: set[_Place] = set()
        for table in tables:
            over |= reached[table].places
            if table is not None:
                over |= {place for source in read.get(table, ()) if source in behind for place in behind[source].places}
        return over

    over_target = lying_over(table for table, one in reached.items() if one.is_target)
    standing = {place.lock.definition for place in over_target if place.state == "locked"}
    found: dict[uuid.UUID, LockedInput] = {}
    for table in set(inputs) & reached.keys():
        over = lying_over([table])
        lacking = frozenset(place.lock for place in over - over_target if place.lock.definition not in standing)
        found[table] = LockedInput(recorded=bool(over), lacking=lacking)
    return found


async def on_sources(session: AsyncSession, clone: uuid.UUID, *, name: str) -> set[tuple[NamedLock, PlaceState]]:
    """Each lock on or above a table that `clone`, found at `name`, reads at any distance.

    It runs the statements of `recorded_sources` and one more. The locks that a table handed on when it ended lie on the clone
    itself and are not among them.
    """
    sources = await source_edges.recorded_sources(session, [clone])
    reached = await _reached(session, sources[clone], name_of_target=name, target=None)
    return {(place.lock, place.state) for table, one in reached.items() if table is not None for place in one.places}


async def _reached(session: AsyncSession, tables: Collection[uuid.UUID], *, name_of_target: str, target: uuid.UUID | None) -> dict[uuid.UUID | None, _Reached]:
    """Each of `tables` that has not ended, the table `target` unless it is dropped, and under `None` the name it was found at."""
    row = GovernedObjectRow
    is_target = and_(col(row.object_uuid) == target, col(row.dropped_at).is_(None))
    reads = exists().where(col(BaseEntryRow.location) == col(row.claimed_path), col(BaseEntryRow.role) == BaseRole.DERIVED_FROM)
    # A table being registered has no base record yet, and `recorded_sources` knows what it reads.
    is_clone = or_(reads, func.coalesce(col(row.owed_step) == "register", false()))
    standing = core_select(
        col(row.object_uuid).label("table"),
        func.coalesce(col(row.name), col(row.dropped_as)).label("name"),
        func.coalesce(is_target, false()).label("is_target"),
        is_clone.label("is_clone"),
    ).where(col(row.released_at).is_(None), or_(col(row.object_uuid).in_(tables), is_target))
    asked = union_all(standing, core_select(null().cast(Uuid), literal(name_of_target, Text), true(), false())).subquery("asked")
    above = and_(
        col(LockPlaceRow.warehouse) == func.split_part(asked.c.name, CATALOG_DELIMITER, 1),
        func.starts_with(asked.c.name, col(LockPlaceRow.namespace).concat(CATALOG_DELIMITER)),
    )
    place, lock = LockPlaceRow, LabelDefinitionRow
    statement = (
        core_select(asked.c.table, asked.c.is_target, asked.c.is_clone, col(place.id), col(place.state), col(lock.id), col(lock.name), col(lock.project))
        .select_from(asked)
        .outerjoin(place, or_(col(place.table_uuid) == asked.c.table, above))
        .outerjoin(lock, col(lock.id) == col(place.definition))
    )
    found: dict[uuid.UUID | None, _Reached] = {}
    for table, targeted, clone, place_id, state, definition, name, project in (await (await session.connection()).execute(statement)).all():
        one = found.setdefault(table, _Reached(is_target=targeted, is_clone=clone))
        # The outer join answers no place where none lies, which the column's own type does not say.
        if cast("uuid.UUID | None", place_id) is not None:
            one.places.add(_Place(id=place_id, lock=NamedLock(definition=definition, name=name, project=project), state=state))
    return found

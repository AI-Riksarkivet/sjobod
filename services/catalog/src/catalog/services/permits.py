"""The permits people give machine accounts: how one is made, read, ended and, long after, deleted.

Every time is the database's, so replicas whose clocks differ agree on when a permit ends. A permit ends at most once, and
nothing here can undo an ending.
"""

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from typing import Final, Literal, cast

from pydantic import BaseModel, ConfigDict
from sqlalchemy import ColumnElement, Text, Uuid, and_, any_, exists, func, literal, or_, tuple_
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import col, delete, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.rows import PermitEnding, PermitKind, PermitObjectRow, PermitRow
from catalog.services import principals
from catalog.services.principal_profiles import hold_principal
from lakehouse.database import Database
from lakehouse.governed.asker import PermitRung
from lakehouse.records.project_records import ProjectRow
from lakehouse.records.warehouse_records import WarehouseRow


__all__ = [
    "KEPT",
    "LONGEST",
    "MOST_OBJECTS",
    "Covered",
    "Ended",
    "ListingKey",
    "NewPermit",
    "Permit",
    "PermitState",
    "Refusal",
    "end",
    "end_those_of",
    "expire",
    "givers_among",
    "make",
    "page",
    "presented",
    "read",
]

#: The longest a permit can last, and the most objects it can cover. The tables' CHECKs hold the same.
LONGEST: Final = timedelta(hours=24)
MOST_OBJECTS: Final = 20
#: The most permits one person has standing at one time, which is the most they can take of an account that others share.
MOST_OF_A_PERSON: Final = 1_000
#: The most permits that stand at one time for one account, which is the most one offboarding ends in its request.
MOST_OF_AN_ACCOUNT: Final = 10_000
#: How long after it was made a permit's row is deleted, which is at least 90 days after the permit ended.
KEPT: Final = timedelta(days=91)

#: Why a permit is not made, as the audit trail names it.
type Refusal = Literal["ends_in_the_past", "ends_too_late", "person_offboarded", "account_offboarded", "person_at_limit", "account_at_limit"]
#: `expired` is a permit that ran out; `ended` one that somebody ended before.
type PermitState = Literal["standing", "ended", "expired"]


class Covered(BaseModel):
    """One object of a permit, and what the permit lets its account do there."""

    model_config = ConfigDict(frozen=True)

    kind: PermitKind
    uuid: uuid.UUID
    #: The object's name when the permit was made.
    name: str
    rung: PermitRung
    #: The project the object is in; `None` once that project is deleted, also where another has taken its id.
    project: str | None = None


class NewPermit(BaseModel):
    """A permit as its person asks for it."""

    model_config = ConfigDict(frozen=True)

    person: str
    account: str
    ends_at: datetime
    objects: tuple[Covered, ...]


class Permit(NewPermit):
    """A permit as it is at `read_at`."""

    id: uuid.UUID
    made_at: datetime
    ended_at: datetime | None
    ended_by: str | None
    ended_how: PermitEnding | None
    read_at: datetime

    @property
    def state(self) -> PermitState:
        if self.ended_at is not None:
            return "ended"
        return "standing" if self.read_at < self.ends_at else "expired"


class Ended(BaseModel):
    """A permit that a call ended, as its ending is announced and audited."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    person: str
    account: str
    how: PermitEnding


class ListingKey(BaseModel):
    """The last permit of a page, for the next page to start after."""

    model_config = ConfigDict(frozen=True)

    made_at: datetime
    id: uuid.UUID


async def make(session: AsyncSession, asked: NewPermit) -> Permit | Refusal:
    """Write the permit, or say why it is not made, with nothing written.

    It holds both principals, as an offboarding does, so one that runs at the same time either is seen here or ends the
    permit this writes. Whether the person holds what the permit covers is the caller's to ask first.
    """
    # In one order, or two requests that hold each other's first principal would wait for each other.
    for principal in sorted((asked.person, asked.account)):
        await hold_principal(session, principal)
    if await principals.read_record(session, asked.person) is not None:
        return "person_offboarded"
    if await principals.read_record(session, asked.account) is not None:
        return "account_offboarded"
    now = (await session.exec(select(func.clock_timestamp()))).one()
    if asked.ends_at <= now:
        return "ends_in_the_past"
    if asked.ends_at - now > LONGEST:
        return "ends_too_late"
    if await _standing(session, col(PermitRow.person) == asked.person, at=now) >= MOST_OF_A_PERSON:
        return "person_at_limit"
    if await _standing(session, col(PermitRow.account) == asked.account, at=now) >= MOST_OF_AN_ACCOUNT:
        return "account_at_limit"
    row = PermitRow(id=uuid.uuid4(), person=asked.person, account=asked.account, made_at=now, ends_at=asked.ends_at)
    session.add(row)
    # The unit of work orders two tables by their relationships, and these have none.
    await session.flush()
    projects = await _projects_of(session, {covered.name.partition("$")[0] for covered in asked.objects})
    for position, covered in enumerate(asked.objects, start=1):
        project, created_at = projects.get(covered.name.partition("$")[0], (None, None))
        session.add(
            PermitObjectRow(
                permit=row.id,
                object_uuid=covered.uuid,
                position=position,
                kind=covered.kind,
                rung=covered.rung,
                name=covered.name,
                project=project,
                project_created_at=created_at,
            )
        )
    await session.flush()
    return (await _with_objects(session, [(row, now)]))[0]


async def _standing(session: AsyncSession, whose: ColumnElement[bool], *, at: datetime) -> int:
    """How many permits stand at `at`. `make` holds both principals when it asks, so no other request adds one meanwhile."""
    return (await session.exec(select(func.count()).select_from(PermitRow).where(whose, col(PermitRow.ended_at).is_(None), col(PermitRow.ends_at) > at))).one()


async def _projects_of(session: AsyncSession, warehouses: set[str]) -> dict[str, tuple[str, datetime]]:
    """The project of each warehouse, and when that project was created."""
    found = await session.exec(
        select(col(WarehouseRow.id), col(ProjectRow.id), col(ProjectRow.created_at))
        .join(ProjectRow, col(ProjectRow.id) == col(WarehouseRow.project))
        .where(col(WarehouseRow.id).in_(sorted(warehouses)))
    )
    return {warehouse: (project, created_at) for warehouse, project, created_at in found.all()}


async def _with_objects(session: AsyncSession, rows: Sequence[tuple[PermitRow, datetime]]) -> list[Permit]:
    """The permits of `rows`, each read at the time beside it, with their objects. One deleted since `rows` were read is left out."""
    found = await session.exec(
        select(PermitObjectRow, col(ProjectRow.id))
        .outerjoin(ProjectRow, and_(col(ProjectRow.id) == col(PermitObjectRow.project), col(ProjectRow.created_at) == col(PermitObjectRow.project_created_at)))
        .where(col(PermitObjectRow.permit).in_([row.id for row, _ in rows]))
        .order_by(col(PermitObjectRow.permit), col(PermitObjectRow.position))
    )
    covered: dict[uuid.UUID, list[Covered]] = {}
    for obj, project in found.all():
        covered.setdefault(obj.permit, []).append(Covered(kind=obj.kind, uuid=obj.object_uuid, name=obj.name, rung=obj.rung, project=project))
    return [Permit(**row.model_dump(), objects=tuple(covered[row.id]), read_at=now) for row, now in rows if row.id in covered]


async def read(session: AsyncSession, permit: uuid.UUID) -> Permit | None:
    """The permit, or `None` where there is none."""
    found = (await session.exec(select(PermitRow, func.clock_timestamp()).where(col(PermitRow.id) == permit))).all()
    return next(iter(await _with_objects(session, [(row, now) for row, now in found])), None)


async def presented(session: AsyncSession, permit: uuid.UUID, *, by: str) -> Permit | None:
    """The permit a request of the account `by` presents, or `None` where there is none.

    One statement whatever is found, so that its time tells nobody whether a permit of another account exists. Another
    account's permit is answered without its objects, and no object with its project.
    """
    objects = and_(col(PermitObjectRow.permit) == col(PermitRow.id), col(PermitRow.account) == by)
    found = await session.exec(
        select(PermitRow, func.clock_timestamp(), PermitObjectRow)
        .outerjoin(PermitObjectRow, objects)
        .where(col(PermitRow.id) == permit)
        .order_by(col(PermitObjectRow.position))
    )
    # The join answers no object where it matches none, which its types do not say.
    rows = cast("Sequence[tuple[PermitRow, datetime, PermitObjectRow | None]]", found.all())
    if not rows:
        return None
    row, now, _ = rows[0]
    covered = tuple(Covered(kind=obj.kind, uuid=obj.object_uuid, name=obj.name, rung=obj.rung) for _, _, obj in rows if obj is not None)
    return Permit(**row.model_dump(), objects=covered, read_at=now)


async def page(session: AsyncSession, *, person: str | None = None, project: str | None = None, after: ListingKey | None, limit: int) -> list[Permit]:
    """Up to `limit` permits after `after`, the latest made first: those of `person`, or that cover an object in `project`, where given."""
    wanted = select(PermitRow, func.clock_timestamp()).order_by(col(PermitRow.made_at).desc(), col(PermitRow.id).desc()).limit(limit)
    if person is not None:
        wanted = wanted.where(col(PermitRow.person) == person)
    if project is not None:
        wanted = wanted.where(
            exists()
            .where(col(PermitObjectRow.permit) == col(PermitRow.id))
            .where(col(PermitObjectRow.project) == project)
            .where(col(ProjectRow.id) == project, col(ProjectRow.created_at) == col(PermitObjectRow.project_created_at))
        )
    if after is not None:
        wanted = wanted.where(tuple_(col(PermitRow.made_at), col(PermitRow.id)) < tuple_(after.made_at, after.id))
    rows = [(row, now) for row, now in (await session.exec(wanted)).all()]
    return await _with_objects(session, rows) if rows else []


async def givers_among(session: AsyncSession, people: Collection[str], *, projects: Collection[str]) -> frozenset[str]:
    """Those of `people` who gave a permit that `page` lists for one of `projects`."""
    if not people or not projects:
        return frozenset()
    found = await session.exec(
        select(col(PermitRow.person))
        .distinct()
        .join(PermitObjectRow, col(PermitObjectRow.permit) == col(PermitRow.id))
        .join(ProjectRow, and_(col(ProjectRow.id) == col(PermitObjectRow.project), col(ProjectRow.created_at) == col(PermitObjectRow.project_created_at)))
        .where(col(PermitRow.person).in_(sorted(people)), col(ProjectRow.id) == any_(literal(sorted(projects), ARRAY(Text))))
    )
    return frozenset(found.all())


#: Whether a permit can still be ended.
_STANDS: Final = and_(col(PermitRow.ended_at).is_(None), col(PermitRow.ends_at) > func.clock_timestamp())
#: The time of an ending. The clock moves on between the two times a statement reads it, and may pass the permit's end.
_ENDED_NOW: Final = func.least(func.clock_timestamp(), col(PermitRow.ends_at))


async def _end_where(session: AsyncSession, which: ColumnElement[bool], *, by: str, how: PermitEnding) -> list[Ended]:
    ended = await session.exec(
        update(PermitRow)
        .where(which)
        .values(ended_at=_ENDED_NOW, ended_by=by, ended_how=how)
        .returning(col(PermitRow.id), col(PermitRow.person), col(PermitRow.account))
    )
    return [Ended(id=permit, person=person, account=account, how=how) for permit, person, account in ended.all()]


async def end(session: AsyncSession, permit: uuid.UUID, *, by: str, how: PermitEnding) -> Ended | None:
    """End the permit if it stands. `None` where this call did not end it."""
    return next(iter(await _end_where(session, and_(col(PermitRow.id) == permit, _STANDS), by=by, how=how)), None)


async def end_those_of(session: AsyncSession, principal: str, *, by: str) -> list[Ended]:
    """End every standing permit `principal` gave or was given, in the transaction that offboards it, and answer them.

    Call it once `principals.record_deletion` holds the principal, so that no permit of it is made after this looked.
    """
    # Stable within the statement, which `clock_timestamp` is not, so the indexes leave out the permits that ran out.
    given = and_(or_(col(PermitRow.person) == principal, col(PermitRow.account) == principal), col(PermitRow.ends_at) > func.statement_timestamp())
    # Locked in one order, since the person and the account of the same permits can be offboarded at the same time.
    ids = (await session.exec(select(col(PermitRow.id)).where(given, _STANDS).order_by(col(PermitRow.id)).with_for_update())).all()
    if not ids:
        return []
    # The ids as one array, since Postgres takes at most 65,535 parameters in a statement.
    return await _end_where(session, col(PermitRow.id) == any_(literal(list(ids), ARRAY(Uuid))), by=by, how="offboarding")


async def expire(database: Database, *, limit: int) -> int:
    """Delete at most `limit` permits made longer than `KEPT` ago, with their objects, and answer how many."""
    # Stable within the statement, which `clock_timestamp` is not, so the index on `made_at` bounds the scan.
    oldest = func.statement_timestamp() - KEPT
    due = select(col(PermitRow.id)).where(col(PermitRow.made_at) < oldest).order_by(col(PermitRow.made_at)).limit(limit).with_for_update(skip_locked=True)
    async with database.filing() as session:
        gone = await session.exec(delete(PermitRow).where(col(PermitRow.id).in_(due)).returning(col(PermitRow.id)))
        return len(gone.all())

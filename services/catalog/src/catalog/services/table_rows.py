"""A table's row: the claim it holds on its location, and the step a change of its name owes (ADR 0230 §1, §2).

No table's location or data directory may equal, contain or lie beneath another table's. A change of a name is marked on
the row before the first `__manifest` call and settled after the last. While a step is owed no other step starts on the
table, and one its request abandons is settled by the `catalog-owed-steps` timer.
"""

import hashlib
import uuid as uuids
from collections.abc import Collection, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal

from lance_namespace import ConcurrentModificationError
from sqlalchemy import ColumnElement, Uuid, and_, any_, delete, func, literal, not_, or_, text, true, update
from sqlalchemy import select as core_select
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, insert
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.services import ended_sources, source_edges
from catalog.services.row_locks import waiting_at_most
from lakehouse.records.governed_objects import GovernedObjectRow as Row
from lakehouse.records.governed_objects import hold_standing
from lakehouse.records.table_rows import ENTERED, DataDirectoryRow, TableRow, beneath, claimed_path, overlapping, prefixes, table_row


__all__ = [
    "LocationHeldError",
    "add_directories",
    "add_free_directories",
    "claim",
    "end",
    "hand_over",
    "hold_as_read",
    "hold_off_claims",
    "hold_unidentified",
    "left_owed",
    "mark",
    "only_protected",
    "owed_detail",
    "postpone",
    "record",
    "remove_directories",
    "renames_left_beneath",
    "renaming_beneath",
    "renew",
    "settle",
    "settled_beneath",
    "standing_beneath",
    "staying_among",
    "take_declared",
    "take_over",
    "withdraw",
]

#: Keeps the claim's lock keys apart from the other advisory locks taken on this database.
_LOCK_DOMAIN: Final = b"sjobod.location-claim\x00"
#: Takes the locks in key order: Postgres evaluates a volatile select list after the sort of its ORDER BY.
_TAKE_LOCKS: Final = text(
    "SELECT CASE WHEN exclusive THEN pg_advisory_xact_lock(key) ELSE pg_advisory_xact_lock_shared(key) END"
    " FROM unnest(CAST(:keys AS bigint[]), CAST(:exclusive AS boolean[])) AS held(key, exclusive) ORDER BY key"
)

type ClaimingStep = Literal["create", "register"]
type NameStep = Literal["rename", "deregister"]
#: The start given to a step its request hands over, so that its lease has already passed.
_LEASE_PASSED: Final = datetime(1970, 1, 1, tzinfo=UTC)
#: The steps of a live table's name. Those of the trash belong to `catalog.services.trashing`.
NAME_STEPS: Final[tuple[ClaimingStep | NameStep, ...]] = ("create", "register", "rename", "deregister")
#: The key in a create's detail that says its request is dropping the name it declared, because the first write failed.
WITHDRAWING: Final = "withdrawing"


class LocationHeldError(Exception):
    """Another table holds the location, a location containing it, or one beneath it."""

    def __init__(self, path: str, holder: str) -> None:
        super().__init__(f"location {path!r} overlaps the location of table {holder!r}")
        self.path = path
        self.holder = holder


def _lock_key(prefix: str) -> int:
    # Every replica must compute the same key: `hash` is salted per process, and Postgres does not promise that `hashtext`
    # is stable across major versions.
    return int.from_bytes(hashlib.blake2b(_LOCK_DOMAIN + prefix.encode(), digest_size=8).digest(), "big", signed=True)


async def _hold_prefixes(session: AsyncSession, paths: Iterable[str]) -> None:
    """Lock every prefix of `paths` until the transaction ends: exclusively each of `paths`, shared each prefix above one.

    Two overlapping claims meet on the shorter path's key, which one of them holds exclusively, so they wait for each
    other. Claims that do not overlap share only their ancestors' keys and do not wait. Every replica takes the keys of
    one call in one order, which keeps two claims from deadlocking as long as a transaction locks all its paths in a
    single call.

    Raises:
        ConcurrentModificationError: Another claim held one past the wait.
    """
    claimed = set(paths)
    exclusive = {_lock_key(each) for each in claimed}
    keys = sorted(exclusive | {_lock_key(prefix) for each in claimed for prefix in prefixes(each)})
    connection = await session.connection()
    await connection.execute(_TAKE_LOCKS, {"keys": keys, "exclusive": [key in exclusive for key in keys]})


async def hold_off_claims(session: AsyncSession, locations: Collection[str]) -> None:
    """Let no claim take one of `locations`, or a place that contains one, until the transaction ends.

    A later statement sees the rows of the claims it waited for. Call it once in a transaction that claims nothing itself, or
    two could wait for each other.

    Raises:
        ConcurrentModificationError: A claim held one past the wait.
    """
    keys = sorted({_lock_key(prefix) for each in locations for prefix in prefixes(claimed_path(each))})
    async with waiting_at_most(session, what="a location that a claim is taking"):
        await (await session.connection()).execute(_TAKE_LOCKS, {"keys": keys, "exclusive": [False] * len(keys)})


async def _overlapping_holder(session: AsyncSession, path: str, *, besides: uuids.UUID) -> str | None:
    """The name of a table other than `besides` whose location or data directory overlaps `path`, or `None`.

    Call it once the locks are held, in a statement of its own: at READ COMMITTED that statement's snapshot is taken after
    the wait, so it sees the claim it waited for.
    """
    by_location = core_select(col(Row.name)).where(overlapping(col(Row.claimed_path), path), col(Row.object_uuid) != besides)
    by_directory = (
        core_select(col(Row.name))
        .join(DataDirectoryRow, col(DataDirectoryRow.object_uuid) == col(Row.object_uuid))
        .where(overlapping(col(DataDirectoryRow.path), path), col(Row.object_uuid) != besides)
    )
    connection = await session.connection()
    return (await connection.execute(by_location.union_all(by_directory).limit(1))).scalar()


async def _require_none_overlaps(session: AsyncSession, paths: Iterable[str], *, besides: uuids.UUID) -> None:
    """Refuse the first of `paths` that overlaps what a table other than `besides` holds. Call it once the locks are held.

    Raises:
        LocationHeldError: Another table holds one.
    """
    for path in paths:
        if (holder := await _overlapping_holder(session, path, besides=besides)) is not None:
            raise LocationHeldError(path, holder)


async def claim(
    session: AsyncSession,
    location: str,
    *,
    table_uuid: str,
    name: str,
    laid_out: bool,
    step: ClaimingStep,
    by: str,
    directories: Collection[str] = (),
) -> TableRow:
    """Create the row of the new table `table_uuid`, holding `location` and `directories` and owing `step` to request `by`.

    Raises:
        LocationHeldError: `location` or one of `directories` overlaps what another table holds.
        ConcurrentModificationError: Another claim held an overlapping lock past the wait.
    """
    key = uuids.UUID(table_uuid)
    path = claimed_path(location)
    held_paths = [path, *sorted({claimed_path(directory) for directory in directories} - {path})]
    async with waiting_at_most(session, what=f"the location {path!r}"):
        await _hold_prefixes(session, held_paths)
        await _require_none_overlaps(session, held_paths, besides=key)
        inserted = (
            insert(Row)
            .values(
                object_uuid=key,
                kind="table",
                claimed_path=path,
                name=name,
                catalog_laid_out=laid_out,
                owed_step=step,
                owed_by=by,
                owed_since=func.clock_timestamp(),
            )
            .returning(Row)
        )
        row = (await session.exec(inserted)).scalars().one()
        if held_paths[1:]:
            await session.exec(insert(DataDirectoryRow).values([{"path": each, "object_uuid": key} for each in held_paths[1:]]))
    return table_row(row)


async def hold_unidentified(session: AsyncSession, location: str, *, table_uuid: str, name: str, by: str) -> TableRow | None:
    """Hold `location` under a new row while request `by` ends what is recorded of a table there that has no row.

    `None` when a row holds that path already. A location that only overlaps another table's is accepted, since the row
    gives no right to delete the bytes there.

    Raises:
        ConcurrentModificationError: Another claim held an overlapping lock past the wait.
    """
    path = claimed_path(location)
    async with waiting_at_most(session, what=f"the location {path!r}"):
        await _hold_prefixes(session, [path])
        inserted = (
            insert(Row)
            .values(
                object_uuid=uuids.UUID(table_uuid),
                kind="table",
                claimed_path=path,
                name=name,
                catalog_laid_out=False,
                owed_step="deregister",
                owed_by=by,
                owed_since=func.clock_timestamp(),
            )
            .on_conflict_do_nothing(index_elements=[col(Row.claimed_path)])
            .returning(Row)
        )
        row = (await session.exec(inserted)).scalars().first()
    return table_row(row) if row is not None else None


async def add_directories(session: AsyncSession, table_uuid: str, directories: Collection[str]) -> None:
    """Claim more data `directories` for the existing table `table_uuid`; one it holds already is left as it is.

    Raises:
        LocationHeldError: One overlaps what another table holds.
        ConcurrentModificationError: Another claim held an overlapping lock past the wait, or the table is gone.
    """
    key = uuids.UUID(table_uuid)
    paths = sorted({claimed_path(directory) for directory in directories})
    if not paths:
        return
    async with waiting_at_most(session, what=f"the data directory {paths[0]!r}"):
        await _hold_prefixes(session, paths)
        await _require_none_overlaps(session, paths, besides=key)
        await _add_locked(session, key, paths)


async def add_free_directories(session: AsyncSession, table_uuid: str, directories: Collection[str]) -> set[str]:
    """Claim for the existing table `table_uuid` each of `directories` that nothing another table holds overlaps.

    Returns the decoded paths of those, one it held already among them. The locks of all of `directories` are kept until
    the transaction ends.

    Raises:
        ConcurrentModificationError: Another claim held an overlapping lock past the wait, or the table is gone.
    """
    key = uuids.UUID(table_uuid)
    paths = sorted({claimed_path(directory) for directory in directories})
    async with waiting_at_most(session, what=f"a data directory of the table {table_uuid}"):
        await _hold_prefixes(session, paths)
        free = [path for path in paths if await _overlapping_holder(session, path, besides=key) is None]
        await _add_locked(session, key, free)
    return set(free)


async def _add_locked(session: AsyncSession, key: uuids.UUID, paths: list[str]) -> None:
    """Claim `paths`, whose locks are held and which no other table holds, for the table `key`.

    Raises:
        ConcurrentModificationError: The table is gone.
    """
    if not await hold_standing(session, key):
        raise ConcurrentModificationError(f"the table {key} was removed while a data directory was claimed for it; describe the table and retry")
    if paths:
        await session.exec(insert(DataDirectoryRow).values([{"path": each, "object_uuid": key} for each in paths]).on_conflict_do_nothing())


async def remove_directories(session: AsyncSession, table_uuid: str, directories: Collection[str]) -> None:
    """Give up the claims of the table `table_uuid` on `directories`; one another table holds is left alone."""
    paths = sorted({claimed_path(directory) for directory in directories})
    if paths:
        owned = and_(col(DataDirectoryRow.object_uuid) == uuids.UUID(table_uuid), col(DataDirectoryRow.path).in_(paths))
        await session.exec(delete(DataDirectoryRow).where(owned))


async def take_declared(session: AsyncSession, *, table_uuid: str, by: str) -> TableRow | None:
    """Owe the first write of the declared table `table_uuid` to the request `by`; `None` when it cannot be taken.

    A create another request owes is taken over. Both then write into the location, one write lands, and the other answers
    a conflict without ending the row. A create being withdrawn is not taken, because its request is dropping the name.
    """
    taken = (
        update(Row)
        .where(
            col(Row.object_uuid) == uuids.UUID(table_uuid),
            col(Row.dropped_at).is_(None),
            or_(col(Row.owed_step).is_(None), and_(col(Row.owed_step) == "create", not_(_withdrawing()))),
        )
        .values(owed_step="create", owed_by=by, owed_since=func.clock_timestamp())
        .returning(Row)
    )
    row = (await session.exec(taken)).scalars().first()
    return table_row(row) if row is not None else None


def _as_read(read: TableRow) -> ColumnElement[bool]:
    """The live row of `read`, still at its revision and owing nothing."""
    return and_(col(Row.object_uuid) == uuids.UUID(read.uuid), col(Row.revision) == read.revision, col(Row.owed_step).is_(None), col(Row.dropped_at).is_(None))


async def mark(session: AsyncSession, read: TableRow, *, step: NameStep, by: str, force: bool, detail: dict[str, Any] | None = None) -> TableRow | None:
    """Owe `step` on a live table to the request `by`, if its row is still at the revision of `read` and owes nothing.

    `None` when the row has changed since, or is protected and `force` is not set. `only_protected` tells the two apart.
    Protecting a table does not move its revision, so it must stay one statement with the protection in its condition: the
    database then decides whether the step or the protection comes first.
    """
    marked = (
        update(Row)
        .where(_as_read(read), true() if force else col(Row.protected).is_(False))
        .values(owed_step=step, owed_by=by, owed_since=func.clock_timestamp(), owed_detail=detail, revision=col(Row.revision) + 1)
        .returning(Row)
    )
    row = (await session.exec(marked)).scalars().first()
    return table_row(row) if row is not None else None


async def hold_as_read(session: AsyncSession, read: TableRow) -> bool:
    """Whether the table is live, owes nothing and has not changed since `read`.

    If so, its row stays locked until the transaction ends, so no step of its name and no drop of it begins before then.
    """
    held = await session.exec(select(col(Row.object_uuid)).where(_as_read(read)).with_for_update())
    return held.first() is not None


async def only_protected(session: AsyncSession, read: TableRow) -> bool:
    """Whether protection alone refused a `mark`: the row is as it was read, and protected."""
    armed = await session.exec(select(col(Row.object_uuid)).where(_as_read(read), col(Row.protected)))
    return armed.first() is not None


def _withdrawing() -> ColumnElement[bool]:
    """Whether the create a row owes is being withdrawn."""
    # The null check is needed because `NULL @> x` is NULL, whose negation would match no row.
    return and_(col(Row.owed_detail).is_not(None), col(Row.owed_detail).contains({WITHDRAWING: True}))


async def withdraw(session: AsyncSession, *, table_uuid: str, by: str) -> bool:
    """Mark the create the request `by` owes as being withdrawn and restart its lease; whether `by` still owed it.

    Call it before dropping the declared name. Once marked, no other create takes the step over, and the timer settles it
    by undoing the table.
    """
    done = await session.exec(
        update(Row)
        .where(_owed(table_uuid, step="create", by=by))
        .values(owed_detail={WITHDRAWING: True}, owed_since=func.clock_timestamp())
        .returning(col(Row.object_uuid))
    )
    return done.scalars().first() is not None


def _owed(table_uuid: str, *, step: str, by: str) -> ColumnElement[bool]:
    return and_(col(Row.object_uuid) == uuids.UUID(table_uuid), col(Row.owed_step) == step, col(Row.owed_by) == by)


async def settle(session: AsyncSession, *, table_uuid: str, step: str, by: str, name: str | None = None) -> bool:
    """Clear the `step` the request `by` owes, giving the table `name` when one is passed; whether `by` still owed it.

    A move to another namespace that is undone refuses each request that a clone of the table is still serving.
    """
    readers = await _readers_of_a_move(session, table_uuid, step=step, by=by) if name is None else []
    values: dict[str, Any] = {"owed_step": None, "owed_by": None, "owed_since": None, "owed_detail": None}
    if name is not None:
        values |= {"name": name, "revision": col(Row.revision) + 1}
    done = await session.exec(update(Row).where(_owed(table_uuid, step=step, by=by)).values(**values).returning(col(Row.object_uuid)))
    settled = done.scalars().first() is not None
    if settled:
        await _overtake(session, readers)
    return settled


async def _readers_of_a_move(session: AsyncSession, table_uuid: str, *, step: str, by: str) -> list[uuids.UUID]:
    """The clones that read the table, where the `step` the request `by` owes moves it to another namespace."""
    if step != "rename" or not (await owed_detail(session, table_uuid=table_uuid, step=step, by=by) or {}).get(ENTERED):
        return []
    return await source_edges.every_reader(session, table_uuid)


async def _overtake(session: AsyncSession, tables: Collection[uuids.UUID]) -> None:
    """Change the revision of each row, so that a request that read it before is refused.

    One that was authorized under the locks of a move could otherwise write once the move is no longer recorded.
    """
    if not tables:
        return
    rows = col(Row.object_uuid) == any_(literal(list(tables), ARRAY(Uuid)))
    await session.exec(select(Row.object_uuid).where(rows).order_by(col(Row.object_uuid)).with_for_update())
    await session.exec(update(Row).where(rows).values(revision=col(Row.revision) + 1))


async def record(session: AsyncSession, *, table_uuid: str, step: str, by: str, detail: dict[str, Any]) -> bool:
    """Add `detail` to what is kept with the `step` the request `by` owes, key by key; whether `by` still owed it."""
    added = func.coalesce(col(Row.owed_detail), literal({}, JSONB)).concat(literal(detail, JSONB))
    done = await session.exec(update(Row).where(_owed(table_uuid, step=step, by=by)).values(owed_detail=added).returning(col(Row.object_uuid)))
    return done.scalars().first() is not None


async def owed_detail(session: AsyncSession, *, table_uuid: str, step: str, by: str) -> dict[str, Any] | None:
    """The detail kept with the `step` the request `by` owes; `None` when there is none or `by` no longer owes it."""
    found = await session.exec(select(Row.owed_detail).where(_owed(table_uuid, step=step, by=by)))
    return found.first()


async def staying_among(session: AsyncSession, object_uuids: Collection[str]) -> set[str]:
    """Which of `object_uuids` are in the trash, or are tables with a row that owes no `deregister`, read in one query."""
    held = col(Row.object_uuid) == any_(literal([uuids.UUID(each) for each in object_uuids], ARRAY(Uuid)))
    staying = or_(col(Row.dropped_at).is_not(None), and_(col(Row.kind) == "table", col(Row.owed_step).is_distinct_from("deregister")))
    found = await session.exec(select(Row.object_uuid).where(held, staying))
    return {str(each) for each in found.all()}


async def standing_beneath(session: AsyncSession, canonical_id: str) -> list[TableRow]:
    """The tables beneath `canonical_id` that are not in the trash and owe no step, by name."""
    found = await session.exec(select(Row).where(_live_beneath(canonical_id), col(Row.owed_step).is_(None)).order_by(col(Row.name)))
    return [table_row(row) for row in found.all()]


async def settled_beneath(session: AsyncSession, path: str) -> list[TableRow]:
    """Every table located beneath the decoded path `path` that owes no step, dropped ones included."""
    found = await session.exec(select(Row).where(beneath(col(Row.claimed_path), path), col(Row.owed_step).is_(None)))
    return [table_row(row) for row in found.all()]


async def renames_left_beneath(session: AsyncSession, canonical_id: str, *, older_than: timedelta) -> list[tuple[TableRow, dict[str, Any] | None]]:
    """The tables beneath `canonical_id` that have owed a rename for longer than `older_than`, by name, with its detail."""
    left = and_(col(Row.owed_step) == "rename", col(Row.owed_since) < func.statement_timestamp() - older_than)
    found = await session.exec(select(Row).where(_live_beneath(canonical_id), left).order_by(col(Row.name)))
    return [(table_row(row), row.owed_detail) for row in found.all()]


async def renaming_beneath(session: AsyncSession, canonical_id: str, *, within: timedelta | None = None) -> str | None:
    """The name of a table beneath `canonical_id` that owes a rename, or `None`. Such a table may have no name in the index.

    With `within`, a rename owed for longer than that does not count.
    """
    owed = select(func.min(Row.name)).where(_live_beneath(canonical_id), col(Row.owed_step) == "rename")
    if within is not None:
        owed = owed.where(col(Row.owed_since) >= func.statement_timestamp() - within)
    return (await session.exec(owed)).one()


def _live_beneath(canonical_id: str) -> ColumnElement[bool]:
    # `%` is the character after `$`, so this is every name that begins with `<canonical_id>$`.
    named_in_it = and_(col(Row.name) >= f"{canonical_id}$", col(Row.name) < f"{canonical_id}%")
    return and_(col(Row.kind) == "table", col(Row.dropped_at).is_(None), named_in_it)


async def left_owed(session: AsyncSession, *, older_than: timedelta, limit: int) -> list[TableRow]:
    """At most `limit` tables whose name step has been owed for longer than `older_than`, the longest owed first."""
    stale = and_(col(Row.owed_step).in_(NAME_STEPS), col(Row.owed_since) < func.statement_timestamp() - older_than)
    found = await session.exec(select(Row).where(stale).order_by(col(Row.owed_since), col(Row.object_uuid)).limit(limit))
    return [table_row(row) for row in found.all()]


async def take_over(session: AsyncSession, row: TableRow, *, older_than: timedelta, by: str) -> TableRow | None:
    """Move the step `row` owes from its request to `by`, if the lease has passed and the step has not changed since.

    `None` when it could not be taken. Once it is, the request's own settle, record, withdrawal and end no longer land. The
    lease starts again, so no other tick takes the step meanwhile. If `by` cannot settle it, call `postpone`.
    """
    taken = await session.exec(
        update(Row)
        .where(
            _owed(row.uuid, step=str(row.owed_step), by=str(row.owed_by)),
            col(Row.owed_since) < func.statement_timestamp() - older_than,
        )
        .values(owed_by=by, owed_since=func.clock_timestamp())
        .returning(Row)
    )
    found = taken.scalars().first()
    return None if found is None else table_row(found)


async def postpone(session: AsyncSession, row: TableRow, *, older_than: timedelta) -> None:
    """Leave the step `row` owes for the next tick, behind the others, so it does not keep them waiting."""
    owed = _owed(row.uuid, step=str(row.owed_step), by=str(row.owed_by))
    await session.exec(update(Row).where(owed).values(owed_since=func.clock_timestamp() - older_than))


async def renew(session: AsyncSession, *, table_uuid: str, step: str, by: str) -> bool:
    """Restart the lease of the `step` the request `by` owes; whether `by` still owed it."""
    renewed = update(Row).where(_owed(table_uuid, step=step, by=by)).values(owed_since=func.clock_timestamp())
    done = await session.exec(renewed.returning(col(Row.object_uuid)))
    return done.scalars().first() is not None


async def hand_over(session: AsyncSession, *, table_uuid: str, step: str, by: str) -> None:
    """Let the timer settle the `step` the request `by` owes without waiting out the lease; `by` must act no further."""
    await session.exec(update(Row).where(_owed(table_uuid, step=step, by=by)).values(owed_since=_LEASE_PASSED))


async def end(session: AsyncSession, *, table_uuid: str, step: str, by: str) -> bool:
    """Delete the table's row and its claims, if the request `by` still owes `step` on it; whether it did.

    The locks that hold on the table get places on the clones that read it first, and on the files it leaves. A `create` that is
    undone leaves none.
    """
    readers = await _readers_of_a_move(session, table_uuid, step=step, by=by)
    ended = await ended_sources.end_table_row(session, table_uuid, files_stay=step != "create", owed=_owed(table_uuid, step=step, by=by))
    if ended:
        await _overtake(session, readers)
    return ended

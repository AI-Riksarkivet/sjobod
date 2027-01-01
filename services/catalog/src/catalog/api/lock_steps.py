"""The step a change of a lock owes to OpenFGA, taken by the request that asked for it or, where it stopped, by the timer.

A step acts on the state its row has now, which the row's lock keeps until the step ends. So a step can be taken again, and
of two at once the second finds the first one's end. The event is owed in the transaction that settles the row.
"""

import logging
import uuid
from contextlib import suppress
from datetime import timedelta
from functools import partial
from typing import Final, Literal

from lance_namespace import LanceNamespaceError
from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple
from pydantic import BaseModel, ConfigDict, SkipValidation
from sqlalchemy import Text, cast
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.api import lock_alarms
from catalog.api.dependencies import Resolver, app_wire, get_fga_client
from catalog.api.ticks import Tick
from catalog.core.identifiers import parse_identifier
from catalog.core.rows import HolderState, LockHolderRow, LockPlaceRow, PlaceState
from catalog.services import locks, principals, projects
from catalog.services.object_labels import label_object
from catalog.services.owed_control import CatalogControl, owe_control
from catalog.services.row_locks import waiting_at_most
from lakehouse.database import Database
from lakehouse.events.control_events import CatalogControlEvent
from lakehouse.governed import fga_ids, fga_writes
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.process.log_handler import said


log = logging.getLogger(__name__)

__all__ = ["LockStepsTick", "Settling", "end_lock", "settle_holder", "settle_place", "switch_on", "tell_that_it_ends", "tick"]

_ORIGIN: Final = "lock"
#: How long a step belongs to its request. With the timer's period, a stopped one is finished within a minute.
STOPPED_AFTER: Final = timedelta(seconds=30)
BATCH_LIMIT: Final = 200
#: OpenFGA takes at most 100 tuples in one write.
_ONE_WRITE: Final = 100


class Settling(BaseModel):
    """What a step is taken with."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    client: SkipValidation[OpenFgaClient]
    database: SkipValidation[Database]
    control: SkipValidation[CatalogControl]


async def switch_on(client: OpenFgaClient, project: str, definition: uuid.UUID, *, by: str) -> None:
    """Write what makes the lock refuse. Until it lies somewhere, it refuses nobody anything.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer.
    """
    await fga_writes.write_tuples(client, locks.switch_tuples(project, definition), actor=by, origin=_ORIGIN)  # noqa: TID251


async def end_lock(client: OpenFgaClient, definition: uuid.UUID, *, by: str) -> None:
    """Delete every tuple on a lock whose row is gone, and so its clearances.

    Raises:
        ServiceUnavailableError: OpenFGA did not answer. What is left gives nobody anything, since the lock lies nowhere.
    """
    await fga_writes.revoke_object_tuples(client, locks.lock_object(definition), actor=by, origin=_ORIGIN)  # noqa: TID251


async def tell_that_it_ends(control: CatalogControl, session: AsyncSession, definition: uuid.UUID, *, project: str, by: str) -> None:
    """Owe a `grant_revoked` for each principal a lock names, in the transaction that deletes the lock. Call it before the delete."""
    named = await locks.holders(session, project, definition=definition)
    # One on the way out was not announced yet, and may have left the estate.
    ended = [row for row in named if row.state != "removing" or await _is_told(session, row)]
    await control.leave_to_the_relay(session, (_grant_change(row, action="grant_revoked", by=by) for row in ended))


async def _is_told(session: AsyncSession, row: LockHolderRow) -> bool:
    """Whether a change of the holder is announced.

    The end of a clearance was announced with it. And a notifier has erased an offboarded person, so nothing may name them
    to it again.
    """
    return row.changed_by != locks.THE_CLOCK and await principals.read_record(session, row.principal) is None


def _grant_change(row: LockHolderRow, *, action: Literal["grant_added", "grant_revoked"], by: str) -> CatalogControlEvent:
    """What is announced when a lock lets the holder in, or no longer does."""
    tup = locks.holder_tuple(row)
    ends = {"ends_at": row.ends_at.isoformat()} if action == "grant_added" and row.ends_at is not None else {}
    return CatalogControlEvent(
        action=action,
        object_type="grant",
        object_id=tup.object,
        actor=fga_ids.user_object(by),
        extra={"relation": tup.relation, "subject": tup.user, "project": row.project} | ends,
    )


async def settle_holder(wiring: Settling, row_id: uuid.UUID) -> HolderState | None:
    """Take the step the holder's row owes. Answers the state it has then, or `None` where the row is gone.

    Raises:
        ServiceUnavailableError: OpenFGA or the database did not answer. The step stays owed.
        ConcurrentModificationError: Another step held the row past the wait.
    """
    async with wiring.database.writing() as session, waiting_at_most(session, what="the lock's holder"):
        project = (await session.exec(select(LockHolderRow.project).where(col(LockHolderRow.id) == row_id))).first()
        # Before the holder's row, as the project's delete takes them.
        stands = project is not None and await projects.hold_while_granted(session, project) is not None
        row = (await session.exec(select(LockHolderRow).where(col(LockHolderRow.id) == row_id).with_for_update())).first()
        if row is None or row.state == "held":
            return None if row is None else row.state
        added = row.state == "adding"
        if added and not stands:
            # The project's delete has revoked its tuples. One written now would hold on a later project of the same id.
            await session.delete(row)
            return None
        by, tup = row.changed_by, locks.holder_tuple(row)
        ends_at = None if row.ends_at is None else row.ends_at.isoformat()
        if added:
            await fga_writes.write_tuples(wiring.client, [tup], actor=by, origin=_ORIGIN)  # noqa: TID251
            row.state = "held"
            session.add(row)
        else:
            await fga_writes.delete_tuples(wiring.client, [tup], actor=by, origin=_ORIGIN)  # noqa: TID251
            await session.delete(row)
        owed = None
        if await _is_told(session, row):
            owed = await wiring.control.owe(session, _grant_change(row, action="grant_added" if added else "grant_revoked", by=by))
    if added and row.role == "manager" and row.managed_by is None:
        lock_alarms.manager_appointed(tup, by=by)
    await wiring.control.send(owed)
    audit(
        AuditAction.LOCK_CHANGE,
        AuditOutcome.SUCCESS,
        subject=by,
        resource=tup.object,
        change="add_holder" if added else "remove_holder",
        project=row.project,
        role=row.role,
        grantee=row.principal,
        ends_at=ends_at,
    )
    return "held" if added else None


async def is_placed(database: Database, resolver: Resolver, *, lock: str, obj: str) -> bool:
    """Whether a row of the lock accounts for its edge to `obj`, in whatever state the row is."""
    async with database.reading() as session:
        rows = (await session.exec(select(LockPlaceRow).where(cast(LockPlaceRow.definition, Text) == lock.partition(":")[2]))).all()
        trashed = {row.namespace: await locks.trashed_at(session, row.namespace) for row in rows if row.namespace is not None}
    for row in rows:
        leads_to: list[str] = []
        if row.namespace is not None:
            segments = parse_identifier(row.namespace)
            standing = await resolver.unless_bucket_missing(segments, resolver.namespace_uuid_now(segments), absent=None)
            leads_to = [*trashed[row.namespace], *([] if standing is None else [standing])]
        if obj in {edge.object for edge in locks.edges(row, namespaces=leads_to)}:
            return True
    return False


async def settle_place(wiring: Settling, resolver: Resolver, row_id: uuid.UUID) -> PlaceState | None:
    """Take the step the place's row owes. Answers the state it has then, or `None` where the row is gone.

    Raises:
        ServiceUnavailableError: OpenFGA, the database or the store did not answer. The step stays owed.
        ConcurrentModificationError: Another step held the row past the wait.
    """
    leads_to: list[str] = []
    async with wiring.database.reading() as session:
        namespace = (await session.exec(select(LockPlaceRow.namespace).where(col(LockPlaceRow.id) == row_id))).first()
        if namespace is not None:
            leads_to += await locks.trashed_at(session, namespace)
    if namespace is not None:
        # Outside the transaction, because it asks the store. So the trash is read on both sides of it: a drop marks the
        # namespace before it detaches it, and an undrop attaches it before it clears the mark, so one of the three finds it.
        segments = parse_identifier(namespace)
        standing = await resolver.unless_bucket_missing(segments, resolver.namespace_uuid_now(segments), absent=None)
        leads_to += [] if standing is None else [standing]
    async with wiring.database.writing() as session, waiting_at_most(session, what="the lock's place"):
        row = (await session.exec(select(LockPlaceRow).where(col(LockPlaceRow.id) == row_id).with_for_update())).first()
        if row is None or row.state == "locked":
            return None if row is None else row.state
        placed = row.state == "locking"
        by, lock = row.changed_by, locks.lock_object(row.definition)
        lying = await locks.at_row(session, row.id)
        if row.namespace is not None:
            leads_to += await locks.trashed_at(session, row.namespace)
        edges = locks.edges(row, namespaces=leads_to)
        if placed:
            # The switch goes with the first edges: an edge to a lock without it refuses nobody.
            await _write_in_turn(wiring.client, [*locks.switch_tuples(row.project, row.definition), *edges], by=by)
            row.state = "locked"
            session.add(row)
        else:
            await fga_writes.delete_tuples(wiring.client, edges, actor=by, origin=_ORIGIN)  # noqa: TID251
            await session.delete(row)
        owed = await owe_control(
            wiring.control,
            session,
            action="lock_placed" if placed else "lock_lifted",
            object_type="label",
            object_id=label_object(str(row.definition)),
            actor=fga_ids.user_object(by),
            extra={"project": row.project, "name": lying.lock, "kind": lying.kind, "place": lying.place},
        )
    await wiring.control.send(owed)
    audit(
        AuditAction.LOCK_CHANGE,
        AuditOutcome.SUCCESS,
        subject=by,
        resource=lock,
        change="place" if placed else "lift",
        project=row.project,
        lock=lying.lock,
        place=lying.place,
    )
    return "locked" if placed else None


async def _write_in_turn(client: OpenFgaClient, tuples: list[ClientTuple], *, by: str) -> None:
    for start in range(0, len(tuples), _ONE_WRITE):
        await fga_writes.write_tuples(client, tuples[start : start + _ONE_WRITE], actor=by, origin=_ORIGIN)  # noqa: TID251


class LockStepsTick(BaseModel):
    """How many owed steps one tick took, and how many it could not."""

    settled: int = 0
    failed: int = 0


async def tick(ctx: Tick) -> LockStepsTick:
    """Take the steps that stopped requests left, and end each clearance whose time is up. One that fails stays owed."""
    if (client := await get_fga_client(ctx.request)) is None:
        return LockStepsTick()
    database = app_wire(ctx.request, "database", Database)
    async with database.writing() as session:
        await locks.end_lapsed(session, limit=BATCH_LIMIT)
        left = await locks.stopped(session, older_than=STOPPED_AFTER, limit=BATCH_LIMIT)
    wiring = Settling(client=client, database=database, control=ctx.control)
    resolver = Resolver(ctx.request, ctx.settings)
    done = LockStepsTick()
    holders = ((LockHolderRow, row_id, partial(settle_holder, wiring, row_id)) for row_id in left.holders)
    places = ((LockPlaceRow, row_id, partial(settle_place, wiring, resolver, row_id)) for row_id in left.places)
    for of, row_id, take in (*holders, *places):
        try:
            await take()
        except Exception as exc:  # noqa: BLE001 — one step a tick cannot take must not stop the others; the next tick tries it again
            log.error("lock_step_not_settled", extra={"row": str(row_id), "error": said(exc)})
            done.failed += 1
            await _put_behind_the_others(database, of, row_id)
        else:
            log.warning("lock_step_settled", extra={"row": str(row_id)})
            done.settled += 1
    return done


async def _put_behind_the_others(database: Database, of: type[LockPlaceRow | LockHolderRow], row_id: uuid.UUID) -> None:
    """Let the next tick take the other steps first. Where the database refuses, the row keeps its turn."""
    with suppress(LanceNamespaceError):
        async with database.writing() as session:
            await locks.keep_owed(session, of, row_id, older_than=STOPPED_AFTER)

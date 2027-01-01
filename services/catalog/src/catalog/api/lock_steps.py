"""The step a change of a lock owes to OpenFGA, taken by the request that asked for it or, where it stopped, by the timer.

A step acts on the state its row has now, which the row's lock keeps until the step ends. So a step can be taken again, and
of two at once the second finds the first one's end. The event is owed in the transaction that settles the row.
"""

import logging
import uuid
from datetime import timedelta
from functools import partial
from typing import Final

from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple
from pydantic import BaseModel, ConfigDict, SkipValidation
from sqlmodel import col, select

from catalog.api.dependencies import Resolver, app_wire, get_fga_client
from catalog.api.ticks import Tick
from catalog.core.identifiers import parse_identifier
from catalog.core.rows import HolderState, LockHolderRow, LockPlaceRow, PlaceState
from catalog.services import locks, principals
from catalog.services.object_labels import label_object
from catalog.services.owed_control import CatalogControl, owe_control
from catalog.services.row_locks import waiting_at_most
from lakehouse.database import Database
from lakehouse.governed import fga_ids, fga_writes
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.process.log_handler import said


log = logging.getLogger(__name__)

__all__ = ["LockStepsTick", "Settling", "end_lock", "settle_holder", "settle_place", "switch_on", "tick"]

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


async def settle_holder(wiring: Settling, row_id: uuid.UUID) -> HolderState | None:
    """Take the step the holder's row owes. Answers the state it has then, or `None` where the row is gone.

    Raises:
        ServiceUnavailableError: OpenFGA or the database did not answer. The step stays owed.
        ConcurrentModificationError: Another step held the row past the wait.
    """
    async with wiring.database.writing() as session, waiting_at_most(session, what="the lock's holder"):
        row = (await session.exec(select(LockHolderRow).where(col(LockHolderRow.id) == row_id).with_for_update())).first()
        if row is None or row.state == "held":
            return None if row is None else row.state
        added = row.state == "adding"
        by, tup = row.changed_by, locks.holder_tuple(row)
        ends_at = None if row.ends_at is None else row.ends_at.isoformat()
        if added:
            await fga_writes.write_tuples(wiring.client, [tup], actor=by, origin=_ORIGIN)  # noqa: TID251
            row.state = "held"
            session.add(row)
        else:
            await fga_writes.delete_tuples(wiring.client, [tup], actor=by, origin=_ORIGIN)  # noqa: TID251
            await session.delete(row)
        # The end of a clearance was announced with it. And a notifier has erased an offboarded person by now, so nothing
        # may name them to it again.
        told = by != locks.THE_CLOCK and await principals.read_record(session, row.principal) is None
        owed = (
            await owe_control(
                wiring.control,
                session,
                action="grant_added" if added else "grant_revoked",
                object_type="grant",
                object_id=tup.object,
                actor=fga_ids.user_object(by),
                extra={"relation": tup.relation, "subject": tup.user, "project": row.project} | ({"ends_at": ends_at} if added and ends_at else {}),
            )
            if told
            else None
        )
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


async def settle_place(wiring: Settling, resolver: Resolver, row_id: uuid.UUID) -> PlaceState | None:
    """Take the step the place's row owes. Answers the state it has then, or `None` where the row is gone.

    Raises:
        ServiceUnavailableError: OpenFGA, the database or the store did not answer. The step stays owed.
        ConcurrentModificationError: Another step held the row past the wait.
    """
    async with wiring.database.reading() as session:
        namespace = (await session.exec(select(LockPlaceRow.namespace).where(col(LockPlaceRow.id) == row_id))).first()
    # Read before the transaction, because it asks the store.
    standing = None if namespace is None else await resolver.namespace_uuid_now(parse_identifier(namespace))
    async with wiring.database.writing() as session, waiting_at_most(session, what="the lock's place"):
        row = (await session.exec(select(LockPlaceRow).where(col(LockPlaceRow.id) == row_id).with_for_update())).first()
        if row is None or row.state == "locked":
            return None if row is None else row.state
        placed = row.state == "locking"
        by, lock = row.changed_by, locks.lock_object(row.definition)
        lying = await locks.at_row(session, row.id)
        edges = await locks.edges(session, row, standing=standing)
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
    for take in (*(partial(settle_holder, wiring, row) for row in left.holders), *(partial(settle_place, wiring, resolver, row) for row in left.places)):
        try:
            await take()
        except Exception as exc:  # noqa: BLE001 — one step a tick cannot take must not stop the others; the next tick tries it again
            log.error("lock_step_not_settled", extra={"row": str(take.args[-1]), "error": said(exc)})
            done.failed += 1
        else:
            log.warning("lock_step_settled", extra={"row": str(take.args[-1])})
            done.settled += 1
    return done

"""The step a change of a lock owes to OpenFGA, taken by the request that asked for it or, where it stopped, by the timer.

A step acts on the state its row has now, which the row's lock keeps until the step ends. So a step can be taken again, and
of two at once the second finds the first one's end. The event is owed in the transaction that settles the row.
"""

import logging
import uuid
from collections.abc import Sequence
from contextlib import suppress
from datetime import timedelta
from functools import partial
from typing import Final, Literal

from lance_namespace import ConcurrentModificationError, LanceNamespaceError
from openfga_sdk import OpenFgaClient
from openfga_sdk.client.models import ClientTuple
from pydantic import BaseModel, ConfigDict, SkipValidation
from sqlalchemy import Text, cast
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.api import gate_steps, lock_alarms
from catalog.api.dependencies import Resolver, app_wire, get_fga_client
from catalog.api.ticks import Tick
from catalog.core.identifiers import parse_identifier
from catalog.core.not_found import ProjectNotFoundError
from catalog.core.rows import HolderState, LabelDefinitionRow, LockHolderRow, LockPlaceRow, PlaceState
from catalog.services import events_owed, locks, principals, project_gates, projects, table_rows, warehouses
from catalog.services.object_labels import label_object
from catalog.services.owed_control import CatalogControl, owe_control
from catalog.services.row_locks import waiting_at_most
from catalog.services.tables.rename import RenameDetail
from lakehouse.database import Database
from lakehouse.events.control_events import CatalogControlEvent
from lakehouse.governed import fga_ids, fga_writes
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit
from lakehouse.governed.fga_writes import TupleOrigin
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.process.log_handler import said


log = logging.getLogger(__name__)

__all__ = [
    "LockStepsTick",
    "Settling",
    "delete_unplaced",
    "end_lock",
    "is_placed",
    "lay_on_arrival",
    "settle_holder",
    "settle_place",
    "switch_on",
    "tell_that_it_ends",
    "tick",
]

_ORIGIN: Final = "lock"
#: How long a step belongs to its request. With the timer's period, a stopped one is finished within a minute.
STOPPED_AFTER: Final = timedelta(seconds=30)
BATCH_LIMIT: Final = 200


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
        # Before anything else can fail: the change holds in OpenFGA now. A step that is taken again tells it twice.
        if added and row.role == "manager" and row.managed_by is None:
            lock_alarms.manager_appointed(tup, by=by)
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
        owed = None
        if await _is_told(session, row):
            owed = await wiring.control.owe(session, _grant_change(row, action="grant_added" if added else "grant_revoked", by=by))
    await wiring.control.send(owed)
    return "held" if added else None


async def lay_on_arrival(client: OpenFgaClient, database: Database, *, segments: Sequence[str], uuid: str, by: str) -> list[ClientTuple]:
    """Write the locks recorded at the namespace's name on `uuid`, before any relation lets somebody into it, and answer their edges.

    File a create first. A place recorded after this has read them then finds the filing when it settles, and a lift does too.

    Raises:
        ConcurrentModificationError: A lock is being lifted from there, or another step held its row past the wait.
        ServiceUnavailableError: OpenFGA or the database did not answer. An edge may be left on `uuid`.
    """
    async with database.reading() as session:
        if not await locks.lies_at(session, segments):
            return []
    async with database.writing() as session, waiting_at_most(session, what="the lock's place"):
        places = await locks.hold_places_at(session, segments)
        switches = [each for row in places for each in locks.switch_tuples(row.of.project, row.of.definition)]
        edges = [each for row in places for each in locks.edges(row, namespaces=[uuid])]
        await fga_writes.write_in_turn(client, [*switches, *edges], actor=by, origin=_ORIGIN)  # noqa: TID251
    return edges


async def is_placed(database: Database, resolver: Resolver, *, lock: str, obj: str) -> bool:
    """Whether a row of the lock accounts for its edge to `obj`, in whatever state the row is, or the lock is a project's gate."""
    async with database.reading() as session:
        if await project_gates.is_a_gate(session, lock):
            return True
        places = await _places(session, lock)
    return await _accounted(resolver, places, obj)


async def _places(session: AsyncSession, lock: str) -> list[tuple[LockPlaceRow, list[str]]]:
    """The rows of the lock's places, each with the uuids its name has in the trash or is about to have."""
    rows = (await session.exec(select(LockPlaceRow).where(cast(LockPlaceRow.definition, Text) == lock.partition(":")[2]))).all()
    return [(row, [] if row.namespace is None else await _not_standing(session, row.namespace)) for row in rows]


async def _not_standing(session: AsyncSession, namespace: str) -> list[str]:
    """The uuids of the namespaces that an undrop or an unfinished create may bring to the name."""
    return [*await locks.trashed_at(session, namespace), *await events_owed.namespaces_being_made(session, parse_identifier(namespace))]


async def _accounted(resolver: Resolver, places: list[tuple[LockPlaceRow, list[str]]], obj: str) -> bool:
    for row, leads_to in places:
        standing = None
        if row.namespace is not None:
            segments = parse_identifier(row.namespace)
            standing = await resolver.unless_bucket_missing(segments, resolver.namespace_uuid_now(segments), absent=None)
        if obj in {edge.object for edge in locks.edges(row, namespaces=leads_to if standing is None else [*leads_to, standing])}:
            return True
    return False


async def delete_unplaced(
    database: Database, client: OpenFgaClient, edges: list[ClientTuple], /, *, resolver: Resolver, actor: str, origin: TupleOrigin
) -> list[ClientTuple]:
    """Delete each `lock` edge while no lock of its project can be placed, raise its alarm, and return the ones that were there.

    A lock the database does not know belongs to no project, and no row can place it.

    Raises:
        ConcurrentModificationError: The lock was placed meanwhile, there or elsewhere, or another change of the project's
            locks outlasted the wait. That edge was not deleted.
        ServiceUnavailableError: OpenFGA or the database did not answer.
    """
    deleted: list[ClientTuple] = []
    for edge in edges:
        async with database.reading() as session:
            known = {row.id: row.warehouse for row, _ in await _places(session, edge.user)}
        for warehouse in set(known.values()):
            # Kept by the resolver, which would otherwise ask the database within the transaction below.
            await resolver.warehouse_root(warehouse)
        async with database.writing() as session, waiting_at_most(session, what=f"the locks that {edge.user} belongs to"):
            await _hold_the_project_of(session, edge.user)
            places = await _places(session, edge.user)
            if not {row.id for row, _ in places} <= known.keys() or await _accounted(resolver, places, edge.object):
                raise ConcurrentModificationError(f"{edge.user} was placed meanwhile; read its relation to {edge.object} again")
            gone = await fga_writes.delete_tuples(client, [edge], actor=actor, origin=origin)  # noqa: TID251
            for each in gone:
                # Here for the reason `settle_holder` gives, but a repeat would find nothing and tell of nothing.
                lock_alarms.raise_alarm("relation_changed", each, done="deleted at the tuple door")
            deleted += gone
    return deleted


async def _hold_the_project_of(session: AsyncSession, lock: str) -> None:
    of_it = select(LabelDefinitionRow.project).where(cast(LabelDefinitionRow.id, Text) == lock.partition(":")[2])
    if (project := (await session.exec(of_it)).first()) is not None:
        # One that is being deleted is held all the same, and takes no place.
        with suppress(ProjectNotFoundError):
            await locks.hold_project(session, project)


async def settle_place(wiring: Settling, resolver: Resolver | None, row_id: uuid.UUID) -> PlaceState | None:
    """Take the step the place's row owes. Answers the state it has then, or `None` where the row is gone.

    Without a `resolver` no standing namespace is looked for: only for a table, or a name whose namespace the caller ended.

    Raises:
        ServiceUnavailableError: OpenFGA, the database or the store did not answer. The step stays owed.
        ConcurrentModificationError: Another step held the row past the wait, or a table is being moved past the place. The
            step stays owed: a lock that is placed holds already, and one that is lifted holds still.
    """
    found = await _found_at(wiring, resolver, row_id)
    if found is None:
        return None
    warehouse, leads_to = found
    async with wiring.database.writing() as session, waiting_at_most(session, what="the lock's place"):
        # Waits for the moves that are judging the places now, and lets none begin meanwhile. One that begins later finds this
        # step owed and is refused. Before the place's row, as whatever ends a table or a warehouse takes the two.
        await warehouses.keep_out_changes(session, warehouse)
        row = (await session.exec(select(LockPlaceRow).where(col(LockPlaceRow.id) == row_id).with_for_update())).first()
        if row is None or row.state == "locked":
            return None if row is None else row.state
        placed = row.state == "locking"
        by, lock = row.changed_by, locks.lock_object(row.of.definition)
        lying = await locks.at_row(session, row.id)
        if row.namespace is not None:
            leads_to += await _not_standing(session, row.namespace)
        edges = locks.edges(row, namespaces=leads_to)
        moving = await _moved_past(session, row)
        if placed:
            # The switch goes with the first edges: an edge to a lock without it refuses nobody.
            tuples = [*locks.switch_tuples(row.of.project, row.of.definition), *edges]
            await fga_writes.write_in_turn(wiring.client, tuples, actor=by, origin=_ORIGIN)  # noqa: TID251
        if moving is not None:
            raise ConcurrentModificationError(f"table {moving} is being moved past the lock on {lying.place}; retry when it has been")
        if placed:
            row.state = "locked"
            session.add(row)
        else:
            await fga_writes.delete_tuples(wiring.client, edges, actor=by, origin=_ORIGIN)  # noqa: TID251
            await session.delete(row)
        # Here for the reason `settle_holder` gives.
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
        owed = await owe_control(
            wiring.control,
            session,
            action="lock_placed" if placed else "lock_lifted",
            object_type="label",
            object_id=label_object(str(row.definition)),
            actor=None if by == locks.THE_CLOCK else fga_ids.user_object(by),
            extra={"project": row.project, "name": lying.lock, "kind": lying.kind, "place": lying.place},
        )
    await wiring.control.send(owed)
    return "locked" if placed else None


async def _found_at(wiring: Settling, resolver: Resolver | None, row_id: uuid.UUID) -> tuple[str, list[str]] | None:
    """The place's warehouse, and the uuids of the namespaces that have its name, had it or may come to. `None` where the row is gone."""
    async with wiring.database.reading() as session:
        row = (await session.exec(select(LockPlaceRow).where(col(LockPlaceRow.id) == row_id))).first()
        if row is None:
            return None
        warehouse, namespace = row.warehouse, row.namespace
        if namespace is None:
            return warehouse, []
        not_standing = await _not_standing(session, namespace)
    if resolver is None:
        return warehouse, not_standing
    # Outside the transaction, because it asks the store. So the trash is read on both sides of it: a drop marks the
    # namespace before it detaches it, and an undrop attaches it before it clears the mark, so one of the three finds it.
    # A create is finished only once its namespace stands, so the creates are read before the store.
    segments = parse_identifier(namespace)
    standing = await resolver.unless_bucket_missing(segments, resolver.namespace_uuid_now(segments), absent=None)
    return warehouse, [*not_standing, *([] if standing is None else [standing])]


async def _moved_past(session: AsyncSession, row: LockPlaceRow) -> str | None:
    """A table whose move into or out of the place, or of itself where the lock lies on it, is not finished.

    Such a table inherits from its new namespace before it has its new name, so nobody can see which locks it is under.
    """
    for table, detail in await table_rows.renames_left_beneath(session, row.warehouse, older_than=timedelta()):
        move = RenameDetail.model_validate(detail)
        if move.entered is None:
            continue
        if row.namespace is None:
            crosses = table.uuid == str(row.table_uuid)
        else:
            beneath = f"{row.namespace}{CATALOG_DELIMITER}"
            crosses = table.name.startswith(beneath) != CATALOG_DELIMITER.join(move.destination).startswith(beneath)
        if crosses:
            return table.name
    return None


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
    # After the places and holders, which may have been the last that a project waits for.
    async with database.reading() as session:
        waiting = await project_gates.waiting(session)
    for project in waiting:
        try:
            with suppress(ProjectNotFoundError):
                await gate_steps.settle(client, database, project, by=locks.THE_CLOCK)
        except Exception as exc:  # noqa: BLE001 — as above; the gate stays as it is
            log.error("project_gate_not_settled", extra={"project": project, "error": said(exc)})
            done.failed += 1
    return done


async def _put_behind_the_others(database: Database, of: type[LockPlaceRow | LockHolderRow], row_id: uuid.UUID) -> None:
    """Let the next tick take the other steps first. Where the database refuses, the row keeps its turn."""
    with suppress(LanceNamespaceError):
        async with database.writing() as session:
            await locks.keep_owed(session, of, row_id, older_than=STOPPED_AFTER)

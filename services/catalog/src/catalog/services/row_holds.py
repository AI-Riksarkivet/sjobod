"""Holds the row of a project, a warehouse or a role while another store is changed for it.

A grant writes its tuple in OpenFGA, which no transaction of the catalog's database covers. So it keeps the rows of what it
names locked until the tuple is written. A delete updates or locks the row first, so it waits for that grant and then revokes
its tuple, and a grant that finds the row marked or gone is refused. A revoke needs no hold.

`DeleteRun` is the one attempt that may run an object's delete. It renews its lease before each step that changes another
store.
"""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Final, Literal

from lance_namespace import ConcurrentModificationError, InvalidInputError
from openfga_sdk import OpenFgaClient
from pydantic import BaseModel, ConfigDict, PrivateAttr, SkipValidation
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.identifiers import is_spelled_as_a_uuid
from catalog.core.not_found import ProjectNotFoundError, RoleNotFoundError, WarehouseNotFoundError
from catalog.services import projects, roles, warehouses
from catalog.services.row_locks import waiting_at_most
from lakehouse.database import Database
from lakehouse.governed import fga_reads, fga_writes
from lakehouse.process.log_handler import said


log = logging.getLogger(__name__)

#: The kinds whose delete runs in attempts, one at a time.
type HeldKind = Literal["project", "warehouse"]
type RowKind = HeldKind | Literal["role"]


class HeldRow(BaseModel):
    """The row a grant holds until its tuple is written."""

    model_config = ConfigDict(frozen=True)

    kind: RowKind
    id: str


class GrantedTuple(BaseModel):
    """The tuple a grant writes, and who writes it."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    client: SkipValidation[OpenFgaClient]
    tuple: fga_writes.ClientTuple
    actor: str

    async def held(self) -> bool:
        """Whether the store holds the tuple with no time limit, so that writing it would change nothing.

        Raises:
            ServiceUnavailableError: OpenFGA did not answer.
        """
        return any(found.condition is None for found in await self._found())

    async def standing(self) -> bool:
        """Whether the store holds the tuple, with a time limit or without.

        Raises:
            ServiceUnavailableError: OpenFGA did not answer.
        """
        return bool(await self._found())

    async def _found(self) -> list[fga_reads.StoredTuple]:
        found, _ = await fga_reads.read_tuples(self.client, user=self.tuple.user, relation=self.tuple.relation, obj=self.tuple.object, page_size=1)
        return found

    async def take_back(self) -> None:
        """Delete the tuple after the hold on its object was lost.

        Raises:
            ServiceUnavailableError: OpenFGA did not answer.
        """
        await fga_writes.delete_tuples(self.client, [self.tuple], actor=self.actor, origin="grant_taken_back")  # noqa: TID251


class _Rows(BaseModel):
    """What a grant asks of the rows of one kind of object."""

    model_config = ConfigDict(frozen=True)

    #: Locks the row and answers when the object was created, or `None` where it is gone or being deleted.
    hold_while_granted: Callable[[AsyncSession, str], Awaitable[datetime | None]]
    #: The same answer without the lock.
    standing_since: Callable[[AsyncSession, str], Awaitable[datetime | None]]
    #: Whether the row exists, also while the object is being deleted.
    stands: Callable[[AsyncSession, str], Awaitable[bool]]
    absent: type[Exception]


_ROWS: Final[frozendict[RowKind, _Rows]] = frozendict(
    {
        "project": _Rows(
            hold_while_granted=projects.hold_while_granted, standing_since=projects.standing_since, stands=projects.stands, absent=ProjectNotFoundError
        ),
        "warehouse": _Rows(
            hold_while_granted=warehouses.hold_while_granted,
            standing_since=warehouses.standing_since,
            stands=warehouses.stands,
            absent=WarehouseNotFoundError,
        ),
        "role": _Rows(hold_while_granted=roles.hold_while_granted, standing_since=roles.standing_since, stands=roles.stands, absent=RoleNotFoundError),
    }
)


class _Registry(BaseModel):
    """What a delete's attempts ask of the rows of one kind of object."""

    model_config = ConfigDict(frozen=True)

    renew_its_delete: Callable[[AsyncSession, str, str], Awaitable[bool]]
    stop_running_its_delete: Callable[[AsyncSession, str, str], Awaitable[None]]
    #: Ends the lease and removes the mark too. `None` where a failed delete always keeps its mark.
    take_back_its_delete: Callable[[AsyncSession, str, str], Awaitable[None]] | None = None


_REGISTRIES: Final[frozendict[HeldKind, _Registry]] = frozendict(
    {
        "project": _Registry(renew_its_delete=projects.renew_its_delete, stop_running_its_delete=projects.stop_running_its_delete),
        "warehouse": _Registry(
            renew_its_delete=warehouses.renew_its_delete,
            stop_running_its_delete=warehouses.stop_running_its_delete,
            take_back_its_delete=warehouses.take_back_its_delete,
        ),
    }
)


class AttemptTakenOverError(ConcurrentModificationError):
    """Another attempt took over the delete, or finished it. This one must change nothing more."""


@asynccontextmanager
async def standing_while_granted(database: Database, granted: GrantedTuple, *, on: HeldRow | None = None) -> AsyncGenerator[None]:
    """Hold the rows a grant names for the block that writes its tuple: each role's in the tuple, and `on`.

    The lock can be lost with its connection before the tuple is written. The grant is then kept if the same objects still
    exist and none is being deleted. Otherwise it fails and the tuple is deleted again, unless the store already held it
    before this grant. Two cases are not repaired: an identical grant made in between is deleted too, and a time-limited
    grant that this one replaced is not restored.

    Args:
        database: The catalog's database.
        granted: The tuple the block writes.
        on: The project or warehouse the grant is on. `None` where it is on something without a row to hold.

    Raises:
        ProjectNotFoundError: There is no such project. Nothing was granted.
        WarehouseNotFoundError: There is no such warehouse. Nothing was granted.
        RoleNotFoundError: The grant is on a role that does not exist. Nothing was granted.
        InvalidInputError: The grant is to a role that does not exist. Nothing was granted.
        ConcurrentModificationError: The object, or a role the grant names, is being deleted. Nothing was granted.
        ServiceUnavailableError: OpenFGA did not answer. Nothing was granted.
    """
    rows = [*([on] if on is not None else []), *_roles_in(granted.tuple)]
    if not rows:
        yield
        return
    since: dict[HeldRow, datetime] = {}
    fresh = block_done = False
    try:
        async with database.writing() as session, waiting_at_most(session, what=" and ".join(f"{row.kind} {row.id!r}" for row in rows)):
            for row in rows:
                since[row] = await _held_since(session, row, granted)
            fresh = not await granted.held()
            yield
            block_done = True
    except BaseException as exc:
        if not block_done:
            raise
        if await _still_held(database, since):
            if not isinstance(exc, Exception):
                raise
            log.warning("grant_hold_ended_early", extra={"object": granted.tuple.object, "error": said(exc)})
            return
        if fresh:
            await _taken_back(granted)
        raise


def _roles_in(tup: fga_writes.ClientTuple) -> list[HeldRow]:
    """The roles a tuple is on or grants to. One whose id is no uuid belongs to the whole estate and has no row."""
    named = [name.removeprefix("role:") for name in (tup.object, tup.user.partition("#")[0]) if name.startswith("role:")]
    return [HeldRow(kind="role", id=role_id) for role_id in named if is_spelled_as_a_uuid(role_id)]


async def _held_since(session: AsyncSession, row: HeldRow, granted: GrantedTuple) -> datetime:
    """Lock the row and return when its object was created, which tells it from a later one of the same id."""
    rows = _ROWS[row.kind]
    held = await rows.hold_while_granted(session, row.id)
    if held is not None:
        return held
    if await rows.stands(session, row.id):
        raise ConcurrentModificationError(f"{row.kind} {row.id!r} is being deleted; nothing was granted")
    if granted.tuple.user == roles.assignees_of(row.id):
        raise InvalidInputError(roles.names_no_role(granted.tuple.user))
    raise rows.absent(f"{row.kind} not found: {row.id}")


async def _still_held(database: Database, since: Mapping[HeldRow, datetime]) -> bool:
    """Whether the same objects still exist and none is being deleted. False where that cannot be read."""
    try:
        async with database.reading() as session:
            return all([await _ROWS[row.kind].standing_since(session, row.id) == held for row, held in since.items()])
    except Exception as exc:  # noqa: BLE001 — a delete may have missed the tuple, so an unread row counts as not held
        log.warning("grant_hold_unread", extra={"objects": [f"{row.kind}:{row.id}" for row in since], "error": said(exc)})
        return False


async def _taken_back(granted: GrantedTuple) -> None:
    """Delete the tuple a grant wrote. A failure is logged, since the caller is told of the grant's own failure."""
    try:
        await granted.take_back()
    except Exception as exc:  # noqa: BLE001 — the grant's own failure is raised
        log.error("grant_not_taken_back", extra={"object": granted.tuple.object, "error": said(exc)})


class DeleteRun(BaseModel):
    """One attempt at deleting a project or a warehouse. The object's row names the attempt that runs the delete."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    kind: HeldKind
    object_id: str
    attempt: str
    database: SkipValidation[Database]
    #: Whether this attempt marked the object, and no earlier one did.
    set_the_mark: bool = False
    _may_have_changed: bool = PrivateAttr(default=False)

    async def require_running(self) -> None:
        """Renew this attempt's lease. Call it before every step that changes another store.

        Raises:
            AttemptTakenOverError: Another attempt took over the delete, or finished it.
        """
        async with self.database.writing() as session:
            await self.require_running_in(session)

    async def require_running_in(self, session: AsyncSession) -> None:
        """Do as `require_running` in the caller's transaction, which then keeps the row locked until it ends.

        Raises:
            AttemptTakenOverError: Another attempt took over the delete, or finished it.
        """
        if not await _REGISTRIES[self.kind].renew_its_delete(session, self.object_id, self.attempt):
            raise self.taken_over()
        self._may_have_changed = True

    def changed_nothing(self) -> None:
        """Record that a check refused the step the lease was renewed for, and that no step before it changed anything."""
        self._may_have_changed = False

    def taken_over(self) -> AttemptTakenOverError:
        """The error for a step of this attempt after another one took over."""
        return AttemptTakenOverError(f"another delete of {self.kind} {self.object_id!r} runs now, or ended it; this one changes nothing more")

    @asynccontextmanager
    async def handed_back_on_failure(self) -> AsyncGenerator[None]:
        """Run the block, and hand the delete back if it fails."""
        try:
            yield
        except BaseException:
            await self.hand_back()
            raise

    async def hand_back(self) -> None:
        """Give up the lease, so that a repeated delete can start at once.

        The object stays marked as being deleted, unless this attempt marked it and changed nothing. A mark an earlier
        attempt set stays, because that attempt may have removed something. A failure is logged, and the lease then runs
        out by itself.
        """
        registry = _REGISTRIES[self.kind]
        untouched = self.set_the_mark and not self._may_have_changed
        end = registry.take_back_its_delete if untouched and registry.take_back_its_delete is not None else registry.stop_running_its_delete
        try:
            async with self.database.writing() as session:
                await end(session, self.object_id, self.attempt)
        except Exception as exc:  # noqa: BLE001 — the lease runs out by itself, and the delete's own failure is raised
            log.warning("delete_attempt_not_handed_back", extra={"kind": self.kind, "object": self.object_id, "error": said(exc)})

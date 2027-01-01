"""What a door that makes, moves or ends a table announces: its lineage event and its control event."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager

from catalog.api.announcing import Announcer, Filing
from catalog.api.security import Caller, actor_of
from catalog.services.announcement_intents import Announcement, ControlMessage, Evidence
from lakehouse.events.control_events import CatalogControlEvent, ControlAction
from lakehouse.events.lineage_events import DatasetUuids
from lakehouse.governed import fga_ids
from lakehouse.process.log_handler import said


log = logging.getLogger(__name__)


def table_marker(
    announcer: Announcer,
    token: Caller | None,
    evidence: Evidence,
    *,
    segments: list[str],
    operation: str,
    uuids: DatasetUuids,
    source_uri: str | None = None,
    renamed_from: list[str] | None = None,
) -> Announcement:
    """The lineage event of a table's create, move or end, sent once `evidence` shows that it happened."""
    author = token.subject if token is not None else None
    marker = announcer.marker(segments, author=author, operation=operation, uuids=uuids, source_uri=source_uri, renamed_from=renamed_from)
    return Announcement(evidence=evidence, message=marker)


def table_event(
    token: Caller | None,
    evidence: Evidence,
    *,
    action: ControlAction,
    table_uuid: str,
    name: str,
    extra: dict[str, object],
    named_by: DatasetUuids | None = None,
) -> Announcement:
    """A table's control event, sent once `evidence` shows that the change happened.

    `named_by` holds the uuids read before the change, when it ends or moves the table.
    """
    event = CatalogControlEvent(
        action=action,
        object_type="table",
        object_id=fga_ids.table_object(table_uuid),
        object_name=name,
        object_uuid=named_by.table_uuid if named_by is not None else None,
        namespace_uuid=named_by.namespace_uuid if named_by is not None else None,
        actor=actor_of(token),
        extra=extra,
    )
    return Announcement(evidence=evidence, message=ControlMessage(event=event))


@asynccontextmanager
async def filed_or_undone(
    announcer: Announcer, *, door: str, target: str, announcements: list[Announcement], undo: Callable[[], Awaitable[None]]
) -> AsyncGenerator[Filing]:
    """File the events of a change that already landed, undoing the change when they cannot be filed.

    An undo that fails is logged, and the caller gets the first failure.
    """
    async with AsyncExitStack() as stack:
        try:
            filing = await stack.enter_async_context(announcer.announcing(door=door, target=target, announcements=announcements))
        except Exception:
            try:
                await undo()
            except Exception as undo_exc:  # noqa: BLE001 — the refusal is the answer; what the undo left is logged for the operator
                log.error("unfiled_change_not_undone", extra={"door": door, "target": target, "error": said(undo_exc)})
            raise
        yield filing

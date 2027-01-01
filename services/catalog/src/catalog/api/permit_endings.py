"""How the end of a permit is announced and audited, whichever endpoint ended it."""

import uuid
from collections.abc import Iterable

from catalog.services.permits import Ended
from lakehouse.events.control_events import CatalogControlEvent
from lakehouse.governed import fga_ids
from lakehouse.governed.audit import AuditAction, AuditOutcome, audit


__all__ = ["audit_ended", "event_of", "object_id"]


def object_id(permit: uuid.UUID) -> str:
    """The permit as events and audit records name it."""
    return f"permit:{permit}"


def event_of(ended: Ended, *, actor: str | None) -> CatalogControlEvent:
    """The event of an ending, to owe in the transaction that wrote it. It names the person, who may not have ended it."""
    return CatalogControlEvent(
        action="permit_ended",
        object_type="permit",
        object_id=object_id(ended.id),
        actor=actor,
        extra={"subject": fga_ids.user_object(ended.person), "account": ended.account, "how": ended.how},
    )


def audit_ended(endings: Iterable[Ended], *, subject: str) -> None:
    """Record each ending, once its transaction has committed."""
    for ended in endings:
        audit(
            AuditAction.PERMIT_END,
            AuditOutcome.SUCCESS,
            subject=subject,
            resource=object_id(ended.id),
            person=ended.person,
            account=ended.account,
            reason=ended.how,
        )

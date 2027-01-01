"""The alarms for a project's locks: a relation somebody changed past the lock doors, and a lock manager appointed by hand."""

import logging
from typing import Final, Literal, get_args

from openfga_sdk.client.models import ClientTuple
from opentelemetry import metrics


log = logging.getLogger(__name__)

__all__ = ["Cause", "create_series", "manager_appointed", "raise_alarm"]

#: What somebody changed past the lock doors.
type Cause = Literal["manager_by_hand", "clearance_without_a_row", "relation_changed"]
#: Apart from `manager_by_hand`, a manager without a row, which the repair takes away. This one is appointed and stays.
_APPOINTED: Final = "manager_appointed"

_alarms = metrics.get_meter("lance.catalog").create_counter(
    "catalog.locks.alarms",
    unit="{relation}",
    description="Relations of a lock that were changed anywhere but at the lock doors, and lock managers appointed by hand.",
)


def create_series() -> None:
    """Export the counter at 0 for each cause, or an alert on the increase would miss the first one."""
    for cause in (*get_args(Cause.__value__), _APPOINTED):
        _alarms.add(0, {"lance.catalog.cause": cause})


def raise_alarm(cause: Cause, tup: ClientTuple, *, done: str) -> None:
    """Count one relation that somebody changed past the lock doors, and log which."""
    _alarms.add(1, {"lance.catalog.cause": cause})
    log.error("lock_changed_outside_its_doors", extra={"cause": cause, "user": tup.user, "relation": tup.relation, "object": tup.object, "done": done})


def manager_appointed(tup: ClientTuple, *, by: str) -> None:
    """Count one lock manager whom somebody appointed at the door and git does not declare, and log who appointed whom."""
    _alarms.add(1, {"lance.catalog.cause": _APPOINTED})
    log.error("lock_manager_appointed_by_hand", extra={"cause": _APPOINTED, "user": tup.user, "object": tup.object, "by": by})

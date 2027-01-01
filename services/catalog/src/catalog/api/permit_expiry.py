"""The tick that deletes the permits that ended long ago. The audit trail keeps what each was."""

import logging
from typing import Final

from opentelemetry import metrics
from pydantic import BaseModel

from catalog.api.dependencies import app_wire
from catalog.api.ticks import Tick
from catalog.services import permits
from lakehouse.database import Database


log = logging.getLogger(__name__)

#: Seconds between two ticks of the timer.
PERIOD_SECONDS: Final = 3_600
#: Permits one delete takes, in a transaction of its own.
BATCH_LIMIT: Final = 1_000
#: The most batches one tick deletes; the rest wait for the next tick.
BATCHES_PER_TICK: Final = 20

_meter = metrics.get_meter("lance.catalog")
_expired = _meter.create_counter("catalog.permits.expired", unit="{permit}", description="Permits deleted, at least 90 days after each ended.")


class PermitExpiryTick(BaseModel):
    """What one tick did."""

    expired: int = 0
    #: Whether the tick stopped at its batch cap, so that more permits may be due.
    capped: bool = False


async def tick(ctx: Tick) -> PermitExpiryTick:
    """Delete the permits that are due, at most `BATCHES_PER_TICK` batches of `BATCH_LIMIT`."""
    database = app_wire(ctx.request, "database", Database)
    expired, capped = 0, True
    for _ in range(BATCHES_PER_TICK):
        gone = await permits.expire(database, limit=BATCH_LIMIT)
        expired += gone
        if gone < BATCH_LIMIT:
            capped = False
            break
    _expired.add(expired)
    if capped:
        log.warning("permit_expiry_capped", extra={"expired": expired})
    return PermitExpiryTick(expired=expired, capped=capped)

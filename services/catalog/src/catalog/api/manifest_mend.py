"""Brings back each root's `__manifest` whose newest version names a data file that no longer exists."""

import logging
from functools import partial

from fastapi.concurrency import run_in_threadpool
from lance_namespace import InternalError
from opentelemetry import metrics

from catalog.api.ticks import Tick
from catalog.services import manifest_mend, manifest_reclaim
from lakehouse.database import Database
from lakehouse.process.log_handler import said


log = logging.getLogger(__name__)

_undone = metrics.get_meter("lance.catalog").create_counter(
    "catalog.manifest_mend.undone",
    unit="{version}",
    description="Versions of a root's __manifest that named a deleted data file and that the catalog undid. Which root is the"
    " `manifest_version_undone` log line's to say: a root's URI names a tenant's bucket.",
)


def create_series() -> None:
    """Export the counter at 0, or an alert on the rate would miss the first undone version."""
    _undone.add(0)


async def mend_roots(ctx: Tick, database: Database) -> None:
    """Undo the newest version of each root's index that names a missing file; a root that fails is left to the next tick."""
    for root in await manifest_reclaim.roots(database, ctx.settings):
        try:
            done = await run_in_threadpool(partial(manifest_mend.mend, root, ctx.settings.storage_options()))
        # pylance 15 raises every Lance error as one of the last three.
        except (InternalError, OSError, ValueError, RuntimeError) as exc:
            log.warning("manifest_mend_failed", extra={"root": root, "error": said(exc)})
            continue
        if done is not None:
            log.error("manifest_version_undone", extra=done.model_dump())
            _undone.add(1)

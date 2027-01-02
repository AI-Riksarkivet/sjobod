"""Brings back each root's `__manifest` whose newest version names a file that no longer exists."""

import logging
import random
from functools import partial
from time import monotonic
from typing import Final

from fastapi.concurrency import run_in_threadpool
from lance_namespace import LanceNamespaceError
from opentelemetry import metrics

from catalog.api.ticks import Tick
from catalog.services import manifest_mend, manifest_reclaim
from lakehouse.database import Database
from lakehouse.process.log_handler import said


log = logging.getLogger(__name__)

#: A tick starts on no further root after this long. A healthy root takes about 20 ms (pylance 15.0.0, a local store). One
#: whose store never answers takes about 33 s and is not cut short, so the repair can take both times together.
LOOKS_FOR_SECONDS: Final = 10

_undone = metrics.get_meter("lance.catalog").create_counter(
    "catalog.manifest_mend.undone",
    unit="{version}",
    description="Versions of a root's __manifest that named a deleted file and that the catalog undid. Which root is the"
    " `manifest_version_undone` log line's to say: a root's URI names a tenant's bucket.",
)


def create_series() -> None:
    """Export the counter at 0, or an alert on the rate would miss the first undone version."""
    _undone.add(0)


async def mend_roots(ctx: Tick, database: Database) -> None:
    """Undo the newest version of each root's index that names a missing file; a root that fails is left to the next tick.

    The roots come in a new order each time, so that the time limit does not always leave out the same ones.
    """
    roots = await manifest_reclaim.roots(database, ctx.settings)
    began = monotonic()
    for looked_at, root in enumerate(random.sample(roots, len(roots))):
        if monotonic() - began > LOOKS_FOR_SECONDS:
            log.warning("manifest_mend_out_of_time", extra={"roots": len(roots), "left": len(roots) - looked_at})
            return
        try:
            done = await run_in_threadpool(partial(manifest_mend.mend, root, ctx.settings.storage_options(), database))
        # pylance 15 raises every Lance error as one of the last three.
        except (LanceNamespaceError, OSError, ValueError, RuntimeError) as exc:
            log.warning("manifest_mend_failed", extra={"root": root, "error": said(exc)})
            continue
        if done is not None:
            log.error("manifest_version_undone", extra=done.model_dump())
            _undone.add(1)

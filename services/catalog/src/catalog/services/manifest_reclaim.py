"""Removes old versions of `__manifest`, the Lance table in which the `dir` backend lists a root's namespaces and tables.

Every namespace operation writes the whole table again as a new version, and the backend never removes one (it commits with
`skip_auto_cleanup`, as read in Lance 13.0.0). A dropped name stays readable in the old versions until they are removed.
The retention must be longer than `connection_max_age_seconds`, since an open connection still reads its older version.
"""

import logging
from datetime import datetime, timedelta
from typing import Final

from lance_namespace import InternalError
from pydantic import BaseModel

from catalog.core.config import CatalogStore, shared_lance_session
from catalog.services import manifest_mend
from lakehouse.database import Database
from lakehouse.lancekit import reserved_segments
from lakehouse.lancekit.versions import cleanup_candidates
from lakehouse.records import namespace_index
from lakehouse.records.warehouse_records import standing_warehouses
from lakehouse.storage import stored_objects
from lakehouse.storage.options import StorageOptions


log = logging.getLogger(__name__)

MANIFEST_TABLE: Final = reserved_segments.NAMESPACE_INDEX


class RootReclaim(BaseModel):
    """What one root's reclaim removed and kept."""

    root: str
    versions_removed: int
    bytes_removed: int
    versions_kept: int


async def roots(database: Database, settings: CatalogStore) -> list[str]:
    """Every root an index can be at: the catalog's own, and every warehouse's.

    Deactivated warehouses are included, because the names dropped from them would otherwise stay readable.
    """
    async with database.reading() as session:
        records = await standing_warehouses(session)
    found = [settings.root, *(record.root_uri for record in records)]
    return list(dict.fromkeys(root.rstrip("/") for root in found))


def reclaim(root: str, storage_options: StorageOptions, *, retention: timedelta, now: datetime) -> RootReclaim | None:
    """Remove the versions of `root`'s index that were replaced at least `retention` before `now`. Blocking.

    A version's own age does not decide: the newest one may still turn out to name a deleted file, and then the one before
    it, however old, holds the root's list (`catalog.services.manifest_mend`).

    Returns:
        What was removed and kept, or `None` when the root holds no index.

    Raises:
        InternalError: The newest version names a missing file, so nothing was removed.
        OSError: The store did not answer.
        ValueError: Lance refused the open or the cleanup.
        RuntimeError: Lance failed otherwise.
    """
    if (index := namespace_index.open_index(root, storage_options, session=shared_lance_session())) is None:
        return None
    if missing := manifest_mend.missing_files(root, index, storage_options):
        raise InternalError(f"version {index.version} of the namespace index at {root} names missing data files: {', '.join(missing)}")
    replaced = cleanup_candidates(index.versions(), readable_for=retention, now=now)
    with stored_objects.recording_removed_transactions(f"{root}/{MANIFEST_TABLE}", storage_options):
        stats = index.cleanup_old_versions(versions=replaced, error_if_tagged_old_versions=False)
    return RootReclaim(root=root, versions_removed=stats.old_versions, bytes_removed=stats.bytes_removed, versions_kept=len(index.versions()))

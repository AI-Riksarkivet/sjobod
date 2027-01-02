"""Undoes a version of a root's `__manifest` that names a data file the store no longer holds.

When the store's answer to a commit of `__manifest` is lost or late, the `dir` backend may take the commit as failed and
delete the data file it wrote, although the version landed or lands later (pylance 15.0.0, `cleanup_staged_manifest_files` in
`rust/lance-namespace-impls/src/dir/manifest.rs`). No table of the root resolves from then on. No writer can build on a
version it cannot read, so the version before is still the state of the root. The version may read whole until the store
carries out that delete. So a door whose change of the index failed never takes what the index shows afterwards for done: it
answers its error and leaves its step owed.

A change that was settled before its version was undone is in the database's rows and no longer in the index. The rows are what
was answered, so each such row is made to owe a step again, and the timer that settles steps changes the index to match.
"""

import logging
import uuid
from functools import partial

import lance
from lance_namespace import InternalError
from pydantic import BaseModel
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.config import shared_lance_session
from catalog.services import table_rows, trashing
from catalog.services.manifest_files import missing_data_files, missing_files
from catalog.services.tables.rename import RenameDetail
from lakehouse.database import Database
from lakehouse.lancekit.base_refs import key_uri, store_of
from lakehouse.lancekit.manifest_ids import catalog_id
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records import namespace_index
from lakehouse.records.table_rows import TableRow, claimed_path
from lakehouse.storage import stored_objects
from lakehouse.storage.options import StorageOptions
from lakehouse.table_paths import spellings


log = logging.getLogger(__name__)


class UndoneVersion(BaseModel):
    """A version of a root's index that was undone, and the one whose rows the root has again."""

    root: str
    undone: int
    restored: int


class _Listed(BaseModel):
    """What a version of a root's index lists."""

    #: The root's decoded path.
    base: str
    #: The decoded path of each table, by its catalog id.
    tables: dict[str, str]
    namespace_uuids: set[str]


def _read(root: str, index: lance.LanceDataset) -> _Listed:
    base = claimed_path(root)
    rows = index.to_table(columns=["object_id", "object_type", "location", "metadata"]).to_pylist()
    tables = {catalog_id(row["object_id"]): row["location"] for row in rows if row["object_type"] == "table" and row["location"]}
    held = (namespace_index.uuid_in(row["metadata"]) for row in rows if row["object_type"] == "namespace")
    return _Listed(
        base=base,
        # The index keeps a relative location as the literal key and an absolute one percent-encoded.
        tables={name: claimed_path(at) if "://" in at else f"{base}/{at.strip('/')}" for name, at in tables.items()},
        namespace_uuids={found for found in held if found is not None},
    )


def _owe_what_differs(root: str, index: lance.LanceDataset, *, storage_options: StorageOptions, database: Database) -> None:
    """Owe a step again on each settled row that says otherwise than `index`.

    A dropped table or namespace that is listed owes its drop. A standing table that is not listed under its name owes the
    undoing of a rename, which registers that name at the row's own location: the table keeps its uuid, and with it every grant
    and lock.
    """
    listed, by = _read(root, index), f"mend:{uuid.uuid4()}"
    settled = database.read_blocking(partial(table_rows.settled_beneath, path=listed.base))
    names = {path: name for name, path in listed.tables.items()}
    dropped = {row.uuid for row in settled if row.dropped and row.path in names}
    database.write_blocking(partial(trashing.owe_drops_again, object_uuids=dropped | listed.namespace_uuids, by=by))
    for row in settled:
        if row.dropped or listed.tables.get(row.name) == row.path:
            continue
        if row.name in listed.tables or not _holds_files(root, row, storage_options):
            log.error("table_left_without_its_name", extra={"uuid": row.uuid, "table": row.name, "name_taken": row.name in listed.tables})
            continue
        former = names.get(row.path, row.name)
        detail = RenameDetail(destination=former.split(CATALOG_DELIMITER), location=row.path.removeprefix(f"{listed.base}/"), undoing=True)
        database.write_blocking(partial(_owe_its_name, row=row, detail=detail, by=by))


def _holds_files(root: str, row: TableRow, storage_options: StorageOptions) -> bool:
    places = spellings(key_uri(store_of(root), row.path))
    return any(next(stored_objects.iter_under(place, storage_options), None) is not None for place in places)


async def _owe_its_name(session: AsyncSession, *, row: TableRow, detail: RenameDetail, by: str) -> None:
    # `mark` refuses a row that changed since it was read. Protection is no reason to leave a table without its name.
    if await table_rows.mark(session, row, step="rename", by=by, force=True, detail=detail.model_dump()) is not None:
        await table_rows.hand_over(session, table_uuid=row.uuid, step="rename", by=by)


def mend(root: str, storage_options: StorageOptions, database: Database) -> UndoneVersion | None:
    """Bring back the version before the newest of `root`'s index if the newest names a missing file. Blocking.

    Raises:
        InternalError: The version before names a missing file too.
        LanceNamespaceError: The catalog's database did not answer.
        StorageError: The store did not answer, or refused a read.
        OSError: The store did not answer Lance, or another writer committed first.
        ValueError: Lance refused the open, or the version before is gone.
        RuntimeError: Lance failed otherwise.
    """
    index = namespace_index.open_index(root, storage_options, session=shared_lance_session())
    if index is None or not missing_files(root, index, storage_options):
        return None
    previous = index.checkout_version(index.version - 1)
    # Its indexes are not asked for, since the commit below takes its rows without them.
    if missing_data_files(root, previous, storage_options):
        raise InternalError(f"versions {previous.version} and {index.version} of the namespace index at {root} both name a missing data file")
    # Before the commit: a process that stops between the two leaves an index that the next tick repairs again, while after
    # the commit nothing shows that the rows were never compared.
    _owe_what_differs(root, previous, storage_options=storage_options, database=database)
    # `restore()` commits after whatever landed meanwhile, and so would undo it. An `Overwrite` with no retries lands as
    # the version after `read_version` or not at all.
    lance.LanceDataset.commit(
        index.uri,
        lance.LanceOperation.Overwrite(previous.schema, [fragment.metadata for fragment in previous.get_fragments()]),
        read_version=index.version,
        max_retries=0,
        storage_options=storage_options.in_clear(),
    )
    return UndoneVersion(root=root, undone=index.version, restored=previous.version)

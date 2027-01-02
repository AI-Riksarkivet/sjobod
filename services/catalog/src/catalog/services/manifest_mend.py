"""Undoes a version of a root's `__manifest` that names a data file the store no longer holds.

When the store's answer to a commit of `__manifest` is lost or late, the `dir` backend may take the commit as failed and
delete the data file it wrote, although the version landed or lands later (pylance 15.0.0, `cleanup_staged_manifest_files` in
`rust/lance-namespace-impls/src/dir/manifest.rs`). No table of the root resolves from then on. No writer can build on a
version it cannot read, so the version before is still the state of the root. The version may read whole until the store
carries out that delete. So a door whose change of the index failed never takes what the index shows afterwards for done: it
answers its error and leaves its step owed.

A change that was settled before its version was undone is in the database's rows and no longer in the index. The rows are what
was answered, so that row is made to owe a step again, and the timer that settles steps changes the index to match.
"""

import logging
import uuid
from datetime import timedelta
from functools import partial
from typing import Final

import lance
from lance_namespace import InternalError
from pydantic import BaseModel
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.config import shared_lance_session
from catalog.core.identifiers import is_spelled_as_a_uuid
from catalog.services import table_rows, trashing
from catalog.services.manifest_files import missing_data_files, missing_files
from catalog.services.request_lease import LEASE
from catalog.services.tables.rename import RenameDetail
from lakehouse.database import Database
from lakehouse.lancekit.base_refs import key_uri, store_of
from lakehouse.lancekit.manifest_ids import catalog_id
from lakehouse.lancekit.versions import committed_at
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records import namespace_index, trash
from lakehouse.records.table_rows import TableRow, claimed_path
from lakehouse.storage import stored_objects
from lakehouse.storage.options import StorageOptions
from lakehouse.table_paths import spellings


log = logging.getLogger(__name__)

#: How long after its mark a drop may still remove the name. Its request does so within the lease, or the timer in a tick after
#: that; the rest is for clocks that disagree, since the row has the database's time and the version a replica's.
_DETACHED_WITHIN: Final = LEASE + timedelta(minutes=5)
_NAMED_AT_MOST: Final = 5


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
    #: The uuid of each namespace, if it has one, by its catalog id.
    namespaces: dict[str, str | None]

    def has_room_for(self, row: TableRow) -> bool:
        """Whether `row`'s table can be registered under its name: its namespace is listed, and neither the name nor the table is."""
        parent = CATALOG_DELIMITER.join(row.segments[:-1])
        return parent in self.namespaces and row.name not in self.tables.keys() | self.namespaces.keys() and row.path not in self.tables.values()


def _read(root: str, index: lance.LanceDataset) -> _Listed:
    base = claimed_path(root)
    rows = index.to_table(columns=["object_id", "object_type", "location", "metadata"]).to_pylist()
    tables = {catalog_id(row["object_id"]): row["location"] for row in rows if row["object_type"] == "table" and row["location"]}
    return _Listed(
        base=base,
        # The index keeps a relative location as the literal key and an absolute one percent-encoded.
        tables={name: claimed_path(at) if "://" in at else f"{base}/{at.strip('/')}" for name, at in tables.items()},
        namespaces={catalog_id(row["object_id"]): namespace_index.uuid_in(row["metadata"]) for row in rows if row["object_type"] == "namespace"},
    )


def _names_in(index: lance.LanceDataset) -> int:
    """How many names `index` lists, by its manifest alone, since its data file may be gone."""
    return int(index.get_version()["metadata"]["total_rows"])


def _owe_what_was_undone(root: str, undone: lance.LanceDataset, previous: lance.LanceDataset, *, storage_options: StorageOptions, database: Database) -> None:
    """Owe a step again on the settled row whose change was in `undone`, the version after `previous`.

    A dropped table or namespace that is listed owes its drop. A standing table that is not listed owes the undoing of a rename,
    which registers its name at the row's own location: the table keeps its uuid, and with it every grant and lock.

    Each version of the index adds or removes one name (`rewrite_manifest` in the same file of Lance; its `rename_table` changes
    two, and the catalog never calls that). Any other difference comes from a restore or an older fault, and then the index may be
    right: a name taken away may be all that serves a table, or all that keeps its files from the purge. So nothing is owed for
    one, and an ERROR names the rows.
    """
    listed, by = _read(root, previous), f"mend:{uuid.uuid4()}"
    settled, places = database.read_blocking(partial(table_rows.settled_beneath, path=listed.base)), set(listed.tables.values())
    nameless = [row for row in settled if not row.dropped and listed.tables.get(row.name) != row.path]
    objects = [row.uuid for row in settled if row.dropped and row.path in places]
    objects += [held for held in listed.namespaces.values() if held is not None and is_spelled_as_a_uuid(held)]
    trashed = database.read_blocking(partial(trash.of_uuids, object_uuids=[uuid.UUID(each) for each in objects]))
    dropped = [record for record in trashed if record.owed_step is None]
    took_a_name = _names_in(undone) < _names_in(previous)
    match nameless, dropped:
        case [], []:
            return
        case [row], [] if listed.has_room_for(row) and _holds_files(root, row, storage_options):
            detail = RenameDetail(destination=row.segments, location=row.path.removeprefix(f"{listed.base}/"), undoing=True)
            database.write_blocking(partial(_owe_its_name, row=row, detail=detail, by=by))
        case [], [record] if took_a_name and record.dropped_at > committed_at(previous.get_version()) - _DETACHED_WITHIN:
            database.write_blocking(partial(trashing.owe_drop_again, uuid=record.uuid, by=by))
        case _:
            names = [*(row.name for row in nameless), *(record.id for record in dropped)]
            log.error("index_and_rows_differ", extra={"root": root, "count": len(names), "first": names[:_NAMED_AT_MOST]})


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
    _owe_what_was_undone(root, index, previous, storage_options=storage_options, database=database)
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

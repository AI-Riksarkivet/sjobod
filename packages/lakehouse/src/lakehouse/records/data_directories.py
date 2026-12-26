"""The directories a table keeps data in outside its own location, and which of them go when the table is deleted.

Files in a data directory are deleted for a table only while the table's row holds the directory
(`sjobod.data_directories`) and no other base record needs it (`base_registry.needed_elsewhere`). The last record that
names a directory is the one that ends it.

That the row still stands is asked before every request to delete (`require_standing`), once the files are listed. So a
file that another table writes in the directory after the row ended is never deleted.

When a table can no longer come back, the catalog decides which directories go with it: the row claims each one that its
record names and no other table holds, and those that another table holds or another record needs are struck from the
record.

The order of a deletion is the directories, then the table's base record, then its row. The record names the directories,
so bytes left there after it is gone are never found again.
"""

import logging
from collections.abc import Callable
from functools import partial

from lance_namespace import ServiceUnavailableError
from pydantic import BaseModel, ConfigDict

from lakehouse.database import Database
from lakehouse.lancekit.base_refs import decoded_path, key_uri
from lakehouse.records import table_rows
from lakehouse.records.base_registry import BaseRecord, BaseRole, RecordedBase, read_base_record
from lakehouse.storage.errors import BucketNotFoundError
from lakehouse.storage.options import StorageOptions
from lakehouse.storage.stored_objects import delete_objects, list_under
from lakehouse.table_paths import store_place


__all__ = [
    "Deleted",
    "TableAlreadyEndedError",
    "claimed_by",
    "delete_directories",
    "delete_table_directories",
    "directories_to_end",
    "directory_uri",
    "recorded_directories",
    "require_standing",
]


log = logging.getLogger(__name__)


class TableAlreadyEndedError(ServiceUnavailableError):
    """The table's row is gone, so another table may hold its places now (503)."""


class Deleted(BaseModel):
    """How much was deleted."""

    model_config = ConfigDict(frozen=True)

    files: int = 0
    bytes: int = 0


def recorded_directories(record: BaseRecord | None) -> list[RecordedBase]:
    """The data directories a base record names, whether the table holds them or not."""
    if record is None:
        return []
    return [entry for entry in record.entries if entry.role is BaseRole.DATA and not entry.is_dataset_root]


def directory_uri(directory: RecordedBase) -> str:
    """The directory's place, for the functions of `lakehouse.storage`."""
    return store_place(key_uri(directory.store, decoded_path(directory.path)))


def claimed_by(database: Database, directory: RecordedBase, uuid: str) -> bool:
    """Whether the table's row holds the directory. Blocks.

    Raises:
        ServiceUnavailableError: The catalog's database did not answer.
    """
    return database.read_blocking(partial(table_rows.directory_holder, directory=directory.path)) == uuid


def directories_to_end(database: Database, location: str, *, uuid: str) -> list[RecordedBase]:
    """The data directories to delete with the table. Those its record names but it does not hold are logged and left.

    Raises:
        ServiceUnavailableError: The catalog's database did not answer.
    """
    directories = recorded_directories(read_base_record(database, location))
    owned = [directory for directory in directories if claimed_by(database, directory, uuid)]
    if left := [directory.path for directory in directories if directory not in owned]:
        log.warning("data_directory_left_to_its_holder", extra={"location": location, "uuid": uuid, "directories": left})
    return owned


def require_standing(database: Database, *, uuid: str) -> None:
    """Stop a delete for the table `uuid` once its row is gone. Blocks.

    Raises:
        TableAlreadyEndedError: The table has no row any more.
        ServiceUnavailableError: The catalog's database did not answer.
    """
    if not database.read_blocking(partial(table_rows.of_uuids, table_uuids=[uuid])):
        raise TableAlreadyEndedError(f"the table {uuid} ended while its files were being deleted, and another table may hold their place now")


def delete_directories(directories: list[RecordedBase], storage_options: StorageOptions, *, before_each_delete: Callable[[], None]) -> Deleted:
    """Delete every object in the directories. One whose bucket the store says does not exist holds none.

    `before_each_delete` is called before each request that deletes. It must raise once another table may hold the
    directories, and what it raises ends the delete.

    Raises:
        OSError: The store refused a delete; what was deleted before it stays deleted.
    """
    files = size = 0
    for directory in directories:
        uri = directory_uri(directory)
        try:
            held = list_under(uri, storage_options)
        except BucketNotFoundError:
            continue
        delete_objects(uri, storage_options, [obj.path for obj in held], before_each_delete=before_each_delete)
        files += len(held)
        size += sum(obj.size for obj in held)
    return Deleted(files=files, bytes=size)


def delete_table_directories(database: Database, location: str, *, uuid: str, storage_options: StorageOptions) -> Deleted:
    """Delete the data directories the table holds, and keep the record that names them, so that a failure can be retried.

    Raises:
        OSError: The store refused a delete.
        StorageError: The store refused a listing, or did not answer it.
        TableAlreadyEndedError: The table's row ended before a request to delete.
        ServiceUnavailableError: The catalog's database did not answer.
    """
    directories = directories_to_end(database, location, uuid=uuid)
    return delete_directories(directories, storage_options, before_each_delete=partial(require_standing, database, uuid=uuid))

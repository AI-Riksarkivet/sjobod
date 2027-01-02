"""The files that a version of a root's `__manifest` names and the store does not hold."""

import lance

from lakehouse.lancekit.reserved_segments import NAMESPACE_INDEX
from lakehouse.storage import stored_objects
from lakehouse.storage.options import StorageOptions


def missing_files(root: str, index: lance.LanceDataset, storage_options: StorageOptions) -> list[str]:
    """The data files `index` names that the store says do not exist, and the directories of its indexes that lack files. Blocking.

    The catalog builds no index over `__manifest`, but another client may, and no read of the list works without its files.

    Raises:
        StorageError: The store did not answer, or refused a read.
    """
    built = {f"_indices/{segment.uuid}": segment.size_bytes or 1 for described in index.describe_indices() for segment in described.segments}
    lacking = [
        at for at, size in built.items() if sum(file.size for file in stored_objects.iter_under(f"{root}/{NAMESPACE_INDEX}/{at}", storage_options)) < size
    ]
    return [*missing_data_files(root, index, storage_options), *lacking]


def missing_data_files(root: str, index: lance.LanceDataset, storage_options: StorageOptions) -> list[str]:
    """The data files alone. Blocking.

    Raises:
        StorageError: The store did not answer, or refused a read.
    """
    named = [file.path for fragment in index.get_fragments() for file in fragment.data_files()]
    return sorted(set(named) - stored_objects.identities(f"{root}/{NAMESPACE_INDEX}/data", storage_options, named).keys())

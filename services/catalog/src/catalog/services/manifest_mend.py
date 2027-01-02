"""Undoes a version of a root's `__manifest` that names a data file the store no longer holds.

When the store's answer to a commit of `__manifest` is lost or late, the `dir` backend may take the commit as failed and
delete the data file it wrote, although the version landed or lands later (pylance 15.0.0, `cleanup_staged_manifest_files` in
`rust/lance-namespace-impls/src/dir/manifest.rs`). No table of the root resolves from then on. The request was answered with
an error, and no writer can build on a version it cannot read, so the version before is still the state of the root.
"""

import lance
from lance_namespace import InternalError
from pydantic import BaseModel

from catalog.core.config import shared_lance_session
from lakehouse.lancekit.reserved_segments import NAMESPACE_INDEX
from lakehouse.records import namespace_index
from lakehouse.storage import stored_objects
from lakehouse.storage.options import StorageOptions


class UndoneVersion(BaseModel):
    """A version of a root's index that was undone, and the one whose rows the root has again."""

    root: str
    undone: int
    restored: int


def missing_files(root: str, index: lance.LanceDataset, storage_options: StorageOptions) -> list[str]:
    """The data files `index` names that the store says do not exist. Blocking.

    Raises:
        StorageError: The store did not answer, or refused a read.
    """
    named = [file.path for fragment in index.get_fragments() for file in fragment.data_files()]
    return sorted(set(named) - stored_objects.identities(f"{root}/{NAMESPACE_INDEX}/data", storage_options, named).keys())


def mend(root: str, storage_options: StorageOptions) -> UndoneVersion | None:
    """Bring back the version before the newest of `root`'s index if the newest names a missing file. Blocking.

    Raises:
        InternalError: The version before names a missing file too.
        StorageError: The store did not answer, or refused a read.
        OSError: The store did not answer Lance, or another writer committed first.
        ValueError: Lance refused the open, or the version before is gone.
        RuntimeError: Lance failed otherwise.
    """
    index = namespace_index.open_index(root, storage_options, session=shared_lance_session())
    if index is None or not missing_files(root, index, storage_options):
        return None
    previous = index.checkout_version(index.version - 1)
    if missing_files(root, previous, storage_options):
        raise InternalError(f"versions {previous.version} and {index.version} of the namespace index at {root} both name a missing data file")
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

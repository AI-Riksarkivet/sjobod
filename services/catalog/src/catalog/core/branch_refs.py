"""A branch's reference file, which a recoverable delete removes and an undelete puts back, and the end of a branch.

The file is `_refs/branches/<name>.json` under the table's root (`lance_docs/lance/format/table/branch_tag.md`). The
functions that reach the store block, so call them from a thread.
"""

from contextlib import suppress
from pathlib import Path

import lance
from lance_namespace import InvalidTableStateError
from pyarrow import fs as pafs

from catalog.core.table_objects import dataset_fs
from catalog.core.version_retention import recorded_branch
from lakehouse.lancekit import branch_layout
from lakehouse.storage import stored_objects
from lakehouse.storage.options import StorageOptions, on_s3
from lakehouse.table_paths import store_place


def reference(name: str) -> str:
    """The path of the branch's reference file, relative to its table's root."""
    return f"_refs/branches/{branch_layout.ref_file_name(name)}"


def read_reference(location: str, so: StorageOptions, name: str) -> str:
    """The text of the branch's reference file.

    Raises:
        OSError: The file is missing, or the store refused the read.
    """
    filesystem, base = dataset_fs(location, so)
    with filesystem.open_input_stream(f"{base.rstrip('/')}/{reference(name)}") as stream:
        return str(stream.read(), "utf-8")


def reference_stands(location: str, so: StorageOptions, name: str) -> bool:
    """Whether the table at `location` holds a reference file for the branch."""
    filesystem, base = dataset_fs(location, so)
    kind: pafs.FileType = filesystem.get_file_info(f"{base.rstrip('/')}/{reference(name)}").type
    return kind is not pafs.FileType.NotFound


def branch_stands(location: str, so: StorageOptions, name: str) -> bool:
    """Whether the branch still holds a version of its own. Hiding a branch keeps them; `destroy_branch` removes them first."""
    filesystem, base = dataset_fs(location, so)
    versions = f"{branch_layout.ref_root(base, name)}/_versions"
    listed = filesystem.get_file_info(pafs.FileSelector(versions, allow_not_found=True))
    return any(entry.type == pafs.FileType.File and entry.base_name.endswith(".manifest") for entry in listed)


def destroy_branch(dataset: lance.LanceDataset, so: StorageOptions, *, location: str, name: str) -> None:
    """Delete a branch of the table at `location` for good, listed or hidden: its own files, then its reference file.

    Lance's own delete removes the highest directory that no listed branch uses, and so the files of the hidden branches
    in it (pylance 15.0.0). This one leaves every branch beside or inside this one alone.

    The caller holds the table's history. The reference goes after the files, so a delete that stops before it leaves a listed
    branch without versions, which the same call finishes. The files are then deleted once more, for a writer that committed
    meanwhile. When that second pass fails, such a writer's files stay, and the branch is no longer listed.

    Raises:
        InvalidTableStateError: Another branch was cut from this one, or a tag names it. Nothing was deleted.
        StorageError: The store refused a step, or did not answer it.
    """
    forks = sorted(child for child, meta in dataset.branches.list().items() if recorded_branch(meta.get("parent_branch")) == name)
    pins = sorted(tag for tag, meta in dataset.tags.list().items() if recorded_branch(meta.get("branch")) == name)
    if forks or pins:
        raise InvalidTableStateError(f"branch {name!r} cannot be deleted: the branches {forks} were cut from it and the tags {pins} name it")
    _delete_own_files(location, so, name)
    place = store_place(location)
    _, base = dataset_fs(location, so)
    stored_objects.delete_objects(place, so, [f"{base.rstrip('/')}/{reference(name)}"])
    # A writer that opened the branch before its reference went may have committed to it meanwhile.
    _delete_own_files(location, so, name)


def _delete_own_files(location: str, so: StorageOptions, name: str) -> None:
    """Delete the branch's own files, its versions first, so that no reader opens a version that lost its data."""
    place = store_place(location)
    _, base = dataset_fs(location, so)
    directory = f"{branch_layout.ref_root(base, name)}/"
    listed = stored_objects.iter_under(branch_layout.ref_root(place, name), so)
    own = [stored.path for stored in listed if branch_layout.is_own_file(stored.path.removeprefix(directory))]
    stored_objects.delete_objects(place, so, sorted(own, key=lambda path: not path.startswith(f"{directory}_versions/")))
    if not on_s3(place):
        _remove_empty_directories(Path(directory), below=Path(base) / branch_layout.BRANCH_CONTAINER)


def _remove_empty_directories(directory: Path, *, below: Path) -> None:
    """Remove the empty directories at and under `directory`, then those above it, up to `below`."""
    inside = [found for found, _, _ in directory.walk(top_down=False)]
    above = [parent for parent in directory.parents if parent.is_relative_to(below) and parent != below]
    for found in [*inside, *above]:
        # One that holds a file or another directory stays.
        with suppress(OSError):
            found.rmdir()


def write_reference(location: str, so: StorageOptions, name: str, *, text: str) -> None:
    """Write `text`, as `read_reference` returned it, back as the branch's reference file."""
    filesystem, base = dataset_fs(location, so)
    with filesystem.open_output_stream(f"{base.rstrip('/')}/{reference(name)}") as stream:
        stream.write(text.encode())

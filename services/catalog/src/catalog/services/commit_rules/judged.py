"""What the rules read: a version a client staged, and the version it follows."""

import lance
from lance.fragment import DataFile
from lance_namespace import InvalidInputError, ServiceUnavailableError
from pydantic import BaseModel, InstanceOf

from catalog.core import manifest_bytes, table_objects
from catalog.core.config import shared_lance_session
from lakehouse.lancekit import manifest_names
from lakehouse.lancekit.lance_session import open_dataset
from lakehouse.storage.options import StorageOptions
from lakehouse.storage.outage import reads_as_store_outage


class StagedVersion(BaseModel):
    """A staged manifest, copied so that it can be judged and finalized, with what it states."""

    #: The ref's own location, where its versions and the files it adds are.
    location: str
    #: The table's root.
    table_location: str
    #: `None` for main.
    branch: str | None = None
    #: The detached copy to judge.
    detached_id: int
    #: The unchanged copy to finalize. The writer can overwrite its own staged manifest at any time, but its credential is
    #: denied a put of `_versions/*.manifest`, so what is finalized is what was judged.
    finalize_id: int
    #: The writer's own staged manifest.
    staged_uri: str
    version: int
    #: The name of the Lance operation.
    operation: str
    #: The properties of the staged transaction, where a writer names its run.
    properties: dict[str, str] = {}
    #: The staged transaction, under whose uuid the commit's author is recorded.
    transaction: InstanceOf[lance.Transaction]
    #: The `commit_rows.manifest_digest` of the finalize copy.
    manifest_digest: str = ""
    #: `None` when the manifest states none.
    max_fragment_id: int | None = None
    #: `None` when the manifest states none.
    next_row_id: int | None = None
    #: The bytes that list its indices. `None` when it has none.
    index_section: bytes | None = None
    #: The result of `updates_existing_indices`.
    updates_existing_indices: bool = False

    @property
    def creates(self) -> bool:
        """Whether this is the table's first version."""
        return self.branch is None and self.version == 1


class Fragments(BaseModel):
    """What a staged version adds to the one it follows."""

    new: list[InstanceOf[lance.FragmentMetadata]]
    #: The fragments of the version it follows that it keeps, each as that version has it and as this one does.
    kept: list[tuple[InstanceOf[lance.FragmentMetadata], InstanceOf[lance.FragmentMetadata]]]
    #: The data files it adds, to new fragments and to those it keeps, each with its fragment.
    added_files: list[tuple[InstanceOf[lance.FragmentMetadata], InstanceOf[DataFile]]]


def split_fragments(proposed: lance.LanceDataset, current: lance.LanceDataset | None) -> Fragments:
    """The fragments and data files that `proposed` adds.

    Raises:
        InvalidInputError: A new fragment names a data file the table already has, which would bring back deleted rows.
    """
    held = {fragment.fragment_id: fragment.metadata for fragment in current.get_fragments()} if current is not None else {}
    held_paths = {data_file.path for metadata in held.values() for data_file in metadata.files}
    fragments = [fragment.metadata for fragment in proposed.get_fragments()]
    new = [metadata for metadata in fragments if metadata.id not in held]
    kept = [(held[metadata.id], metadata) for metadata in fragments if metadata.id in held]
    for metadata in new:
        resurrected = [data_file.path for data_file in metadata.files if data_file.path in held_paths]
        if resurrected:
            raise InvalidInputError(f"commit refused: new fragment {metadata.id} names data file(s) the table already holds: {resurrected[:5]}")
    added = [(metadata, data_file) for metadata in [*new, *(after for _, after in kept)] for data_file in metadata.files if data_file.path not in held_paths]
    return Fragments(new=new, kept=kept, added_files=added)


class HeldManifest(BaseModel):
    """What the manifest of the version that a commit follows holds and pylance does not expose."""

    #: The first stable row id not yet given out.
    next_row_id: int
    #: `None` when no fragment id has been given out.
    max_fragment_id: int | None
    #: The section that lists its indices.
    index_section: bytes | None


class Judged(BaseModel):
    """What the rules of `judge` read: a staged version and the version it follows."""

    staged: StagedVersion
    so: StorageOptions
    proposed: InstanceOf[lance.LanceDataset]
    #: The version it follows. `None` for the table's first version.
    current: InstanceOf[lance.LanceDataset] | None
    split: Fragments
    #: Of `current`.
    held: HeldManifest | None

    @property
    def followed(self) -> lance.LanceDataset:
        """The version this one follows; raises `InvalidInputError` when this is the table's first."""
        if self.current is None:
            raise InvalidInputError(f"commit refused: a {self.staged.operation} needs a version to follow, and this is the table's first")
        return self.current

    @property
    def adds_data(self) -> bool:
        """Whether it adds data files with rows the table did not have before."""
        return bool(self.split.added_files) and self.staged.operation not in _CARRIES_HELD_ROWS

    @property
    def new_ids(self) -> set[int]:
        return {metadata.id for metadata in self.split.new}

    @property
    def redeleted(self) -> set[int]:
        """The fragments it keeps with another deletion file."""
        return {after.id for before, after in self.split.kept if deletions(before) != deletions(after)}

    @property
    def taken_from(self) -> set[int]:
        """The fragments of the followed version that it takes rows out of, whole or by a deletion file."""
        kept = {metadata.id for metadata, _ in self.split.kept}
        return self.redeleted | {fragment.fragment_id for fragment in self.followed.get_fragments() if fragment.fragment_id not in kept}


def deletions(fragment: lance.FragmentMetadata) -> str | None:
    """All a fragment says of its deletion file. `str` of one leaves out which file it is (pylance 15.0.0)."""
    return None if fragment.deletion_file is None else fragment.deletion_file.json()


def committed_manifest(location: str, so: StorageOptions, version: int) -> bytes:
    """The manifest file of a committed version, for what pylance does not expose of it."""
    fs, base = table_objects.dataset_fs(location, so)
    for name in manifest_names.committed_names(version):
        try:
            with fs.open_input_stream(f"{base.rstrip('/')}/_versions/{name}") as source:
                return bytes(source.read())
        except FileNotFoundError:
            continue
    raise InvalidInputError(f"commit refused: the table's version {version}, which the commit follows or names, has no committed manifest")


def held_manifest(location: str, so: StorageOptions, version: int) -> HeldManifest:
    manifest = committed_manifest(location, so, version)
    message = manifest_bytes.manifest_message(manifest)
    return HeldManifest(
        next_row_id=manifest_bytes.varint_field(message, manifest_bytes.NEXT_ROW_ID_FIELD) or 0,
        max_fragment_id=manifest_bytes.varint_field(message, manifest_bytes.MAX_FRAGMENT_ID_FIELD),
        index_section=manifest_bytes.index_section(manifest),
    )


#: Operations whose files hold only rows the table already had at some version.
_CARRIES_HELD_ROWS = frozenset({"Rewrite", "Restore"})


def index_uuids(dataset: lance.LanceDataset) -> set[str]:
    """The uuid of every index segment."""
    return {str(segment.uuid) for index in dataset.describe_indices() for segment in index.segments}


def version_named(version: Judged, number: int) -> lance.LanceDataset | None:
    """The version `number` of the ref, which a client's transaction names; `None` for one that does not open.

    Only a version before the staged one is opened, since a detached manifest, which has a far higher number, is not one the
    table ever had.

    Raises:
        ServiceUnavailableError: The object store did not answer.
    """
    if not 1 <= number < version.staged.version:
        return None
    try:
        return open_dataset(version.staged.location, version=number, storage_options=version.so.in_clear() or None, session=shared_lance_session())
    except (OSError, ValueError) as exc:
        if reads_as_store_outage(exc):
            raise ServiceUnavailableError(f"the object store did not answer reading the table's version {number}, which the commit names") from exc
        return None


def says_it_changes_no_value(version: Judged) -> bool:
    operation = version.staged.transaction.operation
    return isinstance(operation, lance.LanceOperation.DataReplacement) and not operation.data_change


def fields_by_file(fragment: lance.FragmentMetadata) -> set[tuple[str, int]]:
    """Which data file holds which field."""
    return {(data_file.path, field_id) for data_file in fragment.files for field_id in data_file.fields}

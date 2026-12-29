"""The rules on the indices a staged commit adds, and on those the table already has."""

import lance
import pyarrow.fs as pafs
from lance_namespace import InvalidInputError, ServiceUnavailableError, UnsupportedOperationError
from pydantic import BaseModel

from catalog.core import formats, manifest_bytes, table_objects
from catalog.core.namespace import overlapping_segments
from catalog.services import held_indices
from catalog.services.commit_rules.judged import Judged, fields_by_file, index_uuids, says_it_changes_no_value, version_named
from catalog.services.misread_indices import refuse_new_misread_indices
from lakehouse.storage.outage import reads_as_store_outage


class _AddedIndex(BaseModel):
    """One index segment that a version adds."""

    uuid: str
    name: str
    base_id: int | None = None
    fragment_ids: set[int]
    of_vectors: bool


def _added_indices(version: Judged) -> list[_AddedIndex]:
    held = index_uuids(version.current) if version.current is not None else set()
    return [
        _AddedIndex(
            uuid=str(segment.uuid),
            name=str(index.name),
            base_id=segment.base_id,
            fragment_ids=set(segment.fragment_ids),
            of_vectors=index.type_url.endswith(".VectorIndexDetails"),
        )
        for index in version.proposed.describe_indices()
        for segment in index.segments
        if str(segment.uuid) not in held
    ]


def _declared_index_files(version: Judged) -> dict[str, dict[str, int]]:
    """The files that each added index says it has: uuid to file name to size."""
    transaction = version.proposed.read_transaction(version.staged.detached_id)
    new_indices = getattr(transaction.operation, "new_indices", None) if transaction is not None else None
    return {index.uuid: {file.path: file.size_bytes for file in index.files or []} for index in new_indices or []}


def refuse_changed_held_indices(version: Judged) -> None:
    """The segments the table holds are described as they were. `operations._refuse_a_restore_of_something_else` compares a Restore's."""
    if version.held is None or version.staged.operation == "Restore" or version.staged.index_section in (None, version.held.index_section):
        return
    held_indices.refuse_changed(
        held_indices.HeldIndices(
            before=manifest_bytes.index_entries(version.held.index_section or b""),
            after=manifest_bytes.index_entries(version.staged.index_section),
            followed=version.followed,
            proposed=version.proposed,
            new=version.new_ids,
            taken_from=version.taken_from,
            values_compared=version.staged.operation == "Rewrite",
            next_row_id=version.held.next_row_id,
        ),
        files_of=lambda entry: _index_directory(version, entry.uuid, base_id=entry.base_id),
    )


def refuse_stale_indices(version: Judged) -> None:
    """No index covers a fragment where the commit writes the index's column anew.

    A `Restore` brings back the files with the indices of its version, and a commit that says it changes no value has had its
    values compared.
    """
    if version.staged.operation == "Restore" or says_it_changes_no_value(version):
        return
    rewritten = {after.id: {field_id for _, field_id in fields_by_file(after) - fields_by_file(before)} for before, after in version.split.kept}
    if any(rewritten.values()):
        held_indices.refuse_stale(version.proposed, rewritten)


def _index_directory(version: Judged, uuid: str, *, base_id: int | None = None) -> dict[str, int]:
    """The files in the store under `_indices/<uuid>/`, by name, with their sizes: the ref's own, or those of a base."""
    location = version.staged.location if base_id is None else version.followed.base_paths()[base_id].path
    fs, base = table_objects.dataset_fs(location, version.so)
    selector = pafs.FileSelector(f"{base.rstrip('/')}/_indices/{uuid}", allow_not_found=True)
    return {info.path.rsplit("/", 1)[-1]: info.size or 0 for info in fs.get_file_info(selector) if info.is_file}


def refuse_a_mem_wal(version: Judged) -> None:
    """Refuse a MemWAL. It is an index without files, so the later index rules would refuse it with a misleading error."""
    if version.proposed.mem_wal_index_details() is not None:
        raise UnsupportedOperationError(f"commit refused: {formats.MEM_WAL_NOT_SERVED}")


def refuse_overlapping_segments(version: Judged) -> None:
    """No two segments of an index that the version adds to cover the same fragment.

    This must run before any rule that reads index statistics: on such an index, that read makes Lance write a migration
    to the table, unless `LANCE_AUTO_MIGRATION` is `false`. A `Restore` adds to no index
    (`operations._refuse_a_restore_of_something_else`).
    """
    if version.staged.operation == "Restore":
        return
    held = index_uuids(version.current) if version.current is not None else set()
    if (overlap := overlapping_segments(version.proposed.describe_indices(), judged=held)) is not None:
        raise InvalidInputError(f"commit refused: {overlap.describe()}")


def refuse_an_index_lance_misreads(version: Judged) -> None:
    """No index that queries would be answered wrong through. A `Restore` adds none (`operations._refuse_a_restore_of_something_else`)."""
    if version.staged.operation != "Restore":
        refuse_new_misread_indices(version.current, version.proposed, door="version/create")


def refuse_an_index_outside_its_directory(version: Judged) -> None:
    """Every added index is in the table's own `_indices/<uuid>/`, has the files it needs there, and opens.

    Lance commits an index without its files, and every query that uses it then fails (pylance 13). A `Restore` adds no index
    (`operations._refuse_a_restore_of_something_else`).
    """
    if version.staged.operation == "Restore" or not (added := _added_indices(version)):
        return
    declared = _declared_index_files(version)
    fragments = {fragment.fragment_id for fragment in version.proposed.get_fragments()}
    for index in added:
        _refuse_an_index_read_through_a_base(index)
        if not index.fragment_ids <= fragments:
            _refuse_an_index_over_unknown_fragments(version, index, unheld=index.fragment_ids - fragments)
        _refuse_an_index_without_its_files(index, declared=declared.get(index.uuid, {}), present=_index_directory(version, index.uuid))
        _refuse_an_index_that_does_not_open(version.proposed, index)


def _refuse_an_index_read_through_a_base(index: _AddedIndex) -> None:
    if index.base_id is not None:
        raise InvalidInputError(
            f"commit refused: index {index.name!r} is read through base {index.base_id}; an index lives under the table's own _indices/{index.uuid}/"
        )


def _refuse_an_index_over_unknown_fragments(version: Judged, index: _AddedIndex, *, unheld: set[int]) -> None:
    """A fragment the index covers and the version does not hold is one the table is known to have held.

    Lance leaves a fragment in the bitmap when every row of it is deleted (`lance_docs/lance/format/index/index.md`
    § Handling deleted and invalidated rows). It is known from the version the transaction read, for a build that a delete
    overtook, or from a segment of the same index, for a merge. The highest id given out settles nothing: a compaction
    reserves ids no fragment has yet, and an index claiming one would hide the rows of the fragment that takes it.
    """
    if version.current is not None:
        unheld -= {
            fragment_id
            for held in version.current.describe_indices()
            if str(held.name) == index.name
            for segment in held.segments
            for fragment_id in segment.fragment_ids
        }
    if unheld and (read := version_named(version, version.staged.transaction.read_version)) is not None:
        unheld -= {fragment.fragment_id for fragment in read.get_fragments()}
    if unheld:
        raise InvalidInputError(f"commit refused: index {index.name!r} covers fragment(s) {sorted(unheld)[:5]}, which the table is not known to have held")


def _refuse_an_index_without_its_files(index: _AddedIndex, *, declared: dict[str, int], present: dict[str, int]) -> None:
    """An index has the files it names, and one that names none is a vector index that covers no fragment.

    Lance writes a vector index so while there are too few vectors to train it on, and queries scan the rows instead. It
    writes files for every other kind, and `optimize_indices` fails on one without them (pylance 15.0.0).
    """
    if index.of_vectors and not (declared or index.fragment_ids):
        return
    missing = sorted(path for path, size in declared.items() if present.get(path) != size)
    if missing or not present:
        raise InvalidInputError(
            f"commit refused: _indices/{index.uuid}/ does not hold index {index.name!r}'s file(s) {missing[:5] or '(none present)'} at their sizes"
        )


def _refuse_an_index_that_does_not_open(proposed: lance.LanceDataset, index: _AddedIndex) -> None:
    """The index opens when its statistics are read.

    Lance's own words are left out of the refusal, since they can hold the store's address.
    """
    try:
        proposed.stats.index_stats(index.name)
    except OSError as exc:
        if reads_as_store_outage(exc):
            raise ServiceUnavailableError(f"the object store did not answer opening index {index.name!r}, so nothing was committed") from exc
        raise InvalidInputError(f"commit refused: index {index.name!r} does not open; its files are not an index Lance can read, so build it again") from exc

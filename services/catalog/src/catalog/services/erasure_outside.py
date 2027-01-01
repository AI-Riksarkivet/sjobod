"""Looks for the data of an erased subject outside the table's own files, which no step of an erasure deletes."""

import logging
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import cast

import lance
import pyarrow as pa
import pyarrow.fs as pafs
from lance_namespace import ServiceUnavailableError

from catalog.core.blobs import EXTERNAL_KIND, blob_descriptors, holds_blob
from catalog.core.expression_reads import rows_a_batch_building
from catalog.core.scan_bounds import columns_at, row_width, rows_a_batch
from catalog.services.erasure_history import History, Reference, inside_table, ref_label
from catalog.services.erasure_probe import Predicate, holds_a_match, some_of
from catalog.services.erasure_report import ErasureReport, SurfaceResult
from lakehouse.lancekit import branch_layout
from lakehouse.storage.objectfs import fs_and_base
from lakehouse.storage.options import StorageOptions
from lakehouse.storage.outage import reads_as_store_outage
from lakehouse.table_paths import store_place


log = logging.getLogger(__name__)


def record_outside(report: ErasureReport, history: History, refs: Sequence[str | None], *, predicate: Predicate, storage_options: StorageOptions) -> None:
    """Report the subject's data outside the table's own files, which no step of the erasure deletes.

    - `external_base:<name>`: files that an external blob value points at.
    - `data_base:<name>`: data files in a base outside the table, with the subject in any column that was the predicate's.
    - `mem_wal`: rows written to a MemWAL shard that are not merged into the table yet. Its files are not searched, so
      any file there is reported. Never delete one: the writers use the files to exclude each other.

    Every version is read, with its deleted rows, since the newest one may no longer name the files.

    Raises:
        ServiceUnavailableError: The store did not answer for a version.
    """
    held: dict[str, set[str]] = {}
    for ref in refs:
        try:
            for surface, locations in _held_on_ref(history, ref, predicate):
                held.setdefault(surface, set()).update(locations)
        except Exception as exc:  # one ref's failure must not hide the others
            log.warning("erasure_bases_unread", extra={"table": report.table, "ref": ref_label(ref), "error_type": type(exc).__name__})
            if reads_as_store_outage(exc):  # the cleanup could delete the last version that names such a file
                raise ServiceUnavailableError(f"the store did not answer for the versions of {ref_label(ref)}, so nothing was deleted: verify again") from exc
            detail = "which files outside the table the subject's rows name could not be read"
            report.surfaces.append(SurfaceResult(surface=f"bases:{ref_label(ref)}", outcome="failed", detail=detail))
    for surface, locations in sorted(held.items()):
        detail = (
            f"{len(locations)} files under this base hold the subject's bytes, or cannot be proved free of them, and nothing in the erasure "
            f"rewrites or deletes them: {some_of(locations)}"
        )
        report.surfaces.append(SurfaceResult(surface=surface, outcome="held", detail=detail))
    try:
        shards = _mem_wal_objects(store_place(history.cold.uri), storage_options)
    except Exception as exc:  # noqa: BLE001
        log.warning("erasure_mem_wal_unlisted", extra={"table": report.table, "error_type": type(exc).__name__})
        report.surfaces.append(SurfaceResult(surface="mem_wal", outcome="failed", detail="the table's MemWAL directories could not be listed"))
        return
    if shards:
        detail = (
            f"the MemWAL holds {sum(shards.values())} objects across shards {sorted(shards)}: WAL entries and flushed generations this "
            "erasure neither rewrites nor verifies, so the subject may sit there and reach the base on the next merge"
        )
        report.surfaces.append(SurfaceResult(surface="mem_wal", outcome="held", detail=detail))


def _held_on_ref(history: History, ref: str | None, predicate: Predicate) -> Iterator[tuple[str, set[str]]]:
    """Yield what `_held_outside` finds in each version of a ref."""
    for version in sorted(history.versions(ref)):
        yield from _held_outside((ref, version), history, predicate).items()


def _held_outside(reference: Reference, history: History, predicate: Predicate) -> dict[str, set[str]]:
    """Map each surface to the files outside the table that have the subject's data in one version."""
    handle = history.cold.checkout_version(reference)
    bases = {int(base_id): base for base_id, base in handle.base_paths().items()}
    root = str(handle.uri)
    held: dict[str, set[str]] = {}
    foreign: list[tuple[lance.LanceFragment, list[tuple[lance.DatasetBasePath, str]]]] = []
    for fragment in handle.get_fragments():
        named = [(bases[file.base_id], file.path) for file in fragment.data_files() if file.base_id is not None]
        if outside := [(base, path) for base, path in named if not base.is_dataset_root and not inside_table(str(base.path), root)]:
            foreign.append((fragment, outside))
    if foreign:
        head = history.head(reference[0])
        scanned = history.columns.lacks_only_later_fields(handle, head, ref=reference[0])
        try:
            found = {int(fragment.fragment_id) for fragment, _ in foreign if scanned and holds_a_match(fragment, predicate)}
        except ValueError:  # how Lance refuses a predicate that needs a field the version lacks
            if history.columns.reads_the_same(handle, head, ref=reference[0]):
                raise
            scanned, found = False, set()
        found |= history.columns.judge(handle, head, ref=reference[0], scanned=scanned, gone=history.listing.gone).fragments
        holding = [outside for fragment, outside in foreign if int(fragment.fragment_id) in found]
        for base, path in [named for outside in holding for named in outside]:
            held.setdefault(f"data_base:{_base_label(base)}", set()).add(f"{str(base.path).rstrip('/')}/{path}")
    if columns := [field.name for field in handle.schema if holds_blob(field)]:
        for descriptor in _scanned_descriptors(handle, _rows_with_blobs(handle, history, predicate, ref=reference[0], columns=columns), columns):
            if (external := _external_location(descriptor, bases)) is not None:
                held.setdefault(external[0], set()).add(external[1])
    return held


def _rows_with_blobs(
    handle: lance.LanceDataset, history: History, predicate: Predicate, *, ref: str | None, columns: Sequence[str]
) -> Iterator[pa.RecordBatch]:
    """Yield the subject's rows in one version, deleted ones included, with the blob columns.

    Every row counts of a fragment that has the subject in an old column, or that cannot be proved free of them.
    """
    head = history.head(ref)
    scanned = history.columns.lacks_only_later_fields(handle, head, ref=ref)
    # The predicate's columns are read for the reason that `matching_rows` gives. With late materialization, Lance also
    # refuses to include deleted rows for a blob inside a list (pylance 13.0.0).
    read = list(dict.fromkeys([*columns, *columns_at(handle.schema, predicate.built.copies)]))
    try:
        rows = handle.scanner(
            columns=read,
            filter=predicate.sql,
            include_deleted_rows=True,
            with_row_id=True,
            use_scalar_index=False,
            late_materialization=False,
            batch_size=rows_a_batch_building(handle, "predicate", [predicate.built], read_bytes=row_width(handle, read).plain),
        ).to_table()
    except ValueError:
        # Lance refuses a predicate that needs a column or a field the version lacks, and reports a lost file with the same
        # error (pylance 15.0.0). Which payloads the rows of a lost file named is unknown.
        if history.columns.reads_the_same(handle, head, ref=ref):
            raise
        old = history.columns.judge(handle, head, ref=ref, scanned=False, gone=history.listing.gone)
        if old.lost:
            raise
    else:
        yield from rows.to_batches()
        old = history.columns.judge(handle, head, ref=ref, scanned=scanned, gone=history.listing.gone)
    at_once = rows_a_batch(row_width(handle, columns).plain)
    for fragment in handle.get_fragments():
        if int(fragment.fragment_id) in old.fragments:
            yield from fragment.scanner(columns=list(columns), include_deleted_rows=True, with_row_id=True, batch_size=at_once).to_batches()


def _scanned_descriptors(handle: lance.LanceDataset, batches: Iterable[pa.RecordBatch], columns: Sequence[str]) -> Iterator[dict[str, object]]:
    declared = {column: handle.schema.field(column) for column in columns}
    for batch in batches:
        for column, field in declared.items():
            for value in batch.column(column).to_pylist():
                yield from (descriptor for _, _, descriptor in blob_descriptors(value, field))


def _external_location(descriptor: dict[str, object], bases: Mapping[int, lance.DatasetBasePath]) -> tuple[str, str] | None:
    """Return the surface and location of an external blob, or `None` for a blob in the table's own files."""
    if descriptor.get("kind") != EXTERNAL_KIND or not descriptor.get("blob_uri"):
        return None
    if base := bases.get(int(cast(int, descriptor.get("blob_id")) or 0)):
        return f"external_base:{_base_label(base)}", f"{str(base.path).rstrip('/')}/{descriptor['blob_uri']}"
    return "external_base:absolute", str(descriptor["blob_uri"])


def _base_label(base: lance.DatasetBasePath) -> str:
    return str(getattr(base, "name", None) or base.path)


def _mem_wal_objects(root: str, storage_options: StorageOptions) -> dict[str, int]:
    """Count the files of each MemWAL shard, as `<directory>/<shard>`."""
    fs, base = fs_and_base(root, storage_options)
    counts: dict[str, int] = {}
    for directory in fs.get_file_info(pafs.FileSelector(base, allow_not_found=True)):
        if directory.type != pafs.FileType.Directory or not branch_layout.is_mem_wal_dir(directory.base_name):
            continue
        for info in fs.get_file_info(pafs.FileSelector(directory.path, recursive=True, allow_not_found=True)):
            if info.type == pafs.FileType.File:
                shard = f"{directory.base_name}/{info.path[len(directory.path) + 1 :].split('/', 1)[0]}"
                counts[shard] = counts.get(shard, 0) + 1
    return counts

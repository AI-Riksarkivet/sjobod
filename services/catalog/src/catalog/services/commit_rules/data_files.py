"""The rules on the data files a staged commit adds, and on those the table already holds."""

from collections.abc import Iterator, Sequence
from functools import partial
from typing import Final

import lance
from lance.fragment import DataFile, RowIdMeta
from lance_namespace import ConcurrentModificationError, InvalidInputError

from catalog.core import table_objects
from catalog.core.scan_bounds import rows_a_batch_reading
from catalog.services import client_fragments
from catalog.services.commit_rules.judged import Judged, version_named
from lakehouse.lancekit import features
from lakehouse.records import base_registry


def refuse_foreign_file_versions(version: Judged) -> None:
    """Every added data file has the table's file version; another would set reader flag 256, which nothing removes."""
    added = [data_file for _, data_file in version.split.added_files]
    reason = features.describe_foreign_data_file_versions(version.proposed.data_storage_version, added)
    if reason is not None:
        raise InvalidInputError(f"commit refused: {reason}")


#: The field id Lance puts over a column of a data file that a newer file of the fragment replaced
#: (`lance_docs/lance/format/table/index.md` § Data Evolution).
_REPLACED: Final = -2


def refuse_changed_held_files(version: Judged) -> None:
    """A fragment the commit keeps names the files it had, described as they were, and those the commit adds.

    A footer cannot settle this, since it names the columns as they were when the file was written. So a held file is
    compared with what the followed version says of it, and the columns read from held files are judged by field id.
    """
    if version.current is None or version.staged.operation == "Restore":
        return
    added = {data_file.path for _, data_file in version.split.added_files}
    for before, after in version.split.kept:
        if after.physical_rows != before.physical_rows:
            raise InvalidInputError(f"commit refused: fragment {after.id} has physical_rows={before.physical_rows}, and the commit says {after.physical_rows}")
        # No Lance operation renumbers the rows of a fragment it keeps (pylance 15.0.0), and an index finds rows by these ids.
        if _json_of(after.row_id_meta) != _json_of(before.row_id_meta):
            raise InvalidInputError(f"commit refused: the commit gives the rows of held fragment {after.id} other stable row ids; a row keeps its id")
        held = {data_file.path: data_file for data_file in before.files}
        for data_file in after.files:
            if (was := held.get(data_file.path)) is not None:
                _refuse_a_changed_description(after.id, was, data_file)
            elif data_file.path not in added:
                raise InvalidInputError(f"commit refused: fragment {after.id} names data file {data_file.path!r}, which the table holds in another fragment")
        if len({data_file.path for data_file in after.files}) < len(after.files):
            raise InvalidInputError(f"commit refused: fragment {after.id} names one data file twice")
    refuse_false_sizes(version, version.split.kept)
    if version.split.kept:
        before_shapes, after_shapes = client_fragments.field_shapes(version.followed), client_fragments.field_shapes(version.proposed)
        _refuse_changed_types(before_shapes, after_shapes)
        _refuse_a_dropped_field_id(version, brought=after_shapes.keys() - before_shapes.keys())
        _refuse_an_emptied_column(version, after_shapes)
        _refuse_not_null_over_nulls(version, before_shapes, after_shapes)


def _json_of(row_ids: RowIdMeta | None) -> str | None:
    return None if row_ids is None else row_ids.json()


def _refuse_a_changed_description(fragment_id: int, held: DataFile, named: DataFile) -> None:
    """The commit describes a held data file as the table does, but for a replaced column. `refuse_false_sizes` judges its size."""
    where = f"commit refused: fragment {fragment_id} holds data file {held.path!r}"
    if len(named.fields) != len(held.fields) or any(now not in (was, _REPLACED) for was, now in zip(held.fields, named.fields, strict=False)):
        raise InvalidInputError(
            f"{where} with field ids {held.fields}, and the commit says {named.fields}; a held file's field id may only become {_REPLACED}, for a column "
            "that another file of the fragment now holds"
        )
    for name in ("column_indices", "file_major_version", "file_minor_version", "base_id"):
        was, now = getattr(held, name), getattr(named, name)
        if now != was:
            raise InvalidInputError(f"{where} with {name}={was}, and the commit says {now}")
    if named.file_metadata_size_bytes != held.file_metadata_size_bytes:
        raise InvalidInputError(f"{where} with file_metadata_size_bytes={held.file_metadata_size_bytes}, and the commit says {named.file_metadata_size_bytes}")


def refuse_false_sizes(version: Judged, kept: Sequence[tuple[lance.FragmentMetadata, lance.FragmentMetadata]]) -> None:
    """A held file keeps the size the table knew, and a size given to one that had none is the object's own.

    Lance fills such a size in with any commit (pylance 15.0.0), and finds the file's footer by it from then on.
    """
    learned: list[DataFile] = []
    for before, after in kept:
        known = {data_file.path: data_file.file_size_bytes for data_file in before.files}
        for data_file in after.files:
            if data_file.path not in known or data_file.file_size_bytes == (size := known[data_file.path]):
                continue
            if size is not None:
                raise InvalidInputError(
                    f"commit refused: fragment {after.id} holds data file {data_file.path!r} with file_size_bytes={size}, and the commit says "
                    f"{data_file.file_size_bytes}"
                )
            learned.append(data_file)
    if not learned:
        return
    bases = version.proposed.base_paths()
    own = f"{version.staged.location.rstrip('/')}/data"

    def directory(base_id: int | None) -> str:
        if base_id is None:
            return own
        base = bases[base_id]
        return f"{base.path.rstrip('/')}/data" if base.is_dataset_root else base.path.rstrip("/")

    sizes = table_objects.object_sizes([f"{directory(data_file.base_id)}/{data_file.path}" for data_file in learned], so=version.so)
    for data_file, size in zip(learned, sizes, strict=True):
        if data_file.file_size_bytes != size:
            raise InvalidInputError(
                f"commit refused: the commit says file_size_bytes={data_file.file_size_bytes} of held data file {data_file.path!r}, which has {size}"
            )


type _Shapes = dict[int, client_fragments.FieldShape]


def _refuse_changed_types(before: _Shapes, after: _Shapes) -> None:
    """A field id that both versions have stands for the same type in the same place, since held files are read by it.

    Lance gives a column a new id when its type changes, and writes it to a new file.
    """
    for field_id, now in after.items():
        was = before.get(field_id)
        if was is not None and (was.type, was.parent) != (now.type, now.parent):
            raise InvalidInputError(
                f"commit refused: field id {field_id} is {was.path!r} of type {was.type}, and the commit makes it {now.path!r} of type {now.type} while the "
                "table keeps files written under it; change a type with alter_columns, which writes the column again under a new id"
            )


def _refuse_a_dropped_field_id(version: Judged, *, brought: set[int]) -> None:
    """No field id that the commit brings into the schema is one a held file still carries.

    A dropped column stays in its files, and its type is no longer known. Lance gives an added column an id above every one
    the fragments carry (pylance 15.0.0).
    """
    for before, after in version.split.kept:
        held = {data_file.path for data_file in before.files}
        carried = sorted(brought & {field_id for data_file in after.files if data_file.path in held for field_id in data_file.fields})
        if carried:
            raise InvalidInputError(
                f"commit refused: field id(s) {carried[:5]} belong to a column that was dropped, and fragment {after.id} still holds its values; add the "
                "column under a new id, or restore a version that has it"
            )


def _refuse_an_emptied_column(version: Judged, shapes: _Shapes) -> None:
    """Every column the version has that a kept fragment's files held is still in one of them. Lance reads a missing one as null."""
    for before, after in version.split.kept:
        left = {field_id for data_file in after.files for field_id in data_file.fields}
        emptied = sorted({field_id for data_file in before.files for field_id in data_file.fields if field_id in shapes} - left)
        if emptied:
            raise InvalidInputError(
                f"commit refused: fragment {after.id} held a value for field id(s) {emptied[:5]} ({shapes[emptied[0]].path!r}), and no data file of it does "
                "after the commit; keep the file that holds the column, or write the column to a new one"
            )


def _refuse_not_null_over_nulls(version: Judged, before: _Shapes, after: _Shapes) -> None:
    """A field that turns not nullable has no null in the rows the table holds, as Lance's own `alter_columns` checks.

    Lance does not reach a field inside a list or a map, so that one stays nullable (pylance 15.0.0).
    """
    closed = [shape for field_id, shape in before.items() if shape.nullable and field_id in after and not after[field_id].nullable]
    if not closed:
        return
    kept = {metadata.id for metadata, _ in version.split.kept}
    fragments = [fragment for fragment in version.followed.get_fragments() if fragment.fragment_id in kept]
    for shape in closed:
        if shape.sql is None:
            raise InvalidInputError(f"commit refused: the commit makes {shape.path!r} not nullable, and a field inside a list or a map stays nullable")
        # Asked of the version it follows, since a scan of the new one takes it at its word that there is no null.
        batch_rows = rows_a_batch_reading(version.followed, shape.sql)
        nulls = version.followed.scanner(columns=[], with_row_id=True, filter=f"{shape.sql} IS NULL", limit=1, fragments=fragments, batch_size=batch_rows)
        if nulls.to_table().num_rows:
            raise InvalidInputError(f"commit refused: the commit makes {shape.path!r} not nullable, and the table holds a null there; fill it first")


def refuse_forged_files(version: Judged) -> None:
    """Every added data file is named once, exists with its declared size, and has a footer that agrees with its fragment.

    A `Restore` is left out: it brings back files of an older version, and
    `operations._refuse_a_restore_of_something_else` compares them with that version.
    """
    added = version.split.added_files
    if not added or version.staged.operation == "Restore":
        return
    for metadata, data_file in added:
        client_fragments.refuse_a_malformed_data_file(metadata.id, data_file)
    paths = [data_file.path for _, data_file in added]
    if len(set(paths)) < len(paths):
        raise InvalidInputError("commit refused: one data file is named twice; every field id it carries would be minted again")
    location, so = version.staged.location, version.so
    table_objects.verify_fragment_data_files(
        location, so, [{"files": [{"path": data_file.path, "file_size_bytes": data_file.file_size_bytes}]} for _, data_file in added]
    )
    client_fragments.verify_against_footers(
        location, so, added, table=version.proposed, earlier=_versions_a_late_writer_opened(version), since=partial(_versions_since, version)
    )


#: Operations that add files and leave the columns as they are, so that another writer may have changed those meanwhile.
_KEEPS_THE_COLUMNS: Final = frozenset({"Append", "Update", "DataReplacement", "DataOverlay", "Rewrite"})

#: How many versions back a writer's files may have been written. Each is one manifest to read.
_MOST_VERSIONS_LATE: Final = 100

#: How many versions may lie between the one a writer's files were written under and its commit. Each is one manifest to read.
_MOST_VERSIONS_SINCE: Final = 1000


def _versions_a_late_writer_opened(version: Judged) -> Iterator[lance.LanceDataset]:
    """The versions whose columns the commit's files may have been written under, newest first.

    An `Append` states the version its writer opened, which comes first. An `Update` states the one it was rebased onto, and
    nothing in it says which one its writer opened (pylance 15.0.0), so the ones before are tried too.
    """
    if version.staged.operation not in _KEEPS_THE_COLUMNS:
        return
    newest = min(version.staged.transaction.read_version, version.staged.version - 1)
    for number in range(newest, max(newest - _MOST_VERSIONS_LATE, 0), -1):
        if (opened := version_named(version, number)) is not None:
            yield opened


def _versions_since(version: Judged, opened: int) -> Iterator[lance.LanceDataset | None]:
    """The versions between `opened` and the commit, with `None` for one that does not open.

    Raises:
        ConcurrentModificationError: There are more than `_MOST_VERSIONS_SINCE`. None was read.
    """
    since = range(opened + 1, version.staged.version)
    if len(since) > _MOST_VERSIONS_SINCE:
        raise ConcurrentModificationError(
            f"commit refused: a column was renamed or dropped since the files were written, {len(since)} versions ago; open the table again and retry"
        )
    for number in since:
        yield version_named(version, number)


def refuse_unverified_blobs(version: Judged, external_bases: Sequence[base_registry.RecordedBase]) -> None:
    """Every blob that an added data file points to exists, under the table's location or one of `external_bases`.

    A `Restore` is left out as in `refuse_forged_files`.
    """
    columns = client_fragments.blob_columns(version.proposed)
    if not columns or not version.split.added_files or version.staged.operation == "Restore":
        return
    client_fragments.verify_blob_sidecars(
        version.proposed,
        version.split.added_files,
        columns,
        external_bases=external_bases,
        object_sizes=partial(table_objects.object_sizes, so=version.so),
        sidecar_sizes=partial(table_objects.data_object_sizes, version.staged.location, so=version.so),
    )

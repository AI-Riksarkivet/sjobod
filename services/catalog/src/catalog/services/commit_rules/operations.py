"""What each operation of a staged commit may change, once the files it adds are known to be sound."""

import json
from collections.abc import Callable
from typing import Final

import lance
from lance_namespace import InvalidInputError

from catalog.core import manifest_bytes
from catalog.core.vending import described_fields
from catalog.services import client_fragments, maintenance, row_digests, row_versions
from catalog.services.commit_rules import data_files
from catalog.services.commit_rules.judged import Judged, committed_manifest, fields_by_file, index_uuids, says_it_changes_no_value, version_named


def _fragment_json(fragment: lance.FragmentMetadata, *, without: frozenset[str] = frozenset()) -> str:
    """A fragment's metadata as text, to compare two versions of it.

    Its files' sizes are left out, since Lance fills in one the table did not know with any commit.
    `data_files.refuse_false_sizes` judges the sizes of held files, and this function's callers do not.
    """
    held = {key: value for key, value in fragment.to_json().items() if key not in without}
    if "files" in held:
        held["files"] = [{key: value for key, value in data_file.items() if key != "file_size_bytes"} for data_file in held["files"]]
    return json.dumps(held, sort_keys=True)


def _fragments_by_id(dataset: lance.LanceDataset) -> dict[int, str]:
    return {fragment.fragment_id: _fragment_json(fragment.metadata) for fragment in dataset.get_fragments()}


def _refuse_changed_data(version: Judged) -> None:
    """The commit changes no fragment, no column and no schema metadata."""
    before, after = _fragments_by_id(version.followed), _fragments_by_id(version.proposed)
    changed = sorted(fid for fid in before.keys() | after.keys() if before.get(fid) != after.get(fid))
    if changed:
        raise InvalidInputError(f"commit refused: a {version.staged.operation} changes no fragment, and this one changes fragment(s) {changed[:5]}")
    _refuse_a_changed_schema(version, version.followed)


def _refuse_a_changed_schema(version: Judged, before: lance.LanceDataset) -> None:
    """The columns, their field ids and the schema metadata are those of `before`.

    The ids are compared too: two columns of one type that trade ids trade their values, and Arrow's schema shows none.
    """
    after = version.proposed
    if not after.schema.equals(before.schema, check_metadata=True) or client_fragments.field_shapes(after) != client_fragments.field_shapes(before):
        raise InvalidInputError(f"commit refused: a {version.staged.operation} changes no column and no schema metadata")


def _refuse_a_restore_of_something_else(version: Judged) -> None:
    """A `Restore` holds the fragments, the schema and the indices of the version it names.

    Its files are not compared with their footers: they may name a column as it was called when they were written. Its
    indices were judged when that version was committed, and Lance writes their section again byte for byte (pylance 15.0.0).
    """
    operation = version.staged.transaction.operation
    if not isinstance(operation, lance.LanceOperation.Restore):
        raise InvalidInputError("commit refused: the transaction is not the Restore it says it is")
    restored = version_named(version, operation.version)
    if restored is None:
        raise InvalidInputError(f"commit refused: the Restore names version {operation.version}, which the table does not have")
    before, after = _fragments_by_id(restored), _fragments_by_id(version.proposed)
    changed = sorted(fid for fid in before.keys() | after.keys() if before.get(fid) != after.get(fid))
    if changed:
        raise InvalidInputError(
            f"commit refused: a Restore holds the fragments of the version it names, {operation.version}, and fragment(s) {changed[:5]} are not as it has them"
        )
    _refuse_a_changed_schema(version, restored)
    held = {fragment.fragment_id: fragment.metadata for fragment in restored.get_fragments()}
    data_files.refuse_false_sizes(version, [(held[fragment.fragment_id], fragment.metadata) for fragment in version.proposed.get_fragments()])
    if version.staged.index_section != manifest_bytes.index_section(committed_manifest(version.staged.location, version.so, operation.version)):
        raise InvalidInputError(f"commit refused: a Restore holds the indices of the version it names, {operation.version}, and this one lists others")


def _refuse_a_reservation_beyond_the_table(version: Judged) -> None:
    """A `ReserveFragments` changes nothing but `max_fragment_id`, and reserves at most one id for each row of the table.

    A rewrite cannot need more ids than there are rows. Without the limit one commit could use up all fragment ids, which
    end at 2^32 - 1, and leave a table nobody can write to.
    """
    _refuse_changed_data(version)
    if index_uuids(version.proposed) != index_uuids(version.followed):
        raise InvalidInputError("commit refused: a ReserveFragments adds or removes no index")
    held = (version.held.max_fragment_id if version.held is not None else None) or 0
    reserved = (version.staged.max_fragment_id or 0) - held
    rows = sum(fragment.metadata.physical_rows or 0 for fragment in version.followed.get_fragments())
    if not 1 <= reserved <= rows:
        raise InvalidInputError(f"commit refused: a ReserveFragments reserves between 1 and the table's {rows} rows of fragment ids, not {reserved}")


def _refuse_a_rewrite_that_changes_rows(version: Judged) -> None:
    """A `Rewrite` replaces whole fragments with new ones that hold exactly their live rows.

    Lance does not check this: it commits a rewrite that loses rows or writes them twice (pylance 13).
    """
    before, after = _fragments_by_id(version.followed), _fragments_by_id(version.proposed)
    in_place = sorted(fid for fid in before.keys() & after.keys() if before[fid] != after[fid])
    if in_place:
        raise InvalidInputError(f"commit refused: a Rewrite replaces fragments whole, and this one changes fragment(s) {in_place[:5]} in place")
    reused = [metadata.id for metadata in version.split.new if metadata.deletion_file is not None or metadata.overlays]
    if reused:
        raise InvalidInputError(f"commit refused: a Rewrite writes its fragments afresh, and new fragment(s) {reused[:5]} carry a deletion file or an overlay")
    _refuse_a_changed_schema(version, version.followed)
    _refuse_rows_not_carried(version, replaced=before.keys() - after.keys(), written=after.keys() - before.keys(), columns=version.followed.schema.names)
    maintenance.require_compactable(version.followed, version.staged.table_location, version.so)


def _refuse_a_replacement_that_changes_values(version: Judged) -> None:
    """A `DataReplacement` that says `data_change=False` replaces files and changes no value.

    Lance takes its word: it keeps the replaced columns' indices and the rows' last-updated versions, so an index would
    answer with the old values (`lance_docs/lance/format/table/transaction.md` § DataReplacement). pylance reads a
    transaction that leaves the field out as `True` (15.0.0), as the format does.
    """
    if not says_it_changes_no_value(version):
        return
    _refuse_a_changed_schema(version, version.followed)
    without_files = frozenset({"files"})
    beyond = sorted(
        after.id for before, after in version.split.kept if _fragment_json(before, without=without_files) != _fragment_json(after, without=without_files)
    )
    if beyond or version.split.new or len(version.split.kept) != len(version.followed.get_fragments()):
        raise InvalidInputError(
            f"commit refused: a DataReplacement with data_change=False replaces data files alone, and this one changes the table's fragments {beyond[:5]}"
        )
    replaced: set[int] = set()
    field_ids: set[int] = set()
    for before, after in version.split.kept:
        if moved := fields_by_file(before) ^ fields_by_file(after):
            replaced.add(after.id)
            field_ids |= {field_id for _, field_id in moved}
    shapes = client_fragments.field_shapes(version.followed)
    touched = {shapes[field_id].path.partition(".")[0] for field_id in field_ids if field_id in shapes}
    columns = [name for name in version.followed.schema.names if name in touched]
    _refuse_rows_not_carried(version, replaced=replaced, written=replaced, columns=columns)


def _refuse_rows_not_carried(version: Judged, *, replaced: set[int], written: set[int], columns: list[str]) -> None:
    """The `written` fragments hold the live rows of the `replaced` ones with the same values in `columns`. Reads all of both.

    A `Rewrite` keeps both versions of each row too. Only a refused commit is read again, to say what is wrong with it.
    """
    stable, rewrites = version.proposed.has_stable_row_ids, version.staged.operation == "Rewrite"
    operation = version.staged.operation if rewrites else "DataReplacement with data_change=False"

    def rows(names: list[str]) -> row_digests.Comparison:
        return row_digests.compared(
            row_digests.Rows(dataset=version.followed, fragment_ids=replaced, columns=names),
            row_digests.Rows(dataset=version.proposed, fragment_ids=written, columns=names),
        )

    versions = [row_versions.CREATED, row_versions.LAST_UPDATED] if stable and rewrites else []
    found = rows([*columns, *versions])
    if found.same:
        return
    if found.before != found.after or (stable and not rows([]).same):
        raise InvalidInputError(
            f"commit refused: a {operation} carries exactly the live rows of the fragments it replaces; they hold {found.before} row(s) and the "
            f"fragments it writes {found.after}{', not all of them the same' if found.before == found.after else ''}"
        )
    if versions and rows(columns).same:
        raise InvalidInputError(
            f"commit refused: a {operation} keeps the versions each row was created and last updated at, and this one states others; leave the row version "
            "metadata out of a fragment you describe yourself, and Lance fills it in"
        )
    raise InvalidInputError(f"commit refused: a {operation} keeps the values of every row it carries, and this one changes some of its {found.after} row(s)")


def _refuse_a_stale_metadata_update(version: Judged) -> None:
    """An update planned on an older version undoes no newer change and names the fields it was planned for.

    Lance commits a replacement over the change of another client, and names a field by an id that an overwrite may have
    given to another field (pylance 15.0.0, fixed in v17.0.0-beta.3 and v17.0.0-beta.5).
    """
    operation, number = version.staged.transaction.operation, version.staged.transaction.read_version
    if not isinstance(operation, lance.LanceOperation.UpdateConfig):
        raise InvalidInputError("commit refused: the transaction is not the UpdateConfig it says it is")
    if number == version.staged.version - 1:
        return
    read, followed = version_named(version, number), version.followed
    replaced = {
        "config": (operation.config_updates, lambda table: table.config()),
        "table metadata": (operation.table_metadata_updates, lambda table: table.metadata),
        "schema metadata": (operation.schema_metadata_updates, lambda table: table.schema_metadata),
    }
    for what, (update, held) in replaced.items():
        if update is not None and update.replace and (read is None or held(read) != held(followed)):
            raise InvalidInputError(
                f"commit refused: it replaces the {what} of version {number}, which has changed since: open the table again and send it anew"
            )
    if not operation.field_metadata_updates:
        return
    planned = {} if read is None else described_fields(read)
    present = described_fields(followed)
    for field, update in operation.field_metadata_updates.items():
        then, now = planned.get(field), present.get(field)
        if then is None or now is None or then[0] != now[0] or (update.replace and then != now):
            raise InvalidInputError(
                f"commit refused: it describes a field as version {number} had it, which has changed since: open the table again and send it anew"
            )


#: The extra rule of an operation, applied once the added files are known to be sound.
_OPERATION_RULES: Final[frozendict[str, Callable[[Judged], None]]] = frozendict(
    {
        "ReserveFragments": _refuse_a_reservation_beyond_the_table,
        "CreateIndex": _refuse_changed_data,
        "Rewrite": _refuse_a_rewrite_that_changes_rows,
        "DataReplacement": _refuse_a_replacement_that_changes_values,
        "Restore": _refuse_a_restore_of_something_else,
        "UpdateConfig": _refuse_a_stale_metadata_update,
    }
)


def refuse_beyond_the_operation(version: Judged) -> None:
    if (rule := _OPERATION_RULES.get(version.staged.operation)) is not None:
        rule(version)

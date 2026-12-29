"""What a staged commit may not change about its table: how it was created, its governed metadata, its config and its bases."""

import lance
from lance_namespace import InvalidInputError, UnsupportedOperationError

from catalog.core import formats, provenance_guard
from catalog.core.arrow_fields import field_at
from catalog.core.base_judge import BaseJudge, require_sanctioned_bases
from catalog.core.vending import labelled_fields
from catalog.services.commit_rules.judged import Judged
from lakehouse.lancekit import features
from lakehouse.lancekit.auto_cleanup import AUTO_CLEANUP_PREFIX
from lakehouse.lancekit.features import CREATE_FORMAT, table_file_format
from lakehouse.naming import PLATFORM_PREFIX


def refuse_changed_invariants(proposed: lance.LanceDataset, current: lance.LanceDataset | None) -> None:
    """A table is created with the file version and stable row ids of `CREATE_FORMAT`, and no commit changes them."""
    if current is None:
        chosen = table_file_format(proposed)
        missing = [
            *([f'data_storage_version="{CREATE_FORMAT.data_storage_version}"'] if chosen.data_storage_version != CREATE_FORMAT.data_storage_version else []),
            *(["enable_stable_row_ids=True"] if chosen.stable_row_ids != CREATE_FORMAT.stable_row_ids else []),
        ]
        if missing:
            raise InvalidInputError(
                f"commit refused: a table's first write needs {' and '.join(missing)}. The table's name is declared now, so "
                'write again with mode="append" or mode="overwrite"; mode="create" is refused.'
            )
        return
    if table_file_format(proposed) != table_file_format(current):
        raise InvalidInputError("commit refused: a commit may not change the table's data_storage_version or its stable row ids")


def refuse_changed_schema_governance(proposed: lance.LanceDataset, current: lance.LanceDataset | None, *, operation: str) -> None:
    """Reserved schema metadata, provenance and key columns, and `sjobod.*` field metadata stay as they were.

    Each is changed through an endpoint that asks for its own permission, which a commit would get around.

    Field metadata is compared by field id, so that a renamed field keeps its own. An `Overwrite` is compared by path,
    because Lance numbers the fields of its new schema by position.
    """
    after = proposed.schema
    reserved_after = {key: value for key, value in (after.metadata or {}).items() if provenance_guard.is_reserved_key(key)}
    if current is None:
        provenance_guard.refuse_reserved_keys(reserved_after, door="version/create")
        return
    before = current.schema
    reserved_before = {key: value for key, value in (before.metadata or {}).items() if provenance_guard.is_reserved_key(key)}
    if reserved_after != reserved_before:
        raise InvalidInputError("commit refused: reserved schema metadata (lineage.*, sjobod.*) is changed only through schema_metadata/update")
    for path in provenance_guard.protected_paths(before):
        kept, was = field_at(after, path), field_at(before, path)
        if kept is None or was is None or not kept.equals(was, check_metadata=True):
            raise InvalidInputError(f"commit refused: provenance or key column {path!r} is changed or dropped; it is kept by every commit")
    if operation == "Overwrite":
        relabelled = provenance_guard.field_labels(after) != provenance_guard.field_labels(before)
    else:
        relabelled = _labels_by_field_id(proposed) != _labels_by_field_id(current)
    if relabelled:
        raise InvalidInputError("commit refused: field metadata under sjobod.* is changed only through update_field_metadata")


def _labels_by_field_id(dataset: lance.LanceDataset) -> dict[int, dict[str, str]]:
    return {field_id: governed for field_id, (_path, governed) in labelled_fields(dataset).items()}


def refuse_config(proposed: lance.LanceDataset, current: lance.LanceDataset | None) -> None:
    """Refuse config that sets a feature flag, turns on auto-cleanup, steers compaction or changes a `sjobod.*` key."""
    after = dict(proposed.config())
    formats.refuse_flag_locking_keys([*after, *(proposed.schema.metadata or {})], door="commit refused")
    # With auto-cleanup on, Lance deletes old versions inside the next commit.
    armed = sorted(key for key in after if key.startswith(AUTO_CLEANUP_PREFIX))
    if armed:
        raise InvalidInputError(f"commit refused: manifest config arms Lance auto-cleanup ({armed}), which deletes versions inside a commit")
    if steering := formats.compaction_config_keys(after):
        raise InvalidInputError(
            f"commit refused: manifest config carries {steering}, which Lance would plan a compaction from in place of the table's maintenance policy"
        )
    before = dict(current.config()) if current is not None else {}
    if {k: v for k, v in after.items() if k.startswith(PLATFORM_PREFIX)} != {k: v for k, v in before.items() if k.startswith(PLATFORM_PREFIX)}:
        raise InvalidInputError("commit refused: sjobod.* table config is the catalog's own and is not changed by a commit")


def _bases_by_id(dataset: lance.LanceDataset) -> dict[int, tuple[str, bool, str | None]]:
    """The table's bases by the id a file names one with: two bases that trade ids send every such file to the other."""
    return {base_id: (base.path, base.is_dataset_root, base.name) for base_id, base in dataset.base_paths().items()}


def refuse_bases(version: Judged, judge: BaseJudge) -> None:
    """The table's bases are unchanged and permitted, and every added data file is under the table's own location."""
    refs = features.manifest_base_path_refs(version.proposed)
    if version.current is not None and _bases_by_id(version.proposed) != _bases_by_id(version.current):
        raise InvalidInputError("commit refused: a commit may not add, remove or repoint the table's bases")
    require_sanctioned_bases(version.staged.table_location, refs, judge=judge)
    if version.staged.operation == "Restore":
        # Its files are those of an older version of the table, which `operations._refuse_a_restore_of_something_else` compares.
        return
    based = [data_file.path for _, data_file in version.split.added_files if data_file.base_id is not None]
    if based:
        raise InvalidInputError(
            f"commit refused: {len(based)} added data file(s) resolve through a base, e.g. {based[:5]}; write them under the table's own data/"
        )


def refuse_added_feature_flags(proposed: lance.LanceDataset, current: lance.LanceDataset | None) -> None:
    """Refuse a commit that sets a feature flag the catalog does not support. A flag the table already has is accepted.

    `data_files.refuse_foreign_file_versions` runs before this one, because its error names the files that set flag 256.
    """
    reader, writer = features.manifest_feature_flags(proposed)
    if current is not None:
        held_reader, held_writer = features.manifest_feature_flags(current)
        reader, writer = reader & ~held_reader, writer & ~held_writer
    reason = features.describe_unsupported_flags(reader, writer)
    if reason is not None:
        raise UnsupportedOperationError(f"commit refused: {reason}")

"""The rules on the rows a staged commit brings, carries and deletes, and on the ids it gives them."""

from collections.abc import Generator, Iterator
from contextlib import contextmanager

import numpy as np
from lance_namespace import InvalidInputError, ServiceUnavailableError

from catalog.services import row_versions
from catalog.services.commit_rules.judged import Judged, deletions
from lakehouse.storage.outage import reads_as_store_outage


@contextmanager
def _reading_deletion_files(fragment_ids: set[int]) -> Generator[None]:
    """Refuse the commit when its fragments `fragment_ids` cannot be scanned beside the deletion files it gives them.

    Lance's own words are left out of the refusal, since they can hold the store's address.
    """
    try:
        yield
    except (OSError, ValueError) as exc:
        if reads_as_store_outage(exc):
            raise ServiceUnavailableError("the object store did not answer reading the commit's deletion files, so nothing was committed") from exc
        raise InvalidInputError(
            f"commit refused: a deletion file of fragment(s) {sorted(fragment_ids)[:5]} cannot be applied: it does not open, or it deletes a row past the "
            "fragment's physical_rows"
        ) from exc


def refuse_a_false_count_of_deleted_rows(version: Judged) -> None:
    """A fragment whose deletion file the commit writes or describes anew says how many rows that file deletes.

    Lance counts a table's rows by this number and does not check it (pylance 15.0.0).
    """
    if version.staged.operation == "Restore":
        return
    held = {before.id: deletions(before) for before, _ in version.split.kept}
    fragments = []
    said: dict[int, int] = {}
    for fragment in version.proposed.get_fragments():
        metadata = fragment.metadata
        if metadata.deletion_file is None or deletions(metadata) == held.get(metadata.id):
            continue
        fragments.append(fragment)
        # A count of 0 reads back as `None` (pylance 15.0.0), which its type does not say.
        said[metadata.id] = (metadata.physical_rows or 0) - (metadata.deletion_file.num_deleted_rows or 0)
    if not fragments:
        return
    live = dict.fromkeys(said, 0)
    with _reading_deletion_files(set(said)):
        for batch in version.proposed.scanner(columns=[], with_row_address=True, fragments=fragments).to_batches():
            # A row address is the fragment's id in its upper 32 bits.
            ids, counts = np.unique(batch.column("_rowaddr").to_numpy(zero_copy_only=False).astype(np.uint64) >> np.uint64(32), return_counts=True)
            for fragment_id, count in zip(ids.tolist(), counts.tolist(), strict=True):
                live[fragment_id] += count
    wrong = sorted(fragment_id for fragment_id, count in said.items() if live[fragment_id] != count)
    if wrong:
        raise InvalidInputError(f"commit refused: fragment(s) {wrong[:5]} state another number of deleted rows than their deletion files hold")


def refuse_malformed_new_fragments(version: Judged) -> None:
    """Every new fragment names a data file, and an appended one has no overlay or deletion file.

    Lance commits such fragments without an error, and an overlay can leave a table that does not open (pylance 12).
    """
    empty = [metadata.id for metadata in version.split.new if not metadata.files]
    if empty:
        raise InvalidInputError(f"commit refused: fragment(s) {empty[:5]} name no data file")
    if version.staged.operation != "Append" or version.current is None:
        return
    carrying = [metadata.id for metadata in version.split.new if metadata.overlays or metadata.deletion_file is not None]
    if carrying:
        raise InvalidInputError(f"commit refused: appended fragment(s) {carrying[:5]} carry an overlay or a deletion file, which an append never writes")


@contextmanager
def _reading_row_metadata(fragment_ids: set[int]) -> Generator[None]:
    """Refuse the commit when the row ids or row versions it gives its fragments `fragment_ids` do not decode."""
    try:
        yield
    except (OSError, ValueError) as exc:
        if reads_as_store_outage(exc):
            raise ServiceUnavailableError("the object store did not answer reading the commit's rows, so nothing was committed") from exc
        raise InvalidInputError(
            f"commit refused: the stable row ids or row versions of fragment(s) {sorted(fragment_ids)[:5]} cannot be read; leave the row metadata out of a "
            "fragment you describe yourself, and Lance fills it in"
        ) from exc


def refuse_false_rows(version: Judged) -> None:
    """No deleted row comes back, and a new row has a new id or the id of a row this commit takes out, as an update does.

    A row keeps the version it was created at, and its last updated one stays or becomes the version this commit makes. This
    compares the fragments and does not trust the operation's name, which the writer chooses: a restore could call itself an
    `Append` and so need only a writer's permission. An `Overwrite` needs more, and may write rows of an older version again.

    It must run after the added files are verified, since it holds a bit for each row they are said to have. A `Restore` is
    compared with the version it names, and a `Rewrite` with the rows it replaces.
    """
    operation, proposed = version.staged.operation, version.proposed
    if operation == "Restore" or not proposed.has_stable_row_ids:
        return
    if operation == "Rewrite":
        with _reading_row_metadata(version.new_ids):
            for _ in row_versions.read(proposed, version.new_ids):
                pass
        return
    if operation == "Overwrite" and version.split.kept:
        # Lance gives every fragment of an `Overwrite` a new id. The rows of one that is kept could share their ids with new rows.
        kept = [metadata.id for metadata, _ in version.split.kept]
        raise InvalidInputError(f"commit refused: an Overwrite replaces every fragment, and this one keeps fragment(s) {kept[:5]}")
    floor = version.held.next_row_id if version.held is not None else 0
    with _reading_row_metadata(version.new_ids):
        moved = row_versions.refuse_false_new_rows(
            proposed, version.new_ids, version=version.staged.version, floor=floor, ceiling=version.staged.next_row_id or 0
        )
    if version.current is None:
        return
    restated = {after.id for before, after in version.split.kept if row_versions.stated(before) != row_versions.stated(after)}
    # Only rows that moved must be looked for in the fragments they came from.
    sources = version.taken_from if len(moved.row_ids) else version.redeleted
    for gone in _rows_gone(version, sources | restated, restated=restated):
        moved.take(gone)
    if operation == "Overwrite":
        moved.refuse_unfound_created_before(version.staged.version)
    else:
        moved.refuse_unfound(floor=floor)


def _rows_gone(version: Judged, fragment_ids: set[int], *, restated: set[int]) -> Iterator[row_versions.RowVersions]:
    """The rows the commit takes out of the fragments. One it keeps gains no row and, if `restated`, no false version.

    Rows are compared by address, since a row deleted from a fragment by an update is live in another under the same id. A
    fragment that is kept keeps the id of each address, which `data_files.refuse_changed_held_files` has found.
    """
    stated_anew = np.array(sorted(restated), np.uint64)
    kept_fragments = fragment_ids & (version.redeleted | restated)
    for before, after in row_versions.side_by_side(row_versions.read(version.followed, fragment_ids), _read_again(version, kept_fragments)):
        if not row_versions.among(after.addresses, before.addresses).all():
            raise InvalidInputError("commit refused: rows a delete removed come back; restore a version through the restore door")
        kept = row_versions.among(before.addresses, after.addresses)
        if restated:
            was, now = (rows.where(row_versions.among(rows.fragment_ids, stated_anew)) for rows in (before.where(kept), after))
            row_versions.refuse_restated(was, now, version=version.staged.version)
        yield before.where(~kept)


def _read_again(version: Judged, fragment_ids: set[int]) -> Iterator[row_versions.RowVersions]:
    """The rows the commit leaves in the fragments `fragment_ids`, read beside the deletion files and row metadata it gives them."""
    with _reading_deletion_files(fragment_ids), _reading_row_metadata(fragment_ids):
        yield from row_versions.read(version.proposed, fragment_ids)


#: Operations whose new fragments have ids given out before: by an earlier version, or by a `ReserveFragments`.
_IDS_FROM_THE_PAST = frozenset({"Restore", "Rewrite"})


def refuse_false_counters(version: Judged) -> None:
    """The id counters never go down and rise by no more ids than the commit gives out, and a new fragment has a new id.

    The writer sets the counters in its manifest. One set too low would make a later write give two rows, or two
    fragments, the same id. One set too high leaves later writes no ids: fragment ids end at 2^32 - 1.
    """
    staged = version.staged
    # An unset counter means that no fragment id has been given out, so any fragment is beyond it.
    max_fragment_id = -1 if staged.max_fragment_id is None else staged.max_fragment_id
    beyond = sorted(fragment.fragment_id for fragment in version.proposed.get_fragments() if fragment.fragment_id > max_fragment_id)
    if beyond:
        raise InvalidInputError(f"commit refused: fragment(s) {beyond[:5]} have ids beyond the version's max_fragment_id {staged.max_fragment_id}")
    held_rows, held_fragments = (version.held.next_row_id, version.held.max_fragment_id) if version.held is not None else (0, None)
    if (staged.next_row_id or 0) < held_rows:
        raise InvalidInputError(f"commit refused: next_row_id falls from {held_rows} to {staged.next_row_id or 0}; it never falls")
    rows = sum(metadata.physical_rows or 0 for metadata in version.split.new)
    if (staged.next_row_id or 0) - held_rows > rows:
        raise InvalidInputError(f"commit refused: next_row_id rises from {held_rows} to {staged.next_row_id}, and the commit adds {rows} row(s)")
    given_out = held_fragments
    if given_out is None:
        given_out = max((metadata.id for metadata, _ in version.split.kept), default=-1)
    if staged.operation != "ReserveFragments" and max_fragment_id - given_out > len(version.split.new):
        raise InvalidInputError(
            f"commit refused: max_fragment_id rises from {held_fragments} to {max_fragment_id}, and the commit adds {len(version.split.new)} fragment(s)"
        )
    if held_fragments is None:
        return
    if max_fragment_id < held_fragments:
        raise InvalidInputError(f"commit refused: max_fragment_id falls from {held_fragments} to {staged.max_fragment_id}; it never falls")
    if staged.operation in _IDS_FROM_THE_PAST:
        return
    reused = sorted(metadata.id for metadata in version.split.new if metadata.id <= held_fragments)
    if reused:
        raise InvalidInputError(f"commit refused: new fragment(s) {reused[:5]} take ids the table has given out (up to {held_fragments})")

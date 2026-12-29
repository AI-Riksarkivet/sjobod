"""Checks one version of a table for the data of an erased subject: its rows, its old columns, its indexes and the delete that made it."""

import logging
from collections.abc import Collection
from enum import StrEnum

import lance
import pyarrow as pa
from lance_namespace import InvalidInputError
from pydantic import BaseModel, ConfigDict

from catalog.core.expression_bounds import Built, refuse_unbounded_expressions, share_a_value
from catalog.core.expression_meaning import refuse_misread_expressions
from catalog.core.expression_reads import matching_rows
from catalog.core.lance_refusals import ROW_COLUMNS
from catalog.services.erasure_columns import ColumnMissingError, OldValues
from catalog.services.erasure_history import History, Reference, StorageListing, index_segments, inside_table, version_name
from lakehouse.lancekit.absence import reads_as_absent
from lakehouse.process.supervision import is_fault
from lakehouse.storage.outage import reads_as_store_outage


log = logging.getLogger(__name__)


def _describe_misread(columns: pa.Schema, predicate: str) -> str | None:
    """Say how Lance would misread a predicate over these columns, or return `None` when it would not."""
    try:
        refuse_misread_expressions(columns, predicates=[("predicate", predicate)])
    except InvalidInputError as exc:
        return str(exc)
    return None


class Predicate(BaseModel):
    """The filter that matches the subject's rows, judged once for the many versions it is asked of."""

    model_config = ConfigDict(frozen=True)

    sql: str
    built: Built


def judged_predicate(predicate: str) -> Predicate:
    [built] = refuse_unbounded_expressions([("predicate", predicate)])
    if added := sorted(ROW_COLUMNS.intersection(path.casefold() for path in built.copies)):
        # A deleted row has no row id, and an address names another row after a compaction.
        raise InvalidInputError(f"an erasure predicate names the subject by the table's own columns, not by {added}")
    return Predicate(sql=predicate, built=built)


def judged_as_recorded(columns: pa.Schema, predicate: str) -> Predicate:
    judged = judged_predicate(predicate)
    if (misread := _describe_misread(columns, predicate)) is not None:
        raise InvalidInputError(
            f"{misread}. But this erasure takes only the predicate it was recorded with, and a column of it was given another type since: "
            "give the column its earlier type again, and verify again"
        )
    return judged


class Verdict(StrEnum):
    ANSWERS = "answers"
    HIDDEN = "hidden"
    REPLACED = "replaced"
    INDEXED = "indexed"
    RECORDED = "recorded"
    CLEAN = "clean"
    DANGLING = "dangling"
    UNREADABLE = "unreadable"


class Finding(BaseModel):
    """What the check of one version found."""

    verdict: Verdict
    #: What the job still has to do, where `erasure._OWED` cannot say it for every table.
    detail: str = ""
    #: What its files say of columns that a scan does not read.
    old: OldValues = OldValues()


def _unread(exc: BaseException) -> Finding:
    """What a version that could not be read is found to be. Another look helps only if the store did not answer."""
    detail = "could not be read because the store did not answer, so whether it holds the subject is unknown: verify again"
    return Finding(verdict=Verdict.UNREADABLE, detail=detail if reads_as_store_outage(exc) else "")


def _opened(reference: Reference, history: History, predicate: Predicate) -> tuple[lance.LanceDataset, lance.LanceDataset] | Finding:
    """Open a version and the newest one of its ref, or say why the predicate cannot be asked there."""
    try:
        handle, head = history.cold.checkout_version(reference), history.head(reference[0])
    except Exception as exc:  # noqa: BLE001
        log.warning("erasure_verify_failed", extra={"reference": version_name(reference), "error_type": type(exc).__name__})
        return _unread(exc)
    if _describe_misread(head.schema, predicate.sql) is not None:
        detail = "has a column of another type than main, with which Lance misreads the predicate: give the column main's type, or delete the branch"
        return Finding(verdict=Verdict.UNREADABLE, detail=detail)
    return handle, head


def probe(reference: Reference, history: History, predicate: Predicate) -> Finding:
    """Check one version: its data, fragment by fragment if it cannot be read whole, its old columns, its indexes, and what made it."""
    opened = _opened(reference, history, predicate)
    if isinstance(opened, Finding):
        return opened
    handle, head = opened
    unread: Finding | None = None
    try:
        if holds_a_match(handle, predicate):
            return Finding(verdict=Verdict.ANSWERS if answers_with_a_match(handle, predicate) else Verdict.HIDDEN)
        verdict = Verdict.CLEAN
    except BaseException as exc:  # a damaged file can make Lance panic
        if not is_fault(exc):
            raise
        log.warning("erasure_verify_failed", extra={"reference": version_name(reference), "error_type": type(exc).__name__})
        verdict, unread = None, _unread(exc)
    try:
        # Where the version lacks a column of the predicate, or has it with another type, a scan that found nothing proves
        # nothing: a value that a retype changed matches the predicate as it is now, and the old type may take the predicate and
        # not match. A field gained since is no such difference, but it may be why a scan failed.
        scanned = history.columns.reads_the_same(handle, head, ref=reference[0]) or (
            unread is None and history.columns.lacks_only_later_fields(handle, head, ref=reference[0])
        )
        if unread is not None and scanned:
            verdict = _probe_fragments(handle, reference[1], predicate, listing=history.listing)
            if verdict is Verdict.UNREADABLE:
                return unread
            if verdict not in {Verdict.CLEAN, Verdict.DANGLING}:
                return Finding(verdict=verdict)
        old = history.columns.judge(handle, head, ref=reference[0], scanned=scanned, gone=history.listing.gone)
    except ColumnMissingError as exc:
        return Finding(verdict=Verdict.UNREADABLE, detail=f"{exc}, which the predicate names: add the column again, or delete the branch")
    except BaseException as exc:
        if not is_fault(exc):
            raise
        log.warning("erasure_verify_files_failed", extra={"reference": version_name(reference), "error_type": type(exc).__name__})
        return _unread(exc)
    if old.fragments:
        return Finding(
            verdict=Verdict.REPLACED,
            detail=(
                "names a data file with the subject, or that cannot be proved free of them, in a column this version no longer reads from it, or "
                "reads under another name, because the column was retyped, dropped or renamed: the job updates every row of fragments "
                f"{some_of(old.fragments)}, which writes them anew, and compacts"
            ),
            old=old,
        )
    if verdict is None:
        verdict = Verdict.DANGLING if old.lost else Verdict.CLEAN
    return _probe_beside_the_data(reference, handle, history, predicate=predicate, verdict=verdict).model_copy(update={"old": old})


def _probe_beside_the_data(reference: Reference, handle: lance.LanceDataset, history: History, *, predicate: Predicate, verdict: Verdict) -> Finding:
    """Check the indexes of a version whose data gave `verdict`, then the delete that made it."""
    finding = _probe_indexes(reference, handle, history, verdict=verdict)
    if finding.verdict not in {Verdict.CLEAN, Verdict.DANGLING}:
        return finding
    return _probe_the_delete(reference, handle, predicate, verdict=finding.verdict)


def _probe_indexes(reference: Reference, handle: lance.LanceDataset, history: History, *, verdict: Verdict) -> Finding:
    """Check the indexes of a version whose data gave `verdict`."""
    try:
        unproved = _unproved_segments(handle, history, data_clean=verdict is Verdict.CLEAN)
    except Exception as exc:  # noqa: BLE001
        log.warning("erasure_verify_indices_failed", extra={"reference": version_name(reference), "error_type": type(exc).__name__})
        return _unread(exc)
    return Finding(verdict=Verdict.INDEXED if unproved else verdict)


def _probe_the_delete(reference: Reference, handle: lance.LanceDataset, predicate: Predicate, *, verdict: Verdict) -> Finding:
    """Check the filter of the delete that made a version whose data and indexes gave `verdict`.

    Lance keeps that filter in the version's manifest and its transaction file (pylance 15.0.0), so a row that was deleted by
    name leaves the name there. No other operation keeps a caller's filter.
    """
    try:
        transaction = handle.read_transaction(reference[1])
    except BaseException as exc:
        if not is_fault(exc):
            raise
        if reads_as_absent(exc):
            return Finding(verdict=verdict)
        log.warning("erasure_verify_transaction_failed", extra={"reference": version_name(reference), "error_type": type(exc).__name__})
        return _unread(exc)
    made_by = transaction.operation if transaction is not None else None
    if isinstance(made_by, lance.LanceOperation.Delete) and share_a_value(made_by.predicate, predicate.sql, columns=predicate.built.copies):
        return Finding(verdict=Verdict.RECORDED)
    return Finding(verdict=verdict)


def _unproved_segments(handle: lance.LanceDataset, history: History, *, data_clean: bool) -> list[str]:
    """Return the user index segments of a version that may still have the subject's keys.

    A segment keeps the keys of rows that were deleted later, and a compaction can keep the segment and only change the
    list of fragments it covers (pylance 13.0.0). So clean data says nothing about it, and neither does that list. A
    segment is free of the subject only if

    - it was found so on a clean head before the cleanup (`history.rebuilt`), or
    - a trusted commit built it from the data, over the same fragments that it covers now, all of them are still
      there, and the data of this version is clean, deleted rows included, or
    - none of its files are left. That cannot be seen for a segment outside the table.
    """
    bases = {int(base_id): str(base.path) for base_id, base in handle.base_paths().items()}
    root = str(handle.uri)
    present = {int(fragment.fragment_id) for fragment in handle.get_fragments()}
    unproved: list[str] = []
    for uuid, (base_id, covered) in index_segments(handle).items():
        if uuid in history.rebuilt:
            continue
        if base_id is None or inside_table(bases.get(int(base_id), ""), root):
            if not history.listing.holds_index(uuid):
                continue
            if data_clean and (built := history.fresh_build(uuid)) is not None and built == covered and built <= present:
                continue
        unproved.append(uuid)
    return sorted(unproved)


def _probe_fragments(handle: lance.LanceDataset, version: int, predicate: Predicate, *, listing: StorageListing) -> Verdict:
    """Check a version that cannot be read whole by its fragments.

    A fragment that cannot be read is free of the subject only if all of its data files are gone. If one is there, or
    its location is not known, the version is unreadable.
    """
    located = _data_file_locations(handle, version)
    lost = False
    for fragment in handle.get_fragments():
        try:
            if holds_a_match(fragment, predicate):
                return Verdict.ANSWERS if answers_with_a_match(fragment, predicate) else Verdict.HIDDEN
            continue
        except Exception as exc:  # noqa: BLE001
            log.info("erasure_verify_fragment_unreadable", extra={"version": version, "error_type": type(exc).__name__})
        if not all(listing.gone(located.get(f"data/{data_file.path}")) for data_file in fragment.data_files()):
            return Verdict.UNREADABLE
        lost = True
    return Verdict.DANGLING if lost else Verdict.CLEAN


def _data_file_locations(handle: lance.LanceDataset, version: int) -> dict[str, str | None]:
    """Map the path of each data file (`data/<file>`) to its full location, or to `None` if two bases have that path."""
    located: dict[str, str | None] = {}
    for row in handle.tracked_files(min_version=version).read_all().to_pylist():
        if row["version"] != version or row["type"] != "data file":
            continue
        location = f"{str(row['base_uri']).rstrip('/')}/{row['path']}"
        located[row["path"]] = location if located.get(row["path"], location) == location else None
    return located


def some_of(names: Collection[str] | Collection[int], shown: int = 20) -> str:
    listed = sorted(names)
    return f"{listed[:shown]}" + (f" and {len(listed) - shown} more" if len(listed) > shown else "")


def holds_a_match(source: lance.LanceDataset | lance.LanceFragment, predicate: Predicate) -> bool:
    """Whether a row matches, a deleted one that is still in the data files included."""
    return any(batch.num_rows for batch in matching_rows(source, predicate.sql, predicate.built, include_deleted_rows=True))


def answers_with_a_match(source: lance.LanceDataset | lance.LanceFragment, predicate: Predicate) -> bool:
    """Whether a query returns a matching row."""
    return any(batch.num_rows for batch in matching_rows(source, predicate.sql, predicate.built))

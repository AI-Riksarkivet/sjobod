"""Checks that the data of an erased subject is gone from a table, and deletes the old versions that still have it.

Deleting rows from main leaves them readable in branches, tags and old versions. A job outside the catalog removes them
from the head of every branch: it deletes the rows, compacts the fragments they were in, writes anew the fragments with
old values of a retyped or dropped column, and drops the user indexes (ADR 0163). `verify` then

1. lists the subject's data outside the table's own files, which nothing here can delete;
2. checks the head of main and of every branch;
3. deletes the tags on versions with the subject's data, once every head is clean;
4. cleans up the history of each clean branch, the deepest branch first, because a branch keeps the version it was
   created from;
5. checks every version that is left;
6. lists the tables that were derived from this one.

Rows hidden by a deletion vector, the old values of a column that was retyped or dropped, keys in an index, and the filter of
a delete that names the subject count as the subject's data, although no query returns them. Whatever cannot be read counts as not erased.

Some files can stay behind unreported: Lance's cleanup misses transaction and deletion files newer than the oldest
version it keeps, and files younger than 7 days that no version uses. Maintenance's orphan check deletes those later.
An external payload is only reported if a version that still exists at the start points at it.
"""

import logging
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Final, cast

import lance
import pyarrow as pa
import pyarrow.fs as pafs
from lance_namespace import InvalidInputError, ServiceUnavailableError, UnsupportedOperationError
from pydantic import BaseModel, Field

from catalog.core.blobs import EXTERNAL_KIND, blob_descriptors, holds_blob
from catalog.core.expression_meaning import refuse_misread_expressions
from catalog.core.expression_reads import matching_rows, rows_a_batch_building
from catalog.core.lance_refusals import caller_sql
from catalog.core.scan_bounds import columns_at, row_width, rows_a_batch
from catalog.core.version_retention import MAIN_BRANCH
from catalog.services.erasure_columns import OldColumns
from catalog.services.erasure_history import (
    History,
    Reference,
    branch_depth,
    index_segments,
    inside_table,
    open_head,
    read_branches,
    read_tags,
    ref_label,
    version_name,
    version_named,
    with_descendants,
)
from catalog.services.erasure_probe import Predicate, Verdict, answers_with_a_match, holds_a_match, judged_as_recorded, judged_predicate, probe, some_of
from catalog.services.erasure_report import DERIVED, OPEN_OUTCOMES, DroppedTag, ErasureReport, Pin, SurfaceResult
from lakehouse.lancekit import branch_layout
from lakehouse.lancekit.features import describe_gc_unsupported_flags, manifest_feature_flags
from lakehouse.process.supervision import is_fault
from lakehouse.records import clone_sources
from lakehouse.records.history_holds import HistoryFencedError, HistoryWork, Hold, TableHistory
from lakehouse.storage import stored_objects
from lakehouse.storage.objectfs import fs_and_base
from lakehouse.storage.options import StorageOptions
from lakehouse.storage.outage import reads_as_store_outage
from lakehouse.table_paths import store_place


log = logging.getLogger(__name__)


_HELD_BY_A_CLONE: Final = (
    "are registered clones' tags: a clone reads these versions through this table's files, so each tag goes when its clone is dropped "
    "or deregistered, and the erasure finishes after that"
)


def plan(dataset: lance.LanceDataset, predicate: str) -> None:
    """Check that Lance can evaluate a predicate, before anything is recorded or deleted for it.

    Raises:
        InvalidInputError: Lance refuses or misreads it, or it could exhaust the process.
        ServiceUnavailableError: The store did not answer.
    """
    judged = judged_predicate(predicate)
    refuse_misread_expressions(dataset.schema, predicates=[("predicate", predicate)])
    _plan(dataset, judged)


def ref_heads(dataset: lance.LanceDataset) -> dict[str, int]:
    """Return the newest version of main and of every branch.

    If the branches cannot be listed, only main is returned; `verify` then reports a failed `branches` surface.
    """
    heads: dict[str, int] = {MAIN_BRANCH: int(open_head(dataset, None).version)}
    for name in sorted(read_branches(dataset) or {}):
        heads[name] = int(open_head(dataset, name).version)
    return heads


def verify(
    dataset: lance.LanceDataset,
    *,
    reopen: Callable[[], lance.LanceDataset],
    storage_options: StorageOptions,
    table: str,
    predicate: str,
    retention: timedelta,
    trusted: Mapping[str, int],
    history: TableHistory | None,
    derived: Callable[[], Sequence[SurfaceResult]],
) -> ErasureReport:
    """Check a table for a subject's data, delete the old versions that have it, and report what is left.

    The module's docstring has the steps. When one fails, that is a surface in the report and the others still run, so
    that the report covers the whole table. The errors below come before anything is deleted.

    Args:
        dataset: The table, opened on main.
        reopen: Opens main again in a new Lance session. A session that has read a version keeps answering for it after
            its files are gone (pylance 15.0.0), so the final check needs a new one.
        storage_options: The storage options.
        table: The table's id, for the report.
        predicate: The filter that matches the subject's rows.
        retention: How old a version must be to be deleted.
        trusted: The newest version of each ref when the erasure was requested, from `ref_heads`. Whoever commits an
            index says what it was built from, and the job could say so falsely. So an index counts as free of the
            subject only if it was committed up to that version.
        history: Keeps other work off the table's history during the cleanup, or `None` for no such protection.
        derived: Returns a surface for each table derived from this one.

    Raises:
        InvalidInputError: Lance refuses the predicate or misreads it, or it could exhaust the process.
        ServiceUnavailableError: The store did not answer when the predicate was tried, or when the files outside the table were looked up.
    """
    judged = judged_as_recorded(dataset.schema, predicate)
    named = _plan(dataset, judged)
    report = ErasureReport(table=table, predicate=predicate)
    if (listed := read_branches(dataset)) is None:
        report.surfaces.append(
            SurfaceResult(surface="branches", outcome="failed", detail="the branch list could not be read, so no branch was judged, reclaimed or verified")
        )
    branches = listed or {}
    before = History(dataset, {}, trusted, columns=OldColumns(judged.sql, named, storage_options))
    # Before the cleanup, because old versions can be the last to name an external file.
    _record_held(report, before, [*branches, None], predicate=judged, storage_options=storage_options)

    # Also before the cleanup: it deletes the transactions that show what an index was built from.
    clean, proved = _judge_heads(report, before, branches, predicate=judged)
    deepest_first: list[str | None] = [*sorted(branches, key=lambda name: (-branch_depth(name, branches), name)), None]
    _drop_subject_tags(report, before, every_head_clean=listed is not None and clean == {*branches, None}, predicate=judged)

    cutoffs = _reclaim(report, dataset, deepest_first, clean=clean, retention=retention, history=history, storage_options=storage_options)

    # Tags and versions may be gone by now, so an error here must not lose the report.
    try:
        cold = reopen()
    except Exception as exc:  # noqa: BLE001
        log.warning("erasure_verify_unopened", extra={"table": table, "error_type": type(exc).__name__})
        detail = "the verification could not open the table on a fresh session; nothing was verified"
        report.surfaces.append(SurfaceResult(surface="verify", outcome="failed", detail=detail))
        pins_alone = False
    else:
        history_left = History(cold, cutoffs, trusted, rebuilt=frozenset(proved), columns=before.columns)
        pins_alone = _verify(report, history_left, first_listing=listed, predicate=judged)

    try:
        report.surfaces.extend(derived())
    except Exception as exc:  # noqa: BLE001 — the report must not be lost
        log.warning("erasure_derived_unjudged", extra={"table": table, "error_type": type(exc).__name__})
        report.surfaces.append(SurfaceResult(surface=DERIVED, outcome="failed", detail="the tables derived from it could not be judged"))

    report.complete = not [surface for surface in report.surfaces if surface.outcome in OPEN_OUTCOMES]
    report.settled = pins_alone and not [surface for surface in report.surfaces if surface.outcome in OPEN_OUTCOMES and surface.surface != "verify"]
    return report


def _judge_heads(report: ErasureReport, history: History, branches: Collection[str], *, predicate: Predicate) -> tuple[set[str | None], set[str]]:
    """Check every head. Return the clean refs, and the index segments that were found free of the subject on them."""
    history.refs = [None, *sorted(branches)]
    clean: set[str | None] = set()
    proved: set[str] = set()
    for ref in [*branches, None]:
        if (segments := _judge_head(report, history, ref=ref, predicate=predicate)) is not None:
            clean.add(ref)
            proved |= segments
    return clean, proved


def _drop_subject_tags(report: ErasureReport, history: History, *, every_head_clean: bool, predicate: Predicate) -> None:
    """Delete the tags on versions that have the subject's rows or are damaged.

    Other tags stay, because people use them to find the exact data they once worked with. So does the tag of a version for
    which the store did not answer: without it, the cleanup would delete a version that may be clean. While a head is not
    clean, all of them stay: the version could still be kept by something else, and the tag would be lost for nothing.
    """
    tags = read_tags(history.cold)
    if tags is None:
        detail = "the tag list could not be read, so no tag was judged or dropped, and one may still pin the subject"
        report.surfaces.append(SurfaceResult(surface="tags", outcome="failed", detail=detail))
        return
    for name, reference in tags.items():
        if name.startswith(clone_sources.TAG_PREFIX):
            # Never delete these: a clone has no copy of its own of the files in this version (ADR 0198).
            report.surfaces.append(SurfaceResult(surface=f"tag:{name}", outcome="held", detail=_HELD_BY_A_CLONE))
            continue
        if not every_head_clean:
            detail = "kept: not every head is clean, so dropping it could destroy a reproducibility pointer while the subject stays"
            report.surfaces.append(SurfaceResult(surface=f"tag:{name}", outcome="skipped", detail=detail))
            continue
        try:
            answers = reference is None or _answers(history, reference, predicate)
        except ServiceUnavailableError as exc:
            report.surfaces.append(SurfaceResult(surface=f"tag:{name}", outcome="failed", detail=str(exc)))
            continue
        if reference is not None and not answers:
            report.surfaces.append(SurfaceResult(surface=f"tag:{name}", outcome="retained", detail=f"{version_name(reference)} returns no row of the subject"))
            continue
        try:
            history.cold.tags.delete(name)
            report.surfaces.append(SurfaceResult(surface=f"tag:{name}", outcome="untagged"))
            report.untagged.append(DroppedTag(tag=name, branch=reference[0] if reference is not None else None))
        except Exception as exc:  # noqa: BLE001
            log.warning("erasure_tag_failed", extra={"table": report.table, "tag": name, "error_type": type(exc).__name__})
            report.surfaces.append(SurfaceResult(surface=f"tag:{name}", outcome="failed", detail="the tag could not be deleted"))


def _judge_head(report: ErasureReport, history: History, *, ref: str | None, predicate: Predicate) -> frozenset[str] | None:
    """Report on the head of one ref, and return its index segments, or `None` if it is not clean.

    There is one surface for each step of the job: the delete, the compaction and the indexes. Those after the first
    unfinished step are `skipped`.
    """
    delete, compact, index = _label_surface(ref), f"compact:{ref_label(ref)}", f"index:{ref_label(ref)}"
    try:
        head = max(history.versions(ref))
    except Exception as exc:  # noqa: BLE001 — one ref's failure must not hide the others
        log.warning("erasure_head_unread", extra={"table": report.table, "ref": ref_label(ref), "error_type": type(exc).__name__})
        report.surfaces.append(SurfaceResult(surface=delete, outcome="failed", detail="the head could not be read"))
        return None
    finding = probe((ref, head), history, predicate)
    verdict, owed = finding.verdict, f"{version_name((ref, head))} {finding.detail or _OWED.get(finding.verdict, '')}"
    if verdict in {Verdict.ANSWERS, Verdict.UNREADABLE}:
        report.surfaces.append(SurfaceResult(surface=delete, outcome="failed", detail=owed))
        report.surfaces.extend(SurfaceResult(surface=surface, outcome="skipped", detail=_UNJUDGED) for surface in (compact, index))
        return None
    if verdict is Verdict.RECORDED:
        report.surfaces.append(SurfaceResult(surface=delete, outcome="failed", detail=owed))
        report.surfaces.extend(SurfaceResult(surface=surface, outcome="clean") for surface in (compact, index))
        return None
    report.surfaces.append(SurfaceResult(surface=delete, outcome="clean"))
    if verdict in {Verdict.HIDDEN, Verdict.REPLACED}:
        report.surfaces.append(SurfaceResult(surface=compact, outcome="failed", detail=owed))
        report.surfaces.append(SurfaceResult(surface=index, outcome="skipped", detail=_UNJUDGED))
        return None
    report.surfaces.append(SurfaceResult(surface=compact, outcome="clean"))
    if verdict is Verdict.INDEXED:
        report.surfaces.append(SurfaceResult(surface=index, outcome="failed", detail=owed))
        return None
    report.surfaces.append(SurfaceResult(surface=index, outcome="clean"))
    return frozenset(index_segments(history.cold.checkout_version((ref, head))))


def _label_surface(ref: str | None) -> str:
    return MAIN_BRANCH if ref is None else f"branch:{ref}"


def _reclaim(
    report: ErasureReport,
    dataset: lance.LanceDataset,
    deepest_first: Sequence[str | None],
    *,
    clean: Collection[str | None],
    retention: timedelta,
    history: TableHistory | None,
    storage_options: StorageOptions,
) -> dict[str | None, datetime]:
    """Delete the old versions of every clean ref, and return the cutoff time of each ref that was cleaned up.

    The history is held meanwhile. Lance reads the tags and branches once per cleanup, so it could delete the version of
    one that is created during it. If other work holds the history, nothing is deleted and every ref is `failed`.
    """
    if history is None:
        return _reclaim_refs(report, dataset, deepest_first, clean=clean, retention=retention, storage_options=storage_options, hold=None)
    try:
        with history.held(HistoryWork.RECLAIM) as hold:
            return _reclaim_refs(report, dataset, deepest_first, clean=clean, retention=retention, storage_options=storage_options, hold=hold)
    except HistoryFencedError as exc:
        log.info("erasure_history_fenced", extra={"table": report.table, "error_type": type(exc).__name__})
        report.surfaces += [
            SurfaceResult(surface=f"history:{ref_label(ref)}", outcome="failed", detail="the table's history is held by other work; not reclaimed")
            for ref in deepest_first
        ]
        return {}


def _reclaim_refs(
    report: ErasureReport,
    dataset: lance.LanceDataset,
    deepest_first: Sequence[str | None],
    *,
    clean: Collection[str | None],
    retention: timedelta,
    storage_options: StorageOptions,
    hold: Hold | None,
) -> dict[str | None, datetime]:
    """Do the work of `_reclaim`. Once the hold is lost, no further ref is cleaned up."""
    cutoffs: dict[str | None, datetime] = {}
    for ref in deepest_first:
        surface = f"history:{ref_label(ref)}"
        if ref not in clean:
            detail = "not reclaimed: this ref's head still holds the subject, so its history would go while the subject's bytes stay in its live files"
            report.surfaces.append(SurfaceResult(surface=surface, outcome="skipped", detail=detail))
            continue
        if hold is not None and hold.lost:
            report.surfaces.append(SurfaceResult(surface=surface, outcome="failed", detail="the table's history was no longer held; not reclaimed"))
            continue
        try:
            handle = open_head(dataset, ref)
            if (refused := describe_gc_unsupported_flags(*manifest_feature_flags(handle))) is not None:
                log.warning("erasure_cleanup_refused", extra={"table": report.table, "ref": ref_label(ref), "reason": refused})
                report.surfaces.append(SurfaceResult(surface=surface, outcome="failed", detail=f"maintenance refused: {refused}. Not reclaimed."))
                continue
            with stored_objects.recording_removed_transactions(store_place(branch_layout.ref_root(dataset.uri, ref)), storage_options):
                # Never pass `delete_unverified`: it can delete the files of a write that is still running, whose commit
                # then cannot be read. `error_if_tagged_old_versions` would refuse the whole cleanup for one tag.
                stats = handle.cleanup_old_versions(retention, error_if_tagged_old_versions=False)
            # After the cleanup, so that this is never earlier than the cutoff that Lance computed itself.
            cutoffs[ref] = datetime.now(UTC) - retention
            versions, freed = int(getattr(stats, "old_versions", 0) or 0), int(getattr(stats, "bytes_removed", 0) or 0)
            report.versions_reclaimed += versions
            report.bytes_reclaimed += freed
            report.surfaces.append(SurfaceResult(surface=surface, outcome="reclaimed", detail=f"{versions} versions, {freed} bytes"))
        except Exception as exc:  # noqa: BLE001
            log.warning("erasure_cleanup_failed", extra={"table": report.table, "ref": ref_label(ref), "error_type": type(exc).__name__})
            report.surfaces.append(SurfaceResult(surface=surface, outcome="failed", detail="the ref's old versions could not be reclaimed"))
    return cutoffs


def _plan(dataset: lance.LanceDataset, predicate: Predicate) -> list[str]:
    """Try the predicate on main, and return the paths of its columns. One that uses a column of a branch only is refused."""
    try:
        with caller_sql("invalid erasure predicate"):
            next(matching_rows(dataset, predicate.sql, predicate.built, limit=1), None)
    except UnsupportedOperationError as exc:  # an aggregate, which this door calls a bad predicate like any other
        raise InvalidInputError(str(exc)) from exc
    except (ValueError, OSError) as exc:
        # The cause can quote the predicate, and so a person's data. For an outage the handler logs only this message; for
        # anything else it logs a traceback, so the cause is left out.
        raise ServiceUnavailableError(f"the erasure predicate could not be planned on main, so nothing was touched: {type(exc).__name__}") from (
            exc if reads_as_store_outage(exc) else None
        )
    # Lance has found every column on main, so a name that main has no column for is a word of the SQL.
    return [path for path in predicate.built.copies if dataset.lance_schema.field_case_insensitive(path) is not None]


def _verify(report: ErasureReport, history: History, *, first_listing: Mapping[str, Reference | None] | None, predicate: Predicate) -> bool:
    """Check every version that is left, and report which still have the subject's data and what keeps them.

    Branches are listed again, because one created meanwhile can have the data too.

    Returns:
        Whether everything left is kept only by the refs in `pinned_by`.
    """
    branches = first_listing or {}
    relisted = read_branches(history.cold)
    current = branches if relisted is None else relisted
    history.refs = [None, *sorted({*branches, *current})]
    found = _versions_still_matching(history, history.refs, predicate)
    found.relist_failed = relisted is None
    found.late = sorted(set(current) - set(branches)) if first_listing is not None else []
    report.residual_versions, report.unasked_columns, report.absent_columns = found.residual, sorted(found.unasked), sorted(found.absent)
    forks = {name: fork for name, fork in current.items() if fork is not None}
    listed_tags = read_tags(history.cold)
    found.tags_unlisted = listed_tags is None
    tags = listed_tags or {}
    report.surfaces.extend(
        SurfaceResult(surface=f"dangling:{name}", outcome="dangling", detail=_dangling_detail(_holders(version_named(name), history, forks, tags=tags)))
        for name in found.dangling
    )
    account = _account(found, history, forks=forks, tags=tags)
    account.unforked = sorted(name for name, fork in current.items() if fork is None) if found.residual else []
    report.pinned_by, report.held_by_retention = account.pins, account.held_by_retention
    if found.residual or found.unlisted or found.relist_failed or found.tags_unlisted:
        log.warning("erasure_incomplete", extra={"table": report.table, "versions": found.residual, "unlisted": found.unlisted})
        report.surfaces.append(SurfaceResult(surface="verify", outcome="failed", detail=_verify_detail(found, account)))
    else:
        report.surfaces.append(SurfaceResult(surface="verify", outcome="clean"))
    return not (found.unlisted or found.relist_failed or found.tags_unlisted or account.unsettled)


class _Verification(BaseModel):
    """What the final check found. Versions are named `<ref>@<version>`."""

    #: Every version that counts as having the subject's data. The next four fields are parts of it.
    residual: list[str] = Field(default_factory=list)
    unreadable: list[str] = Field(default_factory=list)
    #: Those where the data is still in the data files and no query returns it.
    hidden: list[str] = Field(default_factory=list)
    #: Those where only an index can still have the subject's keys.
    indexed: list[str] = Field(default_factory=list)
    #: Those where only the filter of the delete that made them names the subject.
    recorded: list[str] = Field(default_factory=list)
    #: Versions with missing data files that do not have the subject's data.
    dangling: list[str] = Field(default_factory=list)
    #: `ErasureReport.unasked_columns` and `absent_columns`.
    unasked: set[str] = Field(default_factory=set)
    absent: set[str] = Field(default_factory=set)
    #: Refs whose versions could not be listed.
    unlisted: list[str] = Field(default_factory=list)
    #: Whether the second listing of the branches failed.
    relist_failed: bool = False
    #: Whether listing the tags failed.
    tags_unlisted: bool = False
    #: Branches that were created during the verification.
    late: list[str] = Field(default_factory=list)


_DANGLING_DETAIL = (
    "listed but unreadable: data files it names are gone from storage; no fragment that still reads holds the subject, "
    "and every other fragment's data files are gone"
)


def _dangling_detail(held: _Holders) -> str:
    keepers = [*(f"branch:{name}" for name in sorted(held.branches)), *(f"tag:{name}" for name in sorted(held.tags))]
    keepers += [f"history:{ref} (not reclaimed)" for ref in sorted(held.unreclaimed)]
    if held.window:
        keepers.append("the retention window")
    if held.unread or not keepers:
        keepers.append("a holder this could not read")
    return (
        f"{_DANGLING_DETAIL}. It stays listed, and a read of it fails, until what keeps it lets go: {keepers} "
        "(a branch by deletion or a rewrite of its head, a tag by deletion)"
    )


#: What the job still has to do on a head. The text follows the head's name.
_OWED: Final[frozendict[Verdict, str]] = frozendict(
    {
        Verdict.ANSWERS: "still answers the predicate: the job deletes the subject's rows on this ref, by row id",
        Verdict.UNREADABLE: (
            "could not be read, so whether it holds the subject is unknown, and verifying again will not help. Either a file of it is damaged, "
            "or a column of the predicate has a type here that the predicate cannot be asked of: the job restores the file or the column's type, "
            "or deletes the branch"
        ),
        Verdict.HIDDEN: (
            "holds the subject's rows behind a deletion vector, their bytes still in its data files: the job compacts the fragments "
            "holding them with deletions materialised"
        ),
        Verdict.INDEXED: (
            "keeps index segments nothing proves free of the subject, and a segment committed since the obligation was recorded is never "
            "proof: the job drops every user index, and rebuilds them once the obligation is released"
        ),
        Verdict.RECORDED: (
            "was made by a delete whose filter names the subject, and a version keeps the filter of the delete that made it: the job commits "
            "once more on this ref, by updating one row for example, so that the version can be deleted"
        ),
    }
)

_UNJUDGED: Final = "not judged: an earlier step on this ref is still owed"


def _versions_still_matching(history: History, refs: Sequence[str | None], predicate: Predicate) -> _Verification:
    """Check every version of the given refs. One that cannot be read counts as having the subject's data."""
    found = _Verification()
    for ref in refs:
        try:
            versions = sorted(history.versions(ref))
        except Exception as exc:  # noqa: BLE001
            log.warning("erasure_verify_list_failed", extra={"ref": ref_label(ref), "error_type": type(exc).__name__})
            found.unlisted.append(ref_label(ref))
            continue
        for version in versions:
            name = version_name((ref, version))
            finding = probe((ref, version), history, predicate)
            verdict = finding.verdict
            found.unasked |= finding.old.unasked
            found.absent |= finding.old.absent
            if verdict is Verdict.DANGLING:
                found.dangling.append(name)
            elif verdict is not Verdict.CLEAN:
                found.residual.append(name)
            if verdict is Verdict.UNREADABLE:
                found.unreadable.append(name)
            if verdict in {Verdict.HIDDEN, Verdict.REPLACED}:
                found.hidden.append(name)
            if verdict is Verdict.INDEXED:
                found.indexed.append(name)
            if verdict is Verdict.RECORDED:
                found.recorded.append(name)
    return found


class _Holders(BaseModel):
    """What keeps a version after the cleanup, by itself or through a later version that uses its files."""

    tags: set[str] = Field(default_factory=set)
    #: Branches whose newest version uses its files.
    branches: set[str] = Field(default_factory=set)
    #: Whether the retention period keeps it.
    window: bool = False
    #: Refs that were not cleaned up.
    unreclaimed: set[str] = Field(default_factory=set)
    #: Whether something could not be read, so that the other fields may be incomplete.
    unread: bool = False

    def absorb(self, other: _Holders) -> None:
        self.tags |= other.tags
        self.branches |= other.branches
        self.window |= other.window
        self.unreclaimed |= other.unreclaimed
        self.unread |= other.unread


def _holders(
    reference: Reference, history: History, forks: Mapping[str, Reference], *, tags: Mapping[str, Reference | None], walked: set[Reference] | None = None
) -> _Holders:
    """Find what keeps a version.

    Besides a tag and the retention period, Lance keeps the version that a branch was created from for as long as a
    version of that branch, or of one created from it at any depth, uses one of its files (pylance 15.0.0). A branch
    created from another version does not count, even if it shares files.

    If the ref was not cleaned up, only that is returned: deleting a tag or a branch would not finish the erasure then.

    Args:
        reference: The version.
        history: The versions of every ref.
        forks: The version that each branch was created from.
        tags: The version of each tag, or `None` where it could not be read.
        walked: The versions already visited, for the recursion.
    """
    walked = set() if walked is None else walked
    walked.add(reference)
    if not history.reclaimed(reference[0]):
        return _Holders(unreclaimed={ref_label(reference[0])})
    held = _Holders(tags={name for name, named in tags.items() if named == reference})
    try:
        held.window = history.inside_window(reference)
        base = history.files(reference)
    except Exception as exc:  # noqa: BLE001
        log.warning("erasure_holders_unread", extra={"reference": version_name(reference), "error_type": type(exc).__name__})
        held.unread = True
        return held
    for child in sorted(with_descendants({name for name, fork in forks.items() if fork == reference}, forks)):
        try:
            retained = history.versions(child)
            standing = [step for step in retained if history.files((child, step)) & base]
        except Exception as exc:  # noqa: BLE001
            log.warning("erasure_holders_unread", extra={"reference": version_name(reference), "branch": child, "error_type": type(exc).__name__})
            held.unread = True
            continue
        head = max(retained, default=None)
        for step in standing:
            if step == head:
                held.branches.add(child)
            elif (child, step) not in walked:
                held.absorb(_holders((child, step), history, forks, tags=tags, walked=walked))
    return held


class _Account(BaseModel):
    """What keeps the versions that still have the subject's data."""

    pins: list[Pin] = Field(default_factory=list)
    held_by_retention: list[str] = Field(default_factory=list)
    #: Heads with visible rows of the subject.
    heads: list[str] = Field(default_factory=list)
    #: Heads where the data is still in the data files and no query returns it.
    unrewritten_heads: list[str] = Field(default_factory=list)
    #: Heads where only an index can still have the subject's keys.
    unindexed_heads: list[str] = Field(default_factory=list)
    #: Heads made by a delete whose filter names the subject.
    recorded_heads: list[str] = Field(default_factory=list)
    #: Versions kept because a ref was not cleaned up, and those refs.
    unreclaimed: list[str] = Field(default_factory=list)
    unreclaimed_refs: set[str] = Field(default_factory=set)
    #: Versions for which no reason was found.
    unexplained: list[str] = Field(default_factory=list)
    #: Branches whose starting version could not be read.
    unforked: list[str] = Field(default_factory=list)
    #: The tags of clones that read from this table. Only the end of the clone removes them.
    held_by_clones: list[str] = Field(default_factory=list)

    @property
    def unsettled(self) -> bool:
        """Whether releasing `pins` would not be enough."""
        return bool(
            self.heads
            or self.unrewritten_heads
            or self.unindexed_heads
            or self.recorded_heads
            or self.held_by_retention
            or self.unreclaimed
            or self.unexplained
            or self.unforked
            or self.held_by_clones
        )


def _account(found: _Verification, history: History, *, forks: Mapping[str, Reference], tags: Mapping[str, Reference | None]) -> _Account:
    """Find what keeps each residual version, and put the tags and branches to delete in order.

    Lance refuses to delete a branch that has a tag or that another branch was created from (pylance 12.0.0). So a
    branch comes with all of its descendants and their tags: first the tags, then the branches, the deepest first.
    """
    account = _Account()
    named: set[str] = set()
    doomed: set[str] = set()
    for name in found.residual:
        reference = version_named(name)
        try:
            is_head = reference[1] == max(history.versions(reference[0]))
        except Exception:  # noqa: BLE001 — already reported as `unlisted`
            is_head = False
        if is_head:
            _heads_like(name, found, account).append(name)
            continue
        held = _holders(reference, history, forks, tags=tags)
        named |= held.tags
        doomed |= held.branches
        if held.window:
            account.held_by_retention.append(name)
        if held.unreclaimed:
            account.unreclaimed.append(name)
            account.unreclaimed_refs |= held.unreclaimed
        if held.unread or not (held.window or held.tags or held.branches or held.unreclaimed):
            account.unexplained.append(name)
    # Do not list a branch where the job has not deleted the rows yet: once it has, the branch can stay. It is still listed
    # if a branch above it has to go.
    unreached = {version_named(name)[0] for name in account.heads}
    doomed = with_descendants(doomed - unreached, forks)
    pinning = {tag: ref for tag, ref in sorted(tags.items()) if ref is not None and (tag in named or ref[0] in doomed)}
    account.held_by_clones = [tag for tag in pinning if tag.startswith(clone_sources.TAG_PREFIX)]
    tag_pins = [Pin(ref=f"tag:{tag}", holds=version_name(ref)) for tag, ref in pinning.items() if not tag.startswith(clone_sources.TAG_PREFIX)]
    deepest_first = sorted(doomed, key=lambda branch: (-branch_depth(branch, forks), branch))
    account.pins = [*tag_pins, *(Pin(ref=f"branch:{branch}", holds=version_name(forks[branch])) for branch in deepest_first)]
    return account


def _verify_detail(found: _Verification, account: _Account) -> str:
    return "; ".join([*_found_detail(found), *_account_detail(account)])


def _found_detail(found: _Verification) -> list[str]:
    """Say what is left."""
    answering = [version for version in found.residual if version not in {*found.unreadable, *found.hidden, *found.indexed, *found.recorded}]
    parts = [f"{answering} still answer this predicate"] if answering else []
    if found.hidden:
        where = "in deleted rows or in a column that was retyped, renamed or dropped, or cannot be proved free of it"
        parts.append(f"{found.hidden} still hold the subject's data {where}")
    if found.indexed:
        parts.append(f"{found.indexed} keep index segments no fresh build over clean data made, so their keys may hold the subject")
    if found.recorded:
        parts.append(f"{found.recorded} keep the filter of the delete that made them, which names the subject")
    if found.unreadable:
        parts.append(f"{found.unreadable} could not be read")
    if found.unlisted:
        parts.append(f"the versions of {found.unlisted} could not be listed")
    if found.relist_failed:
        parts.append("the branch list could not be read again, so a branch cut during the verification was not verified")
    if found.tags_unlisted:
        parts.append("the tag list could not be read, so a tag pinning what is left was not named: verify again")
    if found.late:
        parts.append(f"{found.late} appeared during the verification: verify again")
    return parts


def _heads_like(name: str, found: _Verification, account: _Account) -> list[str]:
    """The list of the heads that keep the subject's data the way this one does."""
    if name in found.hidden:
        return account.unrewritten_heads
    if name in found.indexed:
        return account.unindexed_heads
    return account.recorded_heads if name in found.recorded else account.heads


def _account_detail(account: _Account) -> list[str]:
    """Say what keeps it, and what has to happen next."""
    parts: list[str] = []
    if account.pins:
        parts.append(f"{[pin.ref for pin in account.pins]} hold the rest, in the order their release deletes them")
    if account.held_by_retention:
        parts.append(f"{account.held_by_retention} are kept by the retention window: verify again once it has passed")
    if account.heads:
        parts.append(f"{account.heads} are heads whose rows still answer: the job deletes them, then verify again")
    if account.unrewritten_heads:
        parts.append(f"{account.unrewritten_heads} are heads whose rewrite did not take the subject's fragments: see their compact surfaces")
    if account.unindexed_heads:
        parts.append(f"{account.unindexed_heads} are heads whose index segments no fresh build over clean data made: see their index surfaces")
    if account.recorded_heads:
        parts.append(f"{account.recorded_heads} are heads made by a delete whose filter names the subject: the job commits once more there, then verify again")
    if account.unreclaimed:
        parts.append(f"{account.unreclaimed} remain because the reclaim of {sorted(account.unreclaimed_refs)} did not run: see their history surfaces")
    if account.unexplained:
        parts.append(f"nothing this could read accounts for {account.unexplained}")
    if account.unforked:
        parts.append(f"the fork point of {account.unforked} could not be read, so a ref keeping these may be missing from pinned_by")
    if account.held_by_clones:
        parts.append(f"{account.held_by_clones} {_HELD_BY_A_CLONE}")
    return parts


def _record_held(report: ErasureReport, history: History, refs: Sequence[str | None], *, predicate: Predicate, storage_options: StorageOptions) -> None:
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


def _answers(history: History, reference: Reference, predicate: Predicate) -> bool:
    """Whether a query of a tag's version returns matching rows. True as well if the version is damaged, since it may.

    Rows that were already deleted in that version do not count: whoever set the tag never saw them. Such a tag stays,
    and the report lists it in `pinned_by`. So does the tag of a version that lacks a column of the predicate or has it
    with another type, if its files hold the subject.

    Raises:
        ServiceUnavailableError: The store did not answer, which says nothing of the version.
    """
    try:
        handle = history.cold.checkout_version(reference)
        if not history.columns.reads_the_same(handle, history.head(reference[0]), ref=reference[0]):
            try:
                return answers_with_a_match(handle, predicate)
            except ValueError:  # how Lance refuses the predicate; a store that does not answer is an `OSError`
                return False
        return answers_with_a_match(handle, predicate)
    except BaseException as exc:
        if not is_fault(exc):
            raise
        log.warning("erasure_tag_probe_failed", extra={"reference": version_name(reference), "error_type": type(exc).__name__})
        if reads_as_store_outage(exc):
            raise ServiceUnavailableError(f"the store did not answer for {version_name(reference)}, so the tag was not judged and stays: verify again") from exc
        return True

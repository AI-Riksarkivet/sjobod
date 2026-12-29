"""What keeps a version that still has the data of an erased subject, and how the report says so."""

import logging
from collections.abc import Mapping
from typing import Final

from pydantic import BaseModel, Field

from catalog.services.erasure_history import History, Reference, branch_depth, ref_label, version_name, version_named, with_descendants
from catalog.services.erasure_report import Pin
from lakehouse.records import clone_sources


log = logging.getLogger(__name__)


HELD_BY_A_CLONE: Final = (
    "are registered clones' tags: a clone reads these versions through this table's files, so each tag goes when its clone is dropped "
    "or deregistered, and the erasure finishes after that"
)


class Verification(BaseModel):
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


def dangling_detail(held: Holders) -> str:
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


class Holders(BaseModel):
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

    def absorb(self, other: Holders) -> None:
        self.tags |= other.tags
        self.branches |= other.branches
        self.window |= other.window
        self.unreclaimed |= other.unreclaimed
        self.unread |= other.unread


def holders_of(
    reference: Reference, history: History, forks: Mapping[str, Reference], *, tags: Mapping[str, Reference | None], walked: set[Reference] | None = None
) -> Holders:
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
        return Holders(unreclaimed={ref_label(reference[0])})
    held = Holders(tags={name for name, named in tags.items() if named == reference})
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
                held.absorb(holders_of((child, step), history, forks, tags=tags, walked=walked))
    return held


class Account(BaseModel):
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


def account_for(found: Verification, history: History, *, forks: Mapping[str, Reference], tags: Mapping[str, Reference | None]) -> Account:
    """Find what keeps each residual version, and put the tags and branches to delete in order.

    Lance refuses to delete a branch that has a tag or that another branch was created from (pylance 12.0.0). So a
    branch comes with all of its descendants and their tags: first the tags, then the branches, the deepest first.
    """
    account = Account()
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
        held = holders_of(reference, history, forks, tags=tags)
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


def verify_detail(found: Verification, account: Account) -> str:
    return "; ".join([*_found_detail(found), *_account_detail(account)])


def _found_detail(found: Verification) -> list[str]:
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


def _heads_like(name: str, found: Verification, account: Account) -> list[str]:
    """The list of the heads that keep the subject's data the way this one does."""
    if name in found.hidden:
        return account.unrewritten_heads
    if name in found.indexed:
        return account.unindexed_heads
    return account.recorded_heads if name in found.recorded else account.heads


def _account_detail(account: Account) -> list[str]:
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
        parts.append(f"{account.held_by_clones} {HELD_BY_A_CLONE}")
    return parts

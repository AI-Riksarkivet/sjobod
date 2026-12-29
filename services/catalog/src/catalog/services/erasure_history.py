"""What a table holds as an erasure reads it: its refs, the versions of each, and the files and index segments they name."""

import logging
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from typing import Final

import lance

from catalog.core.version_retention import MAIN_BRANCH, recorded_branch
from catalog.services.erasure_columns import OldColumns
from lakehouse.lancekit.base_refs import normalise


log = logging.getLogger(__name__)


class StorageListing:
    """The files that the table has in the store. They are listed once, when first needed."""

    def __init__(self, cold: lance.LanceDataset) -> None:
        self._cold = cold
        self._present: set[str] | None = None
        self._bases: set[str] = set()
        self._index_dirs: set[str] = set()

    def holds_index(self, uuid: str) -> bool:
        """Whether a file of this index segment is left, in the table's directory or in any branch's."""
        self._load()
        return uuid in self._index_dirs

    def gone(self, location: str | None) -> bool:
        """Whether a file is certainly gone. False for `None` and for a location outside the table."""
        present = self._load()
        if location is None or not any(location.startswith(f"{base}/") for base in self._bases):
            return False
        return location not in present

    def _load(self) -> set[str]:
        if self._present is None:
            rows = self._cold.all_files().read_all().to_pylist()
            self._bases = {str(row["base_uri"]).rstrip("/") for row in rows}
            self._present = {f"{str(row['base_uri']).rstrip('/')}/{row['path']}" for row in rows}
            self._index_dirs = {part.split("/", 1)[0] for row in rows for part in str(row["path"]).split("_indices/")[1:]}
        return self._present


class History:
    """The versions of each ref and what they consist of. Everything is read once and kept."""

    def __init__(
        self,
        cold: lance.LanceDataset,
        cutoffs: Mapping[str | None, datetime],
        trusted: Mapping[str, int],
        *,
        columns: OldColumns,
        rebuilt: frozenset[str] = frozenset(),
    ) -> None:
        self.cold, self._cutoffs = cold, cutoffs
        self.columns = columns
        self.listing = StorageListing(cold)
        #: The argument of `verify` with this name.
        self._trusted = trusted
        #: The index segments that were found free of the subject before the cleanup.
        self.rebuilt = rebuilt
        #: The refs whose commits `fresh_build` reads. Set them before calling it.
        self.refs: list[str | None] = [None]
        self._builds: dict[str, frozenset[int] | None] | None = None
        self._versions: dict[str | None, dict[int, datetime | None]] = {}
        self._files: dict[Reference, frozenset[str]] = {}
        self._heads: dict[str | None, lance.LanceDataset] = {}

    def fresh_build(self, uuid: str) -> frozenset[int] | None:
        """Return the fragments that a trusted commit built an index segment from.

        `None` for a segment that was merged from others, or whose commit is gone or not trusted.
        """
        if self._builds is None:
            self._builds = {}
            for ref in self.refs:
                for built_uuid, fragments in self._ref_builds(ref):
                    self._builds[built_uuid] = fragments
        return self._builds.get(uuid)

    def _ref_builds(self, ref: str | None) -> Iterator[tuple[str, frozenset[int] | None]]:
        """Yield the segments that the trusted commits of a ref made, oldest first, each with what `fresh_build` returns."""
        head = open_head(self.cold, ref)
        horizon = self._trusted.get(ref_label(ref), -1)
        for version in (version for version in self.versions(ref) if version <= horizon):
            transaction = head.read_transaction(version)
            built = getattr(getattr(transaction, "operation", None), "new_indices", None) or []
            for index in built:
                # A merged segment keeps the older version of the segments it was made from.
                fresh = transaction is not None and int(index.dataset_version) == int(transaction.read_version)
                yield str(index.uuid), frozenset(int(fragment_id) for fragment_id in index.fragment_ids) if fresh else None

    def reclaimed(self, ref: str | None) -> bool:
        """Whether the old versions of a ref were cleaned up."""
        return ref in self._cutoffs

    def versions(self, ref: str | None) -> dict[int, datetime | None]:
        """Map each version of a ref to the time of its commit. What Lance raises for a failed listing passes through."""
        if ref not in self._versions:
            self._versions[ref] = {int(entry["version"]): _instant(entry.get("timestamp")) for entry in open_head(self.cold, ref).versions()}
        return self._versions[ref]

    def head(self, ref: str | None) -> lance.LanceDataset:
        """Open the newest version of a ref that `versions` lists."""
        if ref not in self._heads:
            self._heads[ref] = self.cold.checkout_version((ref, max(self.versions(ref))))
        return self._heads[ref]

    def inside_window(self, reference: Reference) -> bool:
        """Whether the retention period keeps a version. True if its time is not known. Its ref must be `reclaimed`."""
        stamp = self.versions(reference[0]).get(reference[1])
        return stamp is None or stamp > self._cutoffs[reference[0]]

    def files(self, reference: Reference) -> frozenset[str]:
        """Return the data files that a version names, whether or not they still exist."""
        if reference not in self._files:
            fragments = self.cold.checkout_version(reference).get_fragments()
            self._files[reference] = frozenset(data_file.path for fragment in fragments for data_file in fragment.data_files())
        return self._files[reference]


def with_descendants(branches: set[str], forks: Mapping[str, Reference]) -> set[str]:
    closed: set[str] = set(branches)
    frontier = list(branches)
    while frontier:
        parent = frontier.pop()
        children = {name for name, fork in forks.items() if fork[0] == parent} - closed
        closed.update(children)
        frontier.extend(children)
    return closed


def branch_depth(name: str, forks: Mapping[str, Reference | None]) -> int:
    """Count the branches above a branch. The loop is bounded, so that damaged branch files cannot make it endless."""
    depth, fork = 0, forks.get(name)
    while fork is not None and fork[0] is not None and depth <= len(forks):
        depth, fork = depth + 1, forks.get(fork[0])
    return depth


#: A branch, or `None` for main, and a version of it. Always give `checkout_version` both: each branch counts its own
#: versions, and a number alone means the branch that the dataset is opened on.
type Reference = tuple[str | None, int]


def ref_label(ref: str | None) -> str:
    return MAIN_BRANCH if ref is None else ref


def version_name(reference: Reference) -> str:
    branch, version = reference
    return f"{ref_label(branch)}@{version}"


def version_named(name: str) -> Reference:
    """Undo `version_name`. This is exact, because Lance allows no branch named `main` and no `@` in a name."""
    label, _, version = name.rpartition("@")
    return (None if label == MAIN_BRANCH else label, int(version))


def _instant(stamp: object) -> datetime | None:
    """Convert a time from `versions()` to UTC. pylance returns it in local time without a time zone (12.0.0)."""
    return stamp.astimezone(UTC) if isinstance(stamp, datetime) else None


def inside_table(path: str, root: str) -> bool:
    """Whether a base is the table itself or one of its branches."""
    base, table = normalise(path), normalise(root)
    return base == table or base.startswith(f"{table}/tree/")


#: How the names of Lance's own indexes begin. They have no values from the table's columns.
_SYSTEM_INDEX_PREFIX: Final = "__"


def index_segments(handle: lance.LanceDataset) -> dict[str, tuple[int | None, frozenset[int]]]:
    """Map the uuid of each user index segment to its base id and the fragments that it covers."""
    return {
        str(segment.uuid): (segment.base_id, frozenset(int(fragment_id) for fragment_id in segment.fragment_ids))
        for index in handle.describe_indices()
        if not str(index.name).startswith(_SYSTEM_INDEX_PREFIX)
        for segment in index.segments
    }


def open_head(dataset: lance.LanceDataset, ref: str | None) -> lance.LanceDataset:
    """Open the newest version of a ref. For main this moves `dataset` itself and returns it."""
    if ref is None:
        dataset.checkout_latest()
        return dataset
    return dataset.checkout_version((ref, None))


def read_branches(dataset: lance.LanceDataset) -> dict[str, Reference | None] | None:
    """Map each branch to the version it was created from, or to `None` if that cannot be read.

    Returns `None` if the branches cannot be listed. Never treat that as a table without branches.
    """
    try:
        listed = dataset.branches.list()
    except Exception as exc:  # noqa: BLE001
        log.warning("erasure_branch_list_failed", extra={"error_type": type(exc).__name__})
        return None
    return {str(name): _reference(meta, branch_key="parent_branch", version_key="parent_version") for name, meta in listed.items()}


def read_tags(dataset: lance.LanceDataset) -> dict[str, Reference | None] | None:
    """Map each tag, on any branch, to its version, or to `None` if that cannot be read.

    Returns `None` if the tags cannot be listed. Never treat that as a table without tags.
    """
    try:
        listed = dataset.tags.list()
    except Exception as exc:  # noqa: BLE001
        log.warning("erasure_tag_list_failed", extra={"error_type": type(exc).__name__})
        return None
    return {str(name): _reference(meta, branch_key="branch", version_key="version") for name, meta in listed.items()}


def _reference(meta: object, *, branch_key: str, version_key: str) -> Reference | None:
    """Read the version that the metadata of a branch or tag names, or `None` if it names none."""
    if not isinstance(meta, Mapping):
        return None
    branch, version = meta.get(branch_key), meta.get(version_key)
    if (branch is not None and not isinstance(branch, str)) or not isinstance(version, int):
        return None
    return (recorded_branch(branch), version)

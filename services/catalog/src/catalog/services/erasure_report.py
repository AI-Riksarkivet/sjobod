"""What an erasure reports: an outcome for each surface it checked, and what keeps a version it found the subject in."""

from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Final

from pydantic import BaseModel, Field


#: The outcomes with which a surface keeps the erasure from being complete.
OPEN_OUTCOMES: Final = frozenset({"failed", "skipped", "held"})

#: The surface for derived tables that cannot be named, because they could not be read or the reader may not see them.
DERIVED: Final = "derived"

_DERIVED_PREFIX: Final = f"{DERIVED}:"


class SurfaceResult(BaseModel):
    """What the verification found or did in one place that can have the subject's data."""

    surface: str = Field(
        description=(
            "The place. In these names `<ref>` is `main` or the name of a branch. The newest version of a ref: `main` or `branch:<name>` (its "
            "rows), `compact:<ref>` (data still in its files that no query returns) and `index:<ref>` (its user indexes). The history: "
            "`tag:<name>`, `history:<ref>` and `dangling:<ref>@<version>`. Data outside the table's own files: `data_base:<name>`, "
            "`external_base:<name>`, `mem_wal`, and `bases:<ref>` where that data could not be looked up. Tables whose writes declared this "
            "table as an input: `derived:<uuid>`, and `derived` for those that could not be read or that you may not see. The verification "
            "itself: `branches` and `tags` (listing them) and `verify`. `notice` is telling the table's owners about a scheduled release."
        )
    )
    outcome: str = Field(
        description=(
            "`clean`: no data of the subject. `untagged`: the tag was deleted. `retained`: the tag stays, because a query of its "
            "version returns no row of the subject. `reclaimed`: old versions were deleted. `failed`: the erasure job still has work "
            "here, a step failed, or a derived table has no erasure that follows this one. `skipped`: not tried, because an earlier "
            "step on the same ref is still owed, or because it would destroy history while the subject's data stays. `held`: the data "
            "is in files that the catalog does not delete, or a registered clone still reads the tagged version; `detail` says which. "
            "`dangling`: a version that is listed but cannot be read, and that has no data of the subject. `followed`: an erasure on "
            "the derived table follows this one. `gone`: the derived table was dropped with its data, or another table has its "
            "location."
        )
    )
    detail: str = Field(default="", description="The reason, and what has to happen next.")


class Pin(BaseModel):
    """A branch or tag that has to be deleted before the erasure can finish."""

    ref: str = Field(description="`branch:<name>` or `tag:<name>`.")
    holds: str = Field(
        description=(
            "The version that the tag points at or that the branch was created from, as `<ref>@<version>`. If it is not in "
            "`residual_versions`, it keeps one of those indirectly, or has to be deleted before another entry can be."
        )
    )


class DroppedTag(BaseModel):
    """A tag that was deleted because its version had the subject's data or was damaged."""

    tag: str = Field(description="The tag's name.")
    branch: str | None = Field(description="The branch that the tag's version is on. Null for main, or if the tag could not be read.")


class PinRelease(BaseModel):
    """The scheduled deletion of everything in `pinned_by`."""

    release_id: str = Field(description="The id of the release.")
    due_at: datetime = Field(description="When the release runs, a grace period after the erasure. It cannot be cancelled or postponed.")
    refs: list[str] = Field(
        description=(
            "The tags and branches it releases, named as in `pinned_by`. Every tag is deleted. Every branch, with the branches created from "
            "it, is deleted and created again from the newest version of main, so its own commits are lost, and so are the tags on it."
        )
    )
    notified: list[str] = Field(description="Who was told: the requester, then the table's owners.")
    bound: str = Field(description="What has to happen before the subject's data can be gone from storage. The release is the first condition.")


class ErasureReport(BaseModel):
    """How far the erasure of one subject has come, for every place in the table that can have its data."""

    table: str = Field(description="The id of the table.")
    predicate: str = Field(description="The filter that matches the subject's rows.")
    surfaces: list[SurfaceResult] = Field(default_factory=list, description="Every place that was checked or changed, in that order.")
    versions_reclaimed: int = Field(default=0, description="How many old versions were deleted. Zero is no failure: versions in the retention period stay.")
    bytes_reclaimed: int = Field(default=0, description="How many bytes were freed.")
    derived_scope: str = Field(
        default=(
            "A table is derived from this one when a run writing it declared this table, or a table derived from it, among its inputs. "
            "A write that declared no inputs derives from nothing: what it wrote lies outside this erasure's guarantee."
        ),
        description="Which tables the `derived:` surfaces cover, and what the erasure does not cover.",
    )
    untagged: list[DroppedTag] = Field(
        default_factory=list,
        description="Every tag that this verification deleted. Each one is announced as a `table_tag_deleted` control event.",
    )
    residual_versions: list[str] = Field(
        default_factory=list,
        description=(
            "The versions that still have the subject's data, in visible rows, in deleted rows, in a column that was retyped, renamed or "
            "dropped, in an index, or in the filter of the delete that made the version, or that cannot be proved free of it, because they "
            "could not be read or have too many old columns to try. Each is `<ref>@<version>`, with `main` for main. The erasure is not "
            "complete while there are any."
        ),
    )
    unasked_columns: list[str] = Field(
        default_factory=list,
        description=(
            "Columns that data files of the remaining versions still have, that the newest version of the same branch does not have as they "
            "are, and in which the subject was not looked for, or not for every column that the predicate names. Nothing in the files ties "
            "them to the predicate's columns, but one of them can have had such a name for a time, which a compaction or a rename leaves no "
            "trace of. Names are as in the files, with dots for nested columns, so a column that was renamed since is here under its old "
            "name, and one from before an overwrite can have a name that the newest version has too. If one of them had the subject's data, "
            "update every row of the fragments that hold it, which writes them anew, and verify again, or record a new erasure if this one "
            "was released. A version that a query or its deleted rows already show to hold the subject, or that could not be read, is not "
            "searched for these. This list alone keeps no erasure open."
        ),
    )
    absent_columns: list[str] = Field(
        default_factory=list,
        description=(
            "Columns of the predicate that a remaining version does not have, and that nothing in some of its files is tied to by an id or a "
            "name. They counted as null there, so `name = 'alice' AND city = 'Y1'` finds no row of a version from before `city` was added. "
            "If such a version can have the subject's data, record a new erasure whose predicate allows for it: "
            "`name = 'alice' AND (city = 'Y1' OR city IS NULL)`. A version that a query or its deleted rows already show to hold the subject, "
            "or that could not be read, is not searched for these. This list alone keeps no erasure open."
        ),
    )
    pinned_by: list[Pin] = Field(
        default_factory=list,
        description=(
            "The tags and branches that keep residual versions, in the order in which they can be deleted. A branch is listed only if its "
            "newest version still uses the files of a residual version, together with the branches created from it and their tags. Where "
            "the history of a ref was not cleaned up, nothing is listed for its versions; its `history:` surface has the reason."
        ),
    )
    held_by_retention: list[str] = Field(
        default_factory=list,
        description="The residual versions that the retention period keeps. A verification after it has passed deletes them.",
    )
    release: PinRelease | None = Field(
        default=None,
        description="The scheduled release, if this verification settled the erasure and `pinned_by` is not empty. Null otherwise.",
    )
    complete: bool = Field(
        default=False,
        description=(
            "True only if no surface is `failed`, `skipped` or `held`. Use this field, and never the status code, to tell a person that "
            "their data is erased. `dangling` surfaces can remain; they have no data of the subject."
        ),
    )
    settled: bool = Field(
        default=False,
        description=(
            "True if nothing but the tags and branches in `pinned_by` keeps any of the subject's data. The catalog schedules their release, and "
            "the erasure obligation ends. False while the retention period keeps a version, a version could not be read, or any surface other "
            "than `verify` is `failed`, `skipped` or `held`."
        ),
    )


def derived_surface(key: str) -> str:
    """Return the surface of the derived table with this uuid."""
    return f"{_DERIVED_PREFIX}{key}"


def derived_key(surface: str) -> str | None:
    """Return the uuid of a derived table's surface, or `None` for any other surface."""
    return surface.removeprefix(_DERIVED_PREFIX) if surface.startswith(_DERIVED_PREFIX) else None


def shown(surfaces: Sequence[SurfaceResult], *, hidden: Collection[str]) -> list[SurfaceResult]:
    """Leave out the derived tables that a reader may not see.

    One `derived` surface says how many of them keep the erasure open. Never give their uuids or their names.

    Args:
        surfaces: The surfaces of a report.
        hidden: The uuids of the tables that the reader may not see.
    """
    owed = sum(1 for surface in surfaces if derived_key(surface.surface) in hidden and surface.outcome in OPEN_OUTCOMES)
    detail = f"tables derived from this one that you may not see, and that no erasure obligation follows this one on: {owed}"
    kept: list[SurfaceResult] = []
    counted = False
    for surface in surfaces:
        key = derived_key(surface.surface)
        if key is None or key not in hidden:
            kept.append(surface)
        elif surface.outcome in OPEN_OUTCOMES and not counted:
            kept.append(SurfaceResult(surface=DERIVED, outcome="failed", detail=detail))
            counted = True
    return kept

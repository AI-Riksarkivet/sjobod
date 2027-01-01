"""What the reconciler found: one drift report, with every kind of finding it can hold.

The purge deletes bytes on the strength of this report, so whatever could not be read or was read in part is said in it.
"""

from typing import Final, Literal

from pydantic import BaseModel, Field

from lakehouse.records.trash import TrashKind


#: One of the two tuples that link an object to its container, by its relation: the object's own, or the container's `child`.
type LinkHalf = Literal["parent", "project", "child"]

#: The drift categories, in report order.
CATEGORIES: tuple[str, ...] = (
    "ghost_projects",
    "ghost_warehouses",
    "unreferenced_projects",
    "untenanted_warehouses",
    "unreachable_namespaces",
    "orphan_buckets",
    "orphaned_trash",
    "ghost_tables",
    "ghost_namespaces",
    "ungoverned_tables",
    "unlinked_objects",
    "unregistered_datasets",
    "absent_datasets",
)

#: Categories that are reported and counted but left out of `total`, so a finding in one does not stop the purge. None of
#: them can change which bytes the purge deletes, and some cannot be cleared by any request, which would stop it for good.
NON_GATING_CATEGORIES: frozenset[str] = frozenset(
    {
        "untenanted_warehouses",
        "unreachable_namespaces",
        "ungoverned_tables",
        "orphaned_trash",
        "ghost_tables",
        "ghost_namespaces",
        "unlinked_objects",
        "unregistered_datasets",
        "absent_datasets",
    }
)


class AbsentDataset(BaseModel):
    """A table the catalog records at a location that holds no bytes."""

    table: str
    root: str
    #: Absolute, even where the catalog records it relative to the root.
    location: str


class GhostObject(BaseModel):
    """An object that holds grants in OpenFGA and that the catalog has no record of."""

    kind: str
    id: str
    fga_object: str
    #: How many grants it holds.
    tuples: int


class UnreferencedProject(BaseModel):
    """A project no one holds a grant on, so no one can administer or delete it."""

    id: str


class UntenantedWarehouse(BaseModel):
    """A warehouse that lost the link to its project in OpenFGA, or a half of it.

    Without its own `project` tuple nothing granted on the project reaches it. Without the project's `child` tuple nobody
    sees the project for holding something in the warehouse.
    """

    id: str
    #: The project its row names.
    project: str
    #: The halves of the link that are missing.
    missing: list[LinkHalf]


class UnreachableNamespace(BaseModel):
    """A top-level namespace recorded on a root that serves another warehouse, so no name reaches it.

    A name's first segment is its warehouse, and each warehouse is served from its own root. Everything recorded beneath
    the namespace is out of reach too.
    """

    namespace: str
    #: The root whose index records it.
    root: str


class UnregisteredDataset(BaseModel):
    """A dataset on storage that no catalog record names. Its rows are real: register it, never delete it."""

    location: str


class UngovernedTable(BaseModel):
    """A table that holds no tuple at all in OpenFGA, so every request on it is refused, its creator's included.

    The repair writes its link back, and its container's readers read it again. A grant made on the table itself is not
    restored: somebody has to make it again.
    """

    table: str
    #: The root whose index records it.
    root: str
    #: `None` when the table has no uuid. No tuple can then name it, and it is only reported.
    fga_object: str | None = None
    #: The object of the namespace that its name says it is in. `None` when that namespace was not read, or a request is
    #: changing the table; the repair then does not ask for its link.
    container: str | None = None
    #: The halves of the link that are missing. The container's `child` tuple may stand, as the table does not hold it.
    missing: list[LinkHalf] = Field(default_factory=list)


class UnlinkedObject(BaseModel):
    """A table or namespace that lost the link to its container in OpenFGA, or is linked to another container.

    What is granted on its container misses it, or what is granted on the other reaches it. The link is two tuples: the
    object's `parent` names the container, and the container's `child` names the object. A table that holds no tuple at all
    lost its link too, and is reported once, as an `UngovernedTable`.
    """

    kind: Literal["table", "namespace"]
    id: str
    fga_object: str
    name: str
    #: The object of the namespace or warehouse that the name says it is in.
    container: str
    #: The halves of the link that are missing.
    missing: list[LinkHalf]
    #: Other containers that its `parent` tuples name. The repair leaves an object that has one alone.
    linked_elsewhere: list[str] = Field(default_factory=list)


class OrphanBucket(BaseModel):
    """A bucket no warehouse claims, such as one left by a warehouse deleted without a purge."""

    bucket: str


class OrphanedTrash(BaseModel):
    """A trash record in a bucket no warehouse claims any more, so the purge never reaches its bytes."""

    id: str
    uuid: str
    kind: TrashKind
    location: str


class CategoryUnavailable(BaseModel):
    """A category that could not be checked, because a source it needs did not answer."""

    category: str
    reason: str


class CategorySkipped(BaseModel):
    """A category this run did not check, because the run walks no storage. It stops the purge (`WALK_CATEGORIES`)."""

    category: str
    reason: str


class IncompleteScan(BaseModel):
    """A source that was read only in part. The categories built on it still report, and may miss findings or invent some."""

    source: str
    reason: str


class ReconcileReport(BaseModel):
    """One drift report. A category that was not checked has no entry in `counts`; its empty list does not mean clean."""

    checked_at: str
    ghost_projects: list[GhostObject] = Field(default_factory=list)
    ghost_warehouses: list[GhostObject] = Field(default_factory=list)
    unreferenced_projects: list[UnreferencedProject] = Field(default_factory=list)
    untenanted_warehouses: list[UntenantedWarehouse] = Field(default_factory=list)
    unreachable_namespaces: list[UnreachableNamespace] = Field(default_factory=list)
    ungoverned_tables: list[UngovernedTable] = Field(default_factory=list)
    unlinked_objects: list[UnlinkedObject] = Field(default_factory=list)
    ghost_tables: list[GhostObject] = Field(default_factory=list)
    ghost_namespaces: list[GhostObject] = Field(default_factory=list)
    orphan_buckets: list[OrphanBucket] = Field(default_factory=list)
    orphaned_trash: list[OrphanedTrash] = Field(default_factory=list)
    unregistered_datasets: list[UnregisteredDataset] = Field(default_factory=list)
    absent_datasets: list[AbsentDataset] = Field(default_factory=list)
    unavailable: list[CategoryUnavailable] = Field(default_factory=list)
    skipped: list[CategorySkipped] = Field(default_factory=list)
    incomplete: list[IncompleteScan] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    #: The findings that stop the purge: every count except those of `NON_GATING_CATEGORIES`.
    total: int = 0


#: The categories only the storage walk can find. The purge refuses a report that skipped them, since no bucket was read.
WALK_CATEGORIES: Final = ("unregistered_datasets", "absent_datasets")

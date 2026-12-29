"""Compares what the reconciler read, one function for each category of the drift report.

They read nothing themselves. Whether a category can be judged at all, with one of its sources unread, is their caller's to
decide.
"""

from collections.abc import Iterable, Mapping

from lakehouse.governed.fga_model import container_relation
from lakehouse.lancekit.base_refs import decoded_path, normalise
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records.trash import TrashRecord
from lakehouse.records.warehouse_records import WarehouseRecord
from lakehouse.storage.options import on_s3
from lakehouse.storage.uri import split_s3_uri
from maintenance.services.drift_report import (
    AbsentDataset,
    GhostObject,
    LinkHalf,
    OrphanBucket,
    OrphanedTrash,
    UngovernedTable,
    UnlinkedObject,
    UnreachableNamespace,
    UnreferencedProject,
    UnregisteredDataset,
    UntenantedWarehouse,
)
from maintenance.services.drift_sources import Sources, absolute_location
from maintenance.services.naming import TableIds


def ghosts(kind: str, tuple_counts: Mapping[str, int], *, record_ids: set[str]) -> list[GhostObject]:
    """The objects of `kind` that hold grants and are not in `record_ids`."""
    return [
        GhostObject(kind=kind, id=obj_id, fga_object=f"{kind}:{obj_id}", tuples=count)
        for obj_id, count in sorted(tuple_counts.items())
        if obj_id not in record_ids
    ]


def unreferenced_projects(record_ids: set[str], tuple_counts: Mapping[str, int]) -> list[UnreferencedProject]:
    return [UnreferencedProject(id=project_id) for project_id in sorted(record_ids) if not tuple_counts.get(project_id)]


def untenanted_warehouses(sources: Sources) -> list[UntenantedWarehouse]:
    """The warehouses that stood both before and after the census and lack a half of the link to their project in it.

    One being deleted is left out: its delete revokes the link before it ends the row.
    """
    before = {record.id for record in sources.warehouses_scanned or []}
    return [
        UntenantedWarehouse(id=record.id, project=record.project, missing=missing)
        for record in sources.warehouse_records or []
        if record.id in before and not record.is_being_deleted and (missing := _missing_halves(sources, f"warehouse:{record.id}", f"project:{record.project}"))
    ]


def _trashed_keys(trashed: Iterable[str]) -> set[str]:
    """The store keys of the trashed locations.

    A trash record holds a URL, whose table name is percent-encoded, while a listing and the index hold the decoded name.
    """
    return {decoded_path(location) for location in trashed}


def unregistered_datasets(*, discovered: Iterable[str], names: TableIds, trashed: set[str]) -> list[UnregisteredDataset]:
    """The discovered datasets that are no table's, no table's branch and not in the trash."""
    in_trash = _trashed_keys(trashed)
    unnamed = {uri.rstrip("/") for uri in discovered if normalise(uri) not in in_trash and names.table_of(uri) is None}
    return [UnregisteredDataset(location=location) for location in sorted(unnamed)]


def manifest_names(registered: dict[str, tuple[str, str | None]]) -> TableIds:
    """The tables the indexes record, by location."""
    return TableIds(by_location={normalise(absolute_location(root, location)): table for table, (root, location) in registered.items() if location})


def absent_datasets(*, registered: dict[str, tuple[str, str | None]], discovered: set[str], trashed: set[str]) -> list[AbsentDataset]:
    """The recorded tables whose location is not among the `discovered` datasets, those in the trash left out.

    A table with no location is only declared and has no storage yet, so it is no finding.
    """
    in_trash = _trashed_keys(trashed)
    findings: list[AbsentDataset] = []
    for table, (root, location) in registered.items():
        if not location:
            continue
        resolved = absolute_location(root, location).rstrip("/")
        if resolved in discovered or normalise(resolved) in in_trash:
            continue
        findings.append(AbsentDataset(table=table, root=root, location=resolved))
    return sorted(findings, key=lambda finding: (finding.table, finding.location))


def ungoverned_tables(sources: Sources) -> list[UngovernedTable]:
    """The tables that hold no tuple, those without a uuid among them."""
    uuids, governed = sources.table_uuids or {}, sources.grants_by_object("table")
    settled, containers = sources.settled_tables or {}, _namespace_objects(sources)
    findings: list[UngovernedTable] = []
    for table, root in sorted(sources.tables or []):
        uuid = uuids.get(table)
        if uuid is None:
            findings.append(UngovernedTable(table=table, root=root))
        elif not governed.get(uuid):
            obj = f"table:{uuid}"
            container = containers.get(table.rpartition(CATALOG_DELIMITER)[0]) if settled.get(uuid) == table else None
            missing = _missing_halves(sources, obj, container) if container is not None else []
            findings.append(UngovernedTable(table=table, root=root, fga_object=obj, container=container, missing=missing))
    return findings


def _missing_halves(sources: Sources, obj: str, container: str) -> list[LinkHalf]:
    """The halves of the link between `obj` and `container` that OpenFGA lacks."""
    missing: list[LinkHalf] = []
    if container not in sources.parents.get(obj, []):
        missing.append(container_relation(obj))
    if container not in sources.named_by.get(obj, []):
        missing.append("child")
    return missing


def _namespace_objects(sources: Sources) -> dict[str, str]:
    """The OpenFGA object of each namespace by its name. A name of one segment is a warehouse, which holds its grants as one."""
    return {name: f"namespace:{uuid}" for uuid, name in (sources.namespaces_after or {}).items() if CATALOG_DELIMITER in name}


def unlinked_objects(sources: Sources, *, warehouses: set[str]) -> list[UnlinkedObject]:
    """The standing tables and namespaces that lack a half of their link, or have a `parent` tuple naming another container.

    One that a request is moving or ending as the rows are read is left out. An object a request was still writing may be
    reported; the catalog judges it again and answers that its link stands.
    """
    grants = sources.grants_by_object("table")
    settled, names = sources.settled_tables or {}, sources.namespaces_after or {}
    standing = {
        f"table:{uuid}": table
        for table, _root in sources.tables or []
        if (uuid := (sources.table_uuids or {}).get(table)) is not None and settled.get(uuid) == table and grants.get(uuid)
    }
    before = sources.namespaces_before or {}
    settled_namespaces = sources.settled_namespaces or set()
    standing |= {f"namespace:{uuid}": name for uuid, name in names.items() if uuid in settled_namespaces and before.get(uuid) == name}
    containers = _namespace_objects(sources) | {warehouse: f"warehouse:{warehouse}" for warehouse in warehouses}
    findings: list[UnlinkedObject] = []
    for obj, name in sorted(standing.items()):
        if (container := containers.get(name.rpartition(CATALOG_DELIMITER)[0])) is None:
            continue
        missing = _missing_halves(sources, obj, container)
        elsewhere = sorted(set(sources.parents.get(obj, [])) - {container})
        if missing or elsewhere:
            kind, _, key = obj.partition(":")
            findings.append(
                UnlinkedObject(
                    kind="table" if kind == "table" else "namespace",
                    id=key,
                    fga_object=obj,
                    name=name,
                    container=container,
                    missing=missing,
                    linked_elsewhere=elsewhere,
                )
            )
    return findings


def unreachable_namespaces(namespaces: Iterable[tuple[str, str]], served: Mapping[str, str]) -> list[UnreachableNamespace]:
    """The `(namespace, root)` pairs whose namespace is not the warehouse that root serves."""
    return [UnreachableNamespace(namespace=name, root=root) for name, root in sorted(namespaces) if name != served.get(root)]


def served_by_root(warehouse_records: Iterable[WarehouseRecord], *, namespace_root: str, estate_warehouse: str) -> dict[str, str]:
    """The warehouse each root serves, the estate's own on `namespace_root`."""
    return {namespace_root: estate_warehouse, **{record.root_uri: record.id for record in warehouse_records}}


def orphaned_trash(records: list[TrashRecord], *, claimed: set[str]) -> list[OrphanedTrash]:
    """The trash records whose bucket is not in `claimed`. One whose location names no bucket is not reported."""
    out: list[OrphanedTrash] = []
    for record in records:
        location = record.location
        if not on_s3(location):
            continue
        bucket = split_s3_uri(location)[0]
        if bucket and bucket not in claimed:
            out.append(OrphanedTrash(id=record.id, uuid=record.uuid, kind=record.kind, location=location))
    return sorted(out, key=lambda o: (o.location, o.id))


def orphan_buckets(buckets: Iterable[str], *, claimed: set[str], platform: set[str]) -> list[OrphanBucket]:
    """The buckets that no warehouse claims and that are not the platform's own."""
    return [OrphanBucket(bucket=bucket) for bucket in sorted(buckets) if bucket not in claimed and bucket not in platform]

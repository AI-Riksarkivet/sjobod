"""Reports where OpenFGA, the catalog and object storage disagree about which projects, warehouses and tables exist.

It only reads what it compares, and writes nothing but the report's counts (`maintenance.services.drift_counts`). The
purge deletes bytes on the strength of this report, so whatever could not be read or was read in part must be said in it:
a zero that means "not looked at" would let the purge run on an estate nobody checked.
"""

import logging
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from fastapi.concurrency import run_in_threadpool
from lance_namespace import LanceNamespaceError
from pydantic import BaseModel

from lakehouse.database import Database
from lakehouse.governed.fga_model import container_relation
from lakehouse.lancekit.base_refs import decoded_path, normalise
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.process.log_handler import said
from lakehouse.records.trash import TrashRecord
from lakehouse.records.warehouse_records import WarehouseRecord
from lakehouse.storage.objectfs import fs_and_base
from lakehouse.storage.options import object_client, on_s3
from lakehouse.storage.uri import split_s3_uri
from maintenance.core.config import MaintenanceSettings, MaintenanceStore
from maintenance.services.discovery import discover_datasets
from maintenance.services.drift_counts import put_counts
from maintenance.services.drift_report import (
    NON_GATING_CATEGORIES,
    WALK_CATEGORIES,
    AbsentDataset,
    CategorySkipped,
    CategoryUnavailable,
    GhostObject,
    IncompleteScan,
    LinkHalf,
    OrphanBucket,
    OrphanedTrash,
    ReconcileReport,
    UngovernedTable,
    UnlinkedObject,
    UnreachableNamespace,
    UnreferencedProject,
    UnregisteredDataset,
    UntenantedWarehouse,
)
from maintenance.services.drift_sources import BucketLister, GrantCensusReader, Sources, absolute_location, load_sources
from maintenance.services.naming import TableIds


if TYPE_CHECKING:
    from lakehouse.storage.client import S3Client


log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# The detectors
# --------------------------------------------------------------------------- #


def _ghosts(kind: str, tuple_counts: Mapping[str, int], *, record_ids: set[str]) -> list[GhostObject]:
    """The objects of `kind` that hold grants and are not in `record_ids`."""
    return [
        GhostObject(kind=kind, id=obj_id, fga_object=f"{kind}:{obj_id}", tuples=count)
        for obj_id, count in sorted(tuple_counts.items())
        if obj_id not in record_ids
    ]


def _unreferenced_projects(record_ids: set[str], tuple_counts: Mapping[str, int]) -> list[UnreferencedProject]:
    return [UnreferencedProject(id=project_id) for project_id in sorted(record_ids) if not tuple_counts.get(project_id)]


def _untenanted_warehouses(sources: Sources) -> list[UntenantedWarehouse]:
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


def _unregistered_datasets(*, discovered: Iterable[str], names: TableIds, trashed: set[str]) -> list[UnregisteredDataset]:
    """The discovered datasets that are no table's, no table's branch and not in the trash."""
    in_trash = _trashed_keys(trashed)
    unnamed = {uri.rstrip("/") for uri in discovered if normalise(uri) not in in_trash and names.table_of(uri) is None}
    return [UnregisteredDataset(location=location) for location in sorted(unnamed)]


def _manifest_names(registered: dict[str, tuple[str, str | None]]) -> TableIds:
    """The tables the indexes record, by location."""
    return TableIds(by_location={normalise(absolute_location(root, location)): table for table, (root, location) in registered.items() if location})


def _absent_datasets(*, registered: dict[str, tuple[str, str | None]], discovered: set[str], trashed: set[str]) -> list[AbsentDataset]:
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


def _ungoverned_tables(sources: Sources) -> list[UngovernedTable]:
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


def _unlinked_objects(sources: Sources, *, warehouses: set[str]) -> list[UnlinkedObject]:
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


def _unreachable_namespaces(namespaces: Iterable[tuple[str, str]], served: Mapping[str, str]) -> list[UnreachableNamespace]:
    """The `(namespace, root)` pairs whose namespace is not the warehouse that root serves."""
    return [UnreachableNamespace(namespace=name, root=root) for name, root in sorted(namespaces) if name != served.get(root)]


def served_by_root(warehouse_records: Iterable[WarehouseRecord], *, namespace_root: str, estate_warehouse: str) -> dict[str, str]:
    """The warehouse each root serves, the estate's own on `namespace_root`."""
    return {namespace_root: estate_warehouse, **{record.root_uri: record.id for record in warehouse_records}}


def _orphaned_trash(records: list[TrashRecord], *, claimed: set[str]) -> list[OrphanedTrash]:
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


def _orphan_buckets(buckets: Iterable[str], *, claimed: set[str], platform: set[str]) -> list[OrphanBucket]:
    """The buckets that no warehouse claims and that are not the platform's own."""
    return [OrphanBucket(bucket=bucket) for bucket in sorted(buckets) if bucket not in claimed and bucket not in platform]


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #


_LINKS_UNNAMED = "the catalog's grant census does not name the links between objects and their containers"


def _bucket_of(root_uri: str) -> str | None:
    """The bucket of a root, or `None` for a local one."""
    if not on_s3(root_uri):
        return None
    return split_s3_uri(root_uri)[0] or None


def _first(*reasons: str | None) -> str | None:
    """The first failure among a category's sources, which the report gives as its reason.

    Categories that read the same sources must pass them in the same order, or one outage is reported two ways.
    """
    return next((reason for reason in reasons if reason), None)


def _run_category[Finding](
    report: ReconcileReport,
    category: str,
    *,
    inputs: tuple[str | None, ...],
    detect: Callable[[], list[Finding]],
) -> list[Finding]:
    """Run one detector and count its findings, or note the category as unavailable, with no count, when an input failed."""
    if (reason := _first(*inputs)) is not None:
        report.unavailable.append(CategoryUnavailable(category=category, reason=reason))
        return []
    findings = detect()
    report.counts[category] = len(findings)
    return findings


def build_report(
    sources: Sources,
    *,
    served: Mapping[str, str],
    platform_buckets: set[str],
) -> ReconcileReport:
    """Compare the sources and report where they disagree.

    Args:
        sources: What was read.
        served: The warehouse each root serves (`served_by_root`), made from `sources.warehouses_scanned`.
        platform_buckets: Buckets that need no warehouse to claim them.
    """
    report = ReconcileReport(checked_at=datetime.now(UTC).isoformat(), incomplete=list(sources.incomplete))
    project_ids = {record.id for record in sources.project_records or []}
    warehouse_ids = {record.id for record in sources.warehouse_records or []}
    tuples_and_projects = (sources.tuples_error, sources.project_records_error)
    tuples_and_warehouses = (sources.tuples_error, sources.warehouse_records_error)

    report.ghost_projects = _run_category(
        report,
        "ghost_projects",
        inputs=tuples_and_projects,
        detect=lambda: _ghosts("project", sources.grants_by_object("project"), record_ids=project_ids),
    )
    report.ghost_warehouses = _run_category(
        report,
        "ghost_warehouses",
        inputs=tuples_and_warehouses,
        detect=lambda: _ghosts("warehouse", sources.grants_by_object("warehouse"), record_ids=warehouse_ids),
    )
    report.unreferenced_projects = _run_category(
        report,
        "unreferenced_projects",
        inputs=(*tuples_and_projects, sources.projects_before_error),
        detect=lambda: _unreferenced_projects(project_ids & (sources.projects_before or set()), sources.grants_by_object("project")),
    )
    links_unnamed = _LINKS_UNNAMED if sources.tuples is not None and (sources.tuples.parents is None or sources.tuples.named_by is None) else None
    report.untenanted_warehouses = _run_category(
        report,
        "untenanted_warehouses",
        inputs=(*tuples_and_warehouses, sources.warehouses_scanned_error, links_unnamed),
        detect=lambda: _untenanted_warehouses(sources),
    )

    report.unreachable_namespaces = _run_category(
        report,
        "unreachable_namespaces",
        inputs=(sources.namespaces_error, sources.warehouses_scanned_error),
        detect=lambda: _unreachable_namespaces(sources.namespaces or [], served),
    )

    report.ghost_tables = _run_category(
        report,
        "ghost_tables",
        # A table's row is written before its first grant and stands until its trash is purged.
        inputs=(sources.tuples_error, sources.uuids_error),
        detect=lambda: _ghosts("table", sources.grants_by_object("table"), record_ids=sources.row_uuids or set()),
    )
    report.ghost_namespaces = _run_category(
        report,
        "ghost_namespaces",
        # A namespace's grants are written before its index entry, so one still being created is reported here. The catalog
        # keeps it when it judges the ghosts.
        inputs=(sources.tuples_error, sources.namespace_uuids_error),
        detect=lambda: _ghosts("namespace", sources.grants_by_object("namespace"), record_ids=sources.namespace_uuids or set()),
    )
    report.ungoverned_tables = _run_category(
        report,
        "ungoverned_tables",
        inputs=(sources.tables_error, sources.tuples_error, sources.uuids_error),
        detect=lambda: _ungoverned_tables(sources),
    )
    report.unlinked_objects = _run_category(
        report,
        "unlinked_objects",
        inputs=(sources.tables_error, sources.tuples_error, sources.uuids_error, sources.namespaces_before_error, sources.namespace_uuids_error, links_unnamed),
        detect=lambda: _unlinked_objects(sources, warehouses=set(served.values())),
    )

    claimed = {record.bucket for record in sources.warehouse_records or []}
    report.orphan_buckets = _run_category(
        report,
        "orphan_buckets",
        inputs=(sources.buckets_error, sources.warehouse_records_error),
        detect=lambda: _orphan_buckets(sources.buckets or [], claimed=claimed, platform=platform_buckets),
    )
    if sources.warehouse_records is not None and (unclaimed := _orphan_buckets(sources.young_buckets, claimed=claimed, platform=platform_buckets)):
        reason = (
            "made within the catalog's request deadline and claimed by no warehouse yet, so a create may still be writing the row that claims them; "
            f"the next sweep judges them: {', '.join(young.bucket for young in unclaimed)}"
        )
        report.incomplete.append(IncompleteScan(source="storage:buckets", reason=reason))
    report.orphaned_trash = _run_category(
        report,
        "orphaned_trash",
        inputs=(sources.trash_error, sources.warehouse_records_error),
        detect=lambda: _orphaned_trash(sources.trash or [], claimed=claimed | platform_buckets),
    )

    report.total = sum(count for name, count in report.counts.items() if name not in NON_GATING_CATEGORIES)
    return report


_UNWALKED = "this run walks no storage: the hourly audit compares the stores and leaves the bucket walk to the daily scan"


def _scannable_buckets(report: ReconcileReport, settings: MaintenanceStore, sources: Sources) -> list[str]:
    """The buckets to walk: the configured ones and every warehouse's, deactivated ones included.

    When the warehouses could not be read, only the configured ones, and the report is marked incomplete.
    """
    buckets = list(settings.sweep_buckets)
    if sources.warehouse_records_error is not None:
        report.incomplete.append(
            IncompleteScan(
                source="registry:warehouses",
                reason=f"warehouse registry unreadable, so any bucket outside the configured list went UNSCANNED: {sources.warehouse_records_error}",
            )
        )
        return buckets
    for record in sources.warehouse_records or []:
        if record.bucket not in buckets:
            buckets.append(record.bucket)
    return buckets


def _registration_drift(report: ReconcileReport, sources: Sources, datasets: list[tuple[str, str]], *, walked_buckets: list[str]) -> None:
    """Compare the datasets the walk found with the tables the catalog records, in both directions.

    Both categories are unavailable when the tables or the trash could not be read: every dataset, or every dropped table,
    would be a finding.

    Args:
        report: Takes the findings.
        sources: What was read before the walk.
        datasets: `(uri, key)` of each dataset found.
        walked_buckets: Every bucket that was listed, those holding no dataset included.
    """
    if (unread := _first(sources.tables_error, sources.trash_error)) is not None:
        report.unavailable.extend(CategoryUnavailable(category=category, reason=unread) for category in ("unregistered_datasets", "absent_datasets"))
        return
    trashed = {record.location for record in (sources.trash or []) if record.location}
    report.unregistered_datasets = _unregistered_datasets(
        discovered=[uri for uri, _key in datasets],
        names=_manifest_names(sources.table_locations or {}),
        trashed=trashed,
    )
    report.counts["unregistered_datasets"] = len(report.unregistered_datasets)
    walked = {f"s3://{bucket}" for bucket in walked_buckets}
    candidates = _absent_datasets(
        registered=sources.table_locations or {},
        discovered={uri.rstrip("/") for uri, _key in datasets},
        trashed=trashed,
    )
    report.absent_datasets = [f for f in candidates if any(f.location.startswith(f"{prefix}/") for prefix in walked)]
    report.counts["absent_datasets"] = len(report.absent_datasets)
    # A table in a bucket that was not walked is unknown, so it makes the report incomplete.
    for finding in candidates:
        if finding not in report.absent_datasets:
            report.incomplete.append(
                IncompleteScan(
                    source="catalog:tables",
                    reason=f"{finding.table} is registered at {finding.location}, outside every scanned bucket — its bytes were not looked for",
                )
            )


def _skip_walk(report: ReconcileReport) -> None:
    """Mark the walk's categories as skipped."""
    report.skipped.extend(CategorySkipped(category=category, reason=_UNWALKED) for category in WALK_CATEGORIES)


def _walk_storage(report: ReconcileReport, settings: MaintenanceStore, sources: Sources) -> None:
    """List every bucket for its datasets and report what the catalog and storage disagree about. Never raises.

    The walk costs about two requests a directory. Whatever it could not read marks the report unavailable or incomplete,
    and either stops the purge.
    """
    buckets = _scannable_buckets(report, settings, sources)
    try:
        fs, _ = fs_and_base(f"s3://{settings.s3_bucket}", settings.storage_options())
    except Exception as exc:  # noqa: BLE001 — a storage failure costs the walk's categories, never the report
        reason = f"object storage unreachable: {said(exc)}"
        report.unavailable.extend(CategoryUnavailable(category=category, reason=reason) for category in WALK_CATEGORIES)
        report.incomplete.extend(
            IncompleteScan(source=f"storage:{bucket}", reason=f"the bucket walk could not open object storage: {said(exc)}") for bucket in buckets
        )
        return
    datasets: list[tuple[str, str]] = []
    walked_buckets: list[str] = []
    for bucket in buckets:
        try:
            found = discover_datasets(fs, bucket, max_depth=settings.discovery_max_depth)
        except Exception as exc:
            log.warning("reconcile_bucket_discovery_failed", extra={"bucket": bucket}, exc_info=exc)
            report.incomplete.append(IncompleteScan(source=f"storage:{bucket}", reason=f"dataset discovery failed: {said(exc)}"))
            continue
        walked_buckets.append(bucket)
        datasets.extend((uri, uri.removeprefix("s3://")) for uri in found.uris)
        for prefix in found.truncated:
            report.incomplete.append(IncompleteScan(source=f"storage:{bucket}", reason=f"depth limit reached at {prefix} — datasets under it were not walked"))
    _registration_drift(report, sources, datasets, walked_buckets=walked_buckets)


class Reconciled(BaseModel):
    """A drift report and what it was built from, so that acting on the report needs no second read, which could differ."""

    report: ReconcileReport
    sources: Sources


async def reconcile(
    settings: MaintenanceSettings,
    grants: GrantCensusReader | None = None,
    *,
    database: Database,
    control_root: str | None = None,
    namespace_root: str | None = None,
    platform_buckets: Iterable[str] | None = None,
    bucket_client: BucketLister | None = None,
) -> Reconciled:
    """Compare the stores without walking storage, for the hourly audit. The purge refuses this report.

    Args:
        settings: The service's settings.
        grants: Reads the grant census. Without it every category built on grants is unavailable.
        database: The catalog's database.
        control_root: Its bucket counts as the platform's. Defaults to `settings.resolved_control_root`.
        namespace_root: The estate's own root. Defaults to the configured bucket.
        platform_buckets: Buckets that need no warehouse to claim them. Defaults to `settings.platform_buckets`.
        bucket_client: Lists the buckets. By default one is made from maintenance's own credentials.
    """
    found = await _compare_stores(
        settings,
        grants,
        database=database,
        control_root=control_root,
        namespace_root=namespace_root,
        platform_buckets=platform_buckets,
        bucket_client=bucket_client,
    )
    _skip_walk(found.report)
    await _publish(found.report, database)
    return found


async def reconcile_walking(
    settings: MaintenanceSettings,
    grants: GrantCensusReader | None = None,
    *,
    database: Database,
    control_root: str | None = None,
    namespace_root: str | None = None,
    platform_buckets: Iterable[str] | None = None,
    bucket_client: BucketLister | None = None,
) -> Reconciled:
    """Compare the stores and walk every bucket, for the daily scan. The arguments are those of `reconcile`."""
    found = await _compare_stores(
        settings,
        grants,
        database=database,
        control_root=control_root,
        namespace_root=namespace_root,
        platform_buckets=platform_buckets,
        bucket_client=bucket_client,
    )
    await run_in_threadpool(_walk_storage, found.report, settings, found.sources)
    await _publish(found.report, database)
    return found


async def _compare_stores(
    settings: MaintenanceSettings,
    grants: GrantCensusReader | None,
    *,
    database: Database,
    control_root: str | None,
    namespace_root: str | None,
    platform_buckets: Iterable[str] | None,
    bucket_client: BucketLister | None,
) -> Reconciled:
    """Read every source once and build the report, without the walk's categories."""
    resolved_control_root = control_root or settings.resolved_control_root
    resolved_namespace_root = namespace_root or f"s3://{settings.s3_bucket}"
    storage_options = settings.storage_options()
    own_client: S3Client | None = None
    if bucket_client is None and on_s3(resolved_namespace_root):
        bucket_client = own_client = object_client(storage_options)

    platform = {b for b in (platform_buckets if platform_buckets is not None else settings.platform_buckets) if b}
    for uri in (resolved_control_root, resolved_namespace_root):
        if (bucket := _bucket_of(uri)) is not None:
            platform.add(bucket)

    try:
        sources = await load_sources(
            grants=grants,
            database=database,
            namespace_root=resolved_namespace_root,
            storage_options=storage_options,
            bucket_client=bucket_client,
            settle_seconds=settings.catalog_request_deadline_s,
        )
    finally:
        if own_client is not None:
            own_client.close()
    report = build_report(
        sources,
        served=served_by_root(sources.warehouses_scanned or [], namespace_root=resolved_namespace_root, estate_warehouse=settings.estate_warehouse),
        platform_buckets=platform,
    )
    return Reconciled(report=report, sources=sources)


async def _publish(report: ReconcileReport, database: Database) -> None:
    """Record the finished report's counts, which every replica exports, and log it. Call it after the walk, which adds categories.

    Counts the database does not take are logged, and the last ones stand until the next report.
    """
    try:
        async with database.writing() as session:
            await put_counts(session, report.counts)
    except LanceNamespaceError as exc:
        log.warning("maintenance_drift_counts_not_recorded", extra={"error": said(exc)})
    log.info(
        "reconcile_report",
        extra={
            "total": report.total,
            "counts": report.counts,
            "unavailable": [u.category for u in report.unavailable],
            "incomplete": len(report.incomplete),
        },
    )

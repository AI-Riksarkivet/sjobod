"""Reads what the drift report compares: the grants, the rows of the catalog's database, the namespace indexes and the buckets.

A source that did not answer, or was read in part, is recorded with its reason, so that the report can say so. A zero that
means "not looked at" would let the purge run on an estate nobody checked.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from functools import partial
from time import monotonic
from typing import Final, Protocol

import pyarrow.fs as pafs
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import TextClause, text
from sqlmodel.ext.asyncio.session import AsyncSession

from lakehouse.database import Database
from lakehouse.lancekit import reserved_segments
from lakehouse.lancekit.lance_session import fresh_session, open_dataset
from lakehouse.lancekit.manifest_ids import catalog_id
from lakehouse.maintenance_doors import GrantCensusResponse
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.process.log_handler import said
from lakehouse.records import governed_objects, namespace_index, table_rows, trash
from lakehouse.records.project_records import ProjectRecord, standing_projects
from lakehouse.records.trash import TrashRecord
from lakehouse.records.warehouse_records import WarehouseRecord, standing_warehouses
from lakehouse.storage.objectfs import fs_and_base
from lakehouse.storage.options import StorageOptions, on_s3
from maintenance.core.config import shared_lance_session
from maintenance.services.drift_report import IncompleteScan


log = logging.getLogger(__name__)


#: A root's index of its namespaces and tables. The purge reads the same one before it deletes: from a wrong path it would
#: find no live table and delete them all.
MANIFEST_DIR = reserved_segments.NAMESPACE_INDEX
_MANIFEST_NAMESPACE_TYPE = "namespace"
_MANIFEST_TABLE_TYPE = "table"


def _reason(source: str, exc: BaseException) -> str:
    return f"{source}: {type(exc).__name__}: {exc}"


async def _read_async[T](source: str, awaitable: Awaitable[T]) -> tuple[T | None, str | None]:
    """Await one source: its value, or `None` and why it failed. Never raises."""
    try:
        return (await awaitable), None
    except Exception as exc:
        log.warning("reconcile_source_unavailable", extra={"source": source, "error": said(exc)}, exc_info=exc)
        return None, _reason(source, exc)


async def _read_blocking[**P, T](source: str, fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> tuple[T | None, str | None]:
    """As `_read_async`, for a blocking call, which runs in the thread pool."""
    return await _read_async(source, run_in_threadpool(fn, *args, **kwargs))


def _top_level_namespaces(root: str, storage_options: StorageOptions) -> list[str]:
    """The top-level namespaces `root`'s index records, sorted. A root with no index yet has none.

    A namespace has no directory, so listing the root would find none.
    """
    fs, base = fs_and_base(root, storage_options)
    # Opening an index that is not there raises, which would report a new root as unreadable.
    if fs.get_file_info(f"{base}/{MANIFEST_DIR}/_versions").type != pafs.FileType.Directory:
        return []
    manifest_uri = f"s3://{base}/{MANIFEST_DIR}" if on_s3(root) else f"{base}/{MANIFEST_DIR}"
    dataset = open_dataset(manifest_uri, storage_options=storage_options.in_clear(), session=shared_lance_session())
    table = dataset.to_table(columns=["object_id", "object_type"])
    return sorted(
        {
            catalog_id(str(object_id))
            for object_id, object_type in zip(table.column("object_id").to_pylist(), table.column("object_type").to_pylist(), strict=True)
            if object_type == _MANIFEST_NAMESPACE_TYPE and object_id and CATALOG_DELIMITER not in str(object_id)
        }
    )


def _tables(root: str, storage_options: StorageOptions) -> list[tuple[str, str | None]]:
    """The full id and the recorded location of every table in `root`'s index, sorted. A root with no index yet has none.

    A location may be null or relative to the root (`lance_docs/ns_catalog/catalog/dir/index.md`).
    """
    fs, base = fs_and_base(root, storage_options)
    if fs.get_file_info(f"{base}/{MANIFEST_DIR}/_versions").type != pafs.FileType.Directory:
        return []
    manifest_uri = f"s3://{base}/{MANIFEST_DIR}" if on_s3(root) else f"{base}/{MANIFEST_DIR}"
    dataset = open_dataset(manifest_uri, storage_options=storage_options.in_clear(), session=shared_lance_session())
    # The spec does not promise the `location` column on an index an older writer made. Without it no location is known.
    wanted = ["object_id", "object_type"] + (["location"] if "location" in dataset.schema.names else [])
    table = dataset.to_table(columns=wanted)
    locations = table.column("location").to_pylist() if "location" in wanted else [None] * table.num_rows
    return sorted(
        {
            (catalog_id(str(object_id)), str(location) if location else None)
            for object_id, object_type, location in zip(table.column("object_id").to_pylist(), table.column("object_type").to_pylist(), locations, strict=True)
            if object_type == _MANIFEST_TABLE_TYPE and object_id
        }
    )


def _tables_across(roots: list[str], storage_options: StorageOptions) -> tuple[list[tuple[str, str]], list[tuple[str, str]], dict[str, tuple[str, str | None]]]:
    """Read every root's index for its tables. A root that cannot be read is returned with why, and the others still count.

    Returns:
        `(table, root)` pairs, `(root, reason)` for each unreadable root, and each table's `(root, location)`.
    """
    found: set[tuple[str, str]] = set()
    unreadable: list[tuple[str, str]] = []
    locations: dict[str, tuple[str, str | None]] = {}
    for root in roots:
        try:
            rows = _tables(root, storage_options)
        except Exception as exc:  # noqa: BLE001 — one unreachable bucket must not stop the whole scan
            unreadable.append((root, f"{type(exc).__name__}: {exc}"))
            continue
        found |= {(name, root) for name, _location in rows}
        for name, location in rows:
            locations[name] = (root, location)
    return sorted(found), unreadable, locations


def _top_level_namespaces_across(roots: list[str], storage_options: StorageOptions) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Read every root's index for its top-level namespaces. A root that cannot be read is returned with why.

    Returns:
        `(namespace, root)` pairs, and `(root, reason)` for each unreadable root.
    """
    found: set[tuple[str, str]] = set()
    unreadable: list[tuple[str, str]] = []
    for root in roots:
        try:
            found |= {(name, root) for name in _top_level_namespaces(root, storage_options)}
        except Exception as exc:  # noqa: BLE001 — one unreachable bucket must not stop the whole scan
            unreadable.append((root, f"{type(exc).__name__}: {exc}"))
    return sorted(found), unreadable


class BucketLister(Protocol):
    """The one call the report makes on an S3 client."""

    def list_buckets(self) -> Mapping[str, object]: ...


class _BucketListing(BaseModel):
    """The buckets of one listing, those too young to judge apart, and why it is not the whole list when it is not."""

    names: list[str]
    young: list[str]
    truncation: str | None


def _list_bucket_names(client: BucketLister, *, settled_before: datetime) -> _BucketListing:
    """Every bucket the credentials can see, sorted, with those made at or after `settled_before` apart.

    A warehouse's create makes its bucket before it writes the row that claims it, so a young bucket may still be claimed.
    A bucket the store gives no creation date is judged like an old one.
    """
    response = client.list_buckets()
    names: list[str] = []
    young: list[str] = []
    listed = response.get("Buckets")
    for bucket in listed if isinstance(listed, list) else []:
        if not isinstance(bucket, dict) or not (name := bucket.get("Name")):
            continue
        made = bucket.get("CreationDate")
        (young if isinstance(made, datetime) and made >= settled_before else names).append(str(name))
    truncated = response.get("ContinuationToken") or response.get("NextContinuationToken") or response.get("IsTruncated")
    truncation = f"ListBuckets returned a continuation cursor — these {len(names) + len(young)} bucket(s) are ONE PAGE, not the estate" if truncated else None
    return _BucketListing(names=sorted(names), young=sorted(young), truncation=truncation)


def absolute_location(root: str, location: str) -> str:
    """A recorded location made absolute: one with no scheme is relative to the root that records it."""
    return location if "://" in location else f"{root.rstrip('/')}/{location.lstrip('/')}"


class Sources(BaseModel):
    """Everything the report reads. Each source holds its value, or `None` and why it failed."""

    #: The grants of the whole store, counted once, so every category built on them sees the same store.
    tuples: GrantCensusResponse | None = None
    tuples_error: str | None = None
    project_records: list[ProjectRecord] | None = None
    project_records_error: str | None = None
    #: The projects that stood before the grants were read. Only these can be unreferenced: a create commits a project's row
    #: together with its grant, so a later project may have a grant the census missed.
    projects_before: set[str] | None = None
    projects_before_error: str | None = None
    #: The warehouses that stood before the indexes were read, and whose roots were read. A namespace is judged against these.
    warehouses_scanned: list[WarehouseRecord] | None = None
    warehouses_scanned_error: str | None = None
    #: Buckets made within the catalog's request deadline, which a create may still be claiming.
    young_buckets: list[str] = Field(default_factory=list)
    warehouse_records: list[WarehouseRecord] | None = None
    warehouse_records_error: str | None = None
    trash: list[TrashRecord] | None = None
    trash_error: str | None = None
    #: `(namespace, root)` pairs.
    namespaces: list[tuple[str, str]] | None = None
    namespaces_error: str | None = None
    #: `(table, root)` pairs.
    tables: list[tuple[str, str]] | None = None
    #: Each table's `(root, location)`, from the same read as `tables`.
    table_locations: dict[str, tuple[str, str | None]] | None = None
    tables_error: str | None = None
    #: Each table's uuid, from the row that holds its location. A table no row holds is absent.
    table_uuids: dict[str, str] | None = None
    #: The uuid of every table row, whether in the trash or still being created. While its row stands, a table's grants are
    #: no ghost's.
    row_uuids: set[str] | None = None
    #: The name of each table that is live and that no request is changing, by uuid.
    settled_tables: dict[str, str] | None = None
    uuids_error: str | None = None
    #: The name of each namespace the indexes recorded before the grants were read, by uuid.
    namespaces_before: dict[str, str] | None = None
    namespaces_before_error: str | None = None
    #: The same, read after the grants.
    namespaces_after: dict[str, str] | None = None
    #: The recorded namespaces that no request is changing.
    settled_namespaces: set[str] | None = None
    #: The uuid of every namespace that stands (`_read_standing_namespaces`).
    namespace_uuids: set[str] | None = None
    namespace_uuids_error: str | None = None
    buckets: list[str] | None = None
    buckets_error: str | None = None
    incomplete: list[IncompleteScan] = Field(default_factory=list)

    @property
    def parents(self) -> dict[str, list[str]]:
        """The containers each object names in its own tuples; empty where the census was not read or names none."""
        return (self.tuples.parents if self.tuples else None) or {}

    @property
    def named_by(self) -> dict[str, list[str]]:
        """The containers whose `child` tuples name each object; empty as `parents` is."""
        return (self.tuples.named_by if self.tuples else None) or {}

    def grants_by_object(self, object_type: str) -> dict[str, int]:
        """How many grants each object of a type holds; empty where the census was not read."""
        return (self.tuples.counts_by_type.get(object_type) if self.tuples else None) or {}

    def live_tables(self) -> dict[str, str] | None:
        """Each live table's location by its uuid, or `None` unless every root and every row was read."""
        if self.table_uuids is None or self.table_locations is None or self.uuids_error or self.tables_error:
            return None
        if any(scan.source.startswith("catalog:tables") for scan in self.incomplete):
            return None
        return {
            uuid: absolute_location(found[0], location)
            for table, uuid in self.table_uuids.items()
            if (found := self.table_locations.get(table)) is not None and (location := found[1])
        }


_FGA_ABSENT = "no grant census is wired into this process, so authz-vs-registry drift cannot be checked"
_FGA_OFF = "authorization is off in the catalog, so authz-vs-registry drift cannot be checked"

#: Counts the grants OpenFGA holds, or answers `None` when authorization is off in the catalog. Raises when it cannot.
type GrantCensusReader = Callable[[], GrantCensusResponse | None]


async def _fga_source(grants: GrantCensusReader | None) -> tuple[GrantCensusResponse | None, str | None]:
    """The grant census, or why there is none.

    The catalog refuses a census it could not read to the end, since a short one would report governed tables as ungoverned
    and hide ghosts.
    """
    if grants is None:
        return None, _FGA_ABSENT
    census, error = await _read_blocking("fga:tuples", grants)
    if error is not None:
        return None, error
    if census is None:
        return None, _FGA_OFF
    return census, None


async def _registry_rows[T](source: str, database: Database, read: Callable[[AsyncSession], Awaitable[T]]) -> tuple[T | None, str | None]:
    """What `read` answers from the catalog's database, or `None` and why it failed."""

    async def rows() -> T:
        async with database.reading() as session:
            return await read(session)

    return await _read_async(source, rows())


async def _bucket_source(sources: Sources, bucket_client: BucketLister | None, *, settle_seconds: float) -> tuple[list[str] | None, str | None]:
    """The bucket names, or why there are none. Notes a partial listing and the young buckets on `sources`."""
    if bucket_client is None:
        return None, "no S3 client is wired into this process, so bucket residue cannot be checked"
    settled_before = datetime.now(UTC) - timedelta(seconds=settle_seconds)
    listing, error = await _read_blocking("storage:buckets", _list_bucket_names, bucket_client, settled_before=settled_before)
    if listing is None:
        return None, error
    if listing.truncation:
        sources.incomplete.append(IncompleteScan(source="storage:buckets", reason=listing.truncation))
    sources.young_buckets = listing.young
    return listing.names, None


#: Takes a transaction id of its own, which is above every id given before. A snapshot's `xmax` is no such bound: the newest
#: open transaction can hold that very id.
_HORIZON: Final = text("SELECT pg_current_xact_id()::text::bigint")
#: The oldest transaction still open on the server, or the next id to be given when none is.
_OLDEST_OPEN: Final = text("SELECT pg_snapshot_xmin(pg_current_snapshot())::text::bigint")
#: The longest pause between two looks at the oldest open transaction.
_SETTLE_PAUSE_CAP_SECONDS: Final = 1.0


async def _snapshot_bound(database: Database, statement: TextClause) -> int:
    """Read one transaction id with `statement`, in a transaction of its own."""
    async with database.reading() as session:
        return int((await (await session.connection()).execute(statement)).scalar_one())


async def _settled(database: Database, *, within: float) -> str | None:
    """Wait until every transaction open at the call has ended, and return `None`, or why the wait failed.

    A create writes a project's or warehouse's grant before the transaction that writes its row commits. A census read in
    between counts a grant whose row cannot be read yet, and the object would look like a ghost. Once those transactions
    have ended, each row reads as it ended up.

    Args:
        database: The catalog's database. The wait covers every transaction on its server, other databases' included.
        within: The catalog's request deadline in seconds. No create outlives it, so the wait stops there.
    """
    try:
        horizon = await _snapshot_bound(database, _HORIZON)
        deadline = monotonic() + within
        pause = 0.05
        while await _snapshot_bound(database, _OLDEST_OPEN) <= horizon:
            if (left := deadline - monotonic()) <= 0:
                return (
                    f"registry:cutoff: a transaction open on the catalog's database when the grant census was read was still open "
                    f"{within:g} s later, so the rows it may write could not be read as they end"
                )
            await asyncio.sleep(min(pause, left))
            pause = min(pause * 2, _SETTLE_PAUSE_CAP_SECONDS)
    except Exception as exc:
        log.warning("reconcile_source_unavailable", extra={"source": "registry:cutoff", "error": said(exc)}, exc_info=exc)
        return _reason("registry:cutoff", exc)
    return None


async def _scan_manifests(sources: Sources, *, roots: list[str], storage_options: StorageOptions) -> None:
    """Read every root's index for its namespaces and its tables, into `sources`."""
    recorded, sources.namespaces_before_error = await _read_blocking(
        "catalog:namespace_index", partial(namespace_index.recorded_namespaces, session=shared_lance_session()), roots, storage_options
    )
    sources.namespaces_before = None if recorded is None else recorded.by_uuid
    scanned, sources.namespaces_error = await _read_blocking("catalog:namespaces", _top_level_namespaces_across, roots, storage_options)
    if scanned is not None:
        sources.namespaces, unreadable_roots = scanned
        sources.incomplete.extend(IncompleteScan(source=f"catalog:namespaces:{root}", reason=reason) for root, reason in unreadable_roots)
    scanned_tables, sources.tables_error = await _read_blocking("catalog:tables", _tables_across, roots, storage_options)
    if scanned_tables is not None:
        sources.tables, unreadable_table_roots, sources.table_locations = scanned_tables
        sources.incomplete.extend(IncompleteScan(source=f"catalog:tables:{root}", reason=reason) for root, reason in unreadable_table_roots)


async def load_sources(
    *,
    grants: GrantCensusReader | None,
    database: Database,
    namespace_root: str,
    storage_options: StorageOptions,
    bucket_client: BucketLister | None,
    settle_seconds: float,
) -> Sources:
    """Read every source. Never raises: a source that fails is noted, and the others are still read.

    The order keeps an object that is created during the run from being reported as drift:

    1. The projects and warehouses that stand before the grants are read.
    2. The indexes. A table's grant is written before an index names it, so the census read next counts it.
    3. The grant census and the bucket list.
    4. A wait for the transactions open at that moment (`_settled`). If it fails, step 5 is not read.
    5. The rows the grants and buckets are compared with. An object the census counted has its row by now.

    Args:
        grants: Reads the grant census.
        database: The catalog's database.
        namespace_root: The estate's own root, read beside every warehouse's.
        storage_options: How to reach the store.
        bucket_client: Lists the buckets.
        settle_seconds: The catalog's request deadline: how long step 4 may wait, and how old a bucket must be to be judged.
    """
    sources = Sources()
    (before, sources.projects_before_error), (sources.warehouses_scanned, sources.warehouses_scanned_error) = await asyncio.gather(
        _registry_rows("registry:projects", database, standing_projects),
        _registry_rows("registry:warehouses", database, standing_warehouses),
    )
    sources.projects_before = None if before is None else {record.id for record in before}
    if sources.warehouses_scanned is None:
        sources.namespaces_error = sources.namespaces_before_error = sources.tables_error = sources.warehouses_scanned_error
    else:
        warehouse_roots = sorted({record.root_uri for record in sources.warehouses_scanned})
        await _scan_manifests(sources, roots=[namespace_root, *(r for r in warehouse_roots if r != namespace_root)], storage_options=storage_options)
    (sources.tuples, sources.tuples_error), (sources.buckets, sources.buckets_error) = await asyncio.gather(
        _fga_source(grants), _bucket_source(sources, bucket_client, settle_seconds=settle_seconds)
    )
    if (unsettled := await _settled(database, within=settle_seconds)) is not None:
        sources.project_records_error = sources.warehouse_records_error = sources.trash_error = sources.uuids_error = sources.namespace_uuids_error = unsettled
        return sources
    (
        (sources.project_records, sources.project_records_error),
        (sources.warehouse_records, sources.warehouse_records_error),
        (sources.trash, sources.trash_error),
        (rows, sources.uuids_error),
    ) = await asyncio.gather(
        _registry_rows("registry:projects", database, standing_projects),
        _registry_rows("registry:warehouses", database, standing_warehouses),
        _registry_rows("registry:trash", database, trash.every),
        _registry_rows("rows:tables", database, table_rows.every_table),
    )
    if rows is not None:
        sources.row_uuids = {row.uuid for row in rows}
        sources.settled_tables = {row.uuid: row.name for row in rows if not row.dropped and row.owed_step is None}
        if sources.table_locations is not None:
            sources.table_uuids = _uuids_of(sources.table_locations, rows)
    sources.namespace_uuids_error = await _read_standing_namespaces(sources, database, namespace_root=namespace_root, storage_options=storage_options)
    return sources


async def _read_standing_namespaces(sources: Sources, database: Database, *, namespace_root: str, storage_options: StorageOptions) -> str | None:
    """Read into `sources` every namespace that an index records or whose row keeps its grants, or answer why it is unknown.

    One root that cannot be read, or one namespace with no uuid, leaves all of it unread: a short answer would report
    live namespaces as ghosts. A request can move a namespace between the two reads here, so a ghost found with this is only
    a candidate, which the catalog judges again before it revokes anything.
    """
    if sources.warehouse_records is None:
        return sources.warehouse_records_error
    rows, error = await _registry_rows("rows:namespaces", database, governed_objects.namespace_rows)
    if rows is None:
        return error
    roots = list(dict.fromkeys(root.rstrip("/") for root in [namespace_root, *(record.root_uri for record in sources.warehouse_records)]))
    # A session of its own: the shared one can answer from its cache for files that are gone.
    recorded, error = await _read_blocking(
        "catalog:namespace_index", partial(namespace_index.recorded_namespaces, session=fresh_session()), roots, storage_options
    )
    if recorded is None:
        return error
    if recorded.unidentified:
        return f"catalog:namespace_index: namespaces carrying no uuid, whose grants cannot be told apart: {', '.join(recorded.unidentified)}"
    changing = {uuid for uuid, row in rows.items() if row.keeps_its_grants}
    sources.namespaces_after = recorded.by_uuid
    sources.settled_namespaces = set(recorded.by_uuid) - changing
    sources.namespace_uuids = set(recorded.by_uuid) | changing
    return None


def _uuids_of(registered: dict[str, tuple[str, str | None]], rows: list[table_rows.TableRow]) -> dict[str, str]:
    """The uuid of each recorded table that a row holds."""
    # Matched by location, since a rename during the run changes the row's name and not its location.
    by_path = {row.path: row.uuid for row in rows}
    live: dict[str, str] = {}
    for table, (root, location) in registered.items():
        if location and (uuid := by_path.get(table_rows.claimed_path(absolute_location(root, location)))) is not None:
            live[table] = uuid
    return live

"""A table may keep its data files in a second bucket, a data base, and those files are reclaimed with the rest of it.

Lance's own cleanup leaves them. On pylance 13.0.0 `cleanup_old_versions` deletes nothing outside the table's root,
although `lance_docs/lance/guide/read_and_write.md` says it does, so maintenance deletes them itself.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Generator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import ModuleType
from typing import Any
from urllib.parse import quote

import boto3
import lance
import psycopg
import pyarrow as pa
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from lance_namespace import ConcurrentModificationError, ErrorCode, InvalidInputError, LanceNamespace
from pydantic import SecretStr

from catalog.api import commit_reconcile, events_relay, owed_steps, security
from catalog.api.authz import object_grants
from catalog.api.dependencies import get_control_emitter
from catalog.api.ticks import Tick
from catalog.core import native
from catalog.core.config import get_settings
from catalog.services import commit_attempts, directory_endings, kept_directories, object_endings, table_claims, table_rows
from catalog.services.request_lease import LEASE
from catalog.services.tables import rename
from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream
from lakehouse.database import Database
from lakehouse.lancekit.base_refs import decoded_path, normalise
from lakehouse.naming import UUID_PROPERTY
from lakehouse.problems.ns_errors import DatabaseUnansweredError, TransactionRolledBackError
from lakehouse.records import base_registry, data_directories
from lakehouse.records.base_registry import BaseOrigin, BaseRole, RecordedBase
from lakehouse.storage.client import S3Client
from lakehouse.storage.credential import S3KeyPair
from lakehouse.storage.errors import StoreUnansweredError
from lakehouse.storage.objectfs import lance_storage_options
from lakehouse.storage.options import StorageOptions
from lakehouse.storage.stored_objects import FILE_AUDIT_LOGGER
from maintenance.core.config import MaintenanceSettings
from maintenance.services import base_reclaim, purge, table_pass
from maintenance.services.drift_report import CATEGORIES, ReconcileReport
from maintenance.services.due import TableIds
from maintenance.services.expiry import HISTORY_FENCED, DatasetResult
from maintenance.services.naming import policy_owners, row_at
from maintenance.services.plan import PlanContext
from tests import seeding
from tests.app_state import app_of
from tests.callers import person
from tests.control_emitter_double import ControlEmitterDouble
from tests.exported_points import Exported
from tests.integration import residue_task
from tests.integration.maintenance_vend_doors import CATALOG_URL, catalog_doors, described_by, maintain_tier_door
from tests.integration.stock_commits import commit_first_version
from tests.postgres_server import PostgresDatabase


def _deleted(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Returns the path of each object that a delete was logged for."""
    return [
        str(getattr(record, "file_audit.path"))
        for record in caplog.records
        if record.name == FILE_AUDIT_LOGGER and getattr(record, "file_audit.mode", None) == "delete"
    ]


def _ids(start: int, stop: int) -> pa.Table:
    return pa.table({"id": pa.array(range(start, stop), pa.int64())})


class _Estate:
    """A catalog on one bucket, with a second bucket approved as a data base."""

    def __init__(self, url: str, client: TestClient, bucket: str, second: str, database: Database) -> None:
        self.database = database
        self.url = url
        self.client = client
        self.overrides = app_of(client).dependency_overrides
        self.bucket = bucket
        self.second = second
        self.root = f"s3://{bucket}"
        self.data_base = f"s3://{second}/data"
        self.key = lance_storage_options(url, S3KeyPair(access_key_id="test", secret_access_key=SecretStr("test")), "us-east-1")
        self.s3: S3Client = boto3.client("s3", endpoint_url=url, aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
        assert client.post("/v1/namespace/lance_catalog$db/create", json={}).status_code == 200

    def creating(self, table: str, rows: pa.Table, *, mode: str | None = None, based: bool = True, key: str | None = None) -> Response:
        """The answer to a create of `table`, with its data files on the data base if `based`, under the idempotency `key`."""
        params = {**({"data_base": self.data_base} if based else {}), **({"mode": mode} if mode else {})}
        headers = {"Content-Type": ARROW_STREAM_MEDIA_TYPE, **({"Idempotency-Key": key} if key else {})}
        return self.client.post(f"/v1/table/{quote(table, safe='$')}/create", params=params, content=encode_arrow_stream(rows), headers=headers)

    def create(self, table: str, rows: pa.Table, *, mode: str | None = None, based: bool = True) -> str:
        """Creates `table` with its data files on the data base if `based`, and returns its location."""
        answer = self.creating(table, rows, mode=mode, based=based)
        assert answer.status_code == 200, answer.text
        return str(answer.json()["location"])

    def write_own(self, location: str) -> lance.LanceDataset:
        """Writes a dataset at `location` without the catalog, its data files on the data base in a directory of the same name."""
        return lance.write_dataset(
            _ids(0, 3),
            location,
            storage_options=self.key.in_clear(),
            data_storage_version="2.2",
            enable_stable_row_ids=True,
            initial_bases=[lance.DatasetBasePath(f"{self.data_base}/{location.rpartition('/')[2]}", is_dataset_root=False, name="data")],
            target_bases=["data"],
        )

    def door(self, table: str, action: str, **body: object) -> None:
        answer = self.client.post(f"/v1/table/{quote(table, safe='$')}/{action}", json=body)
        assert answer.status_code == 200, f"{action} {table!r}: {answer.text}"

    def directory(self, location: str) -> str:
        """Returns the directory the table was given on the data base, as its base record names it."""
        record = base_registry.read_base_record(self.database, location)
        assert record is not None, "precondition: the create recorded the table's bases"
        directories = [entry.path for entry in record.entries if entry.role is base_registry.BaseRole.DATA]
        assert len(directories) == 1, f"precondition: one data directory, under the approved base: {record}"
        return directories[0]

    def keys(self, bucket: str, prefix: str) -> dict[str, int]:
        """Returns the size of each object under `prefix`, by key."""
        pages = self.s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
        return {str(entry["Key"]): int(entry["Size"]) for page in pages for entry in page.get("Contents", [])}

    def files(self, directory: str) -> dict[str, int]:
        """Returns the size of each file in a data directory, by its name there."""
        bucket, _, prefix = directory.partition("/")
        return {key.removeprefix(f"{prefix}/"): size for key, size in self.keys(bucket, f"{prefix}/").items()}

    def maintenance(self, **extra: object) -> MaintenanceSettings:
        return MaintenanceSettings.model_validate(
            {
                "s3_endpoint": self.url,
                "s3_access_key_id": "test",
                "s3_secret_access_key": "test",
                "s3_bucket": self.bucket,
                "control_root": self.root,
                **extra,
            }
        )

    def maintained(self, table: str, location: str, *, now: datetime) -> DatasetResult:
        """Runs a maintenance pass at the time `now`, with every version but the current one reclaimable."""
        described = {name: self.client.post(f"/v1/namespace/{name}/describe", json={}) for name in (table.split("$")[0], table.rpartition("$")[0])}
        assert [answer.status_code for answer in described.values()] == [200, 200], [answer.text for answer in described.values()]
        settings = self.maintenance(min_versions_to_expire=1, catalog_url=CATALOG_URL)
        ids = TableIds(
            by_location={normalise(location): table},
            namespace_uuids={name: str(answer.json()["properties"][UUID_PROPERTY]) for name, answer in described.items()},
        )
        held = row_at(self.database, location)
        assert held is not None, f"no row holds {location}"
        readings = table_pass.PassReadings(
            table_ids=ids,
            context=PlanContext(policy=None, now=now, older_than=timedelta(0)),
            held=held,
            owners=policy_owners(ids, table, database=self.database),
            database=self.database,
        )
        with maintain_tier_door(described_by(self.client)):
            return table_pass.maintain_dataset(location, readings=readings, settings=settings)

    def purged(self, *roots: str) -> purge.TrashPurgeReport:
        """Runs maintenance's purge of the released tables under the estate's root and `roots`."""
        with catalog_doors(self.client):
            return asyncio.run(
                purge.purge_expired_trash(
                    self.maintenance(trash_purge_enabled=True, catalog_url=CATALOG_URL),
                    database=self.database,
                    report=_clean_report(),
                    control=ControlEmitterDouble(),
                    data_roots={self.root, *roots},
                )
            )


@pytest.fixture
def estate(moto_url: str, monkeypatch: pytest.MonkeyPatch, maintenance_database: Database) -> Iterator[_Estate]:
    suffix = uuid.uuid4().hex[:10]
    bucket, second = f"tables-{suffix}", f"base-{suffix}"
    s3 = boto3.client("s3", endpoint_url=moto_url, aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    for name in (bucket, second):
        s3.create_bucket(Bucket=name)
    for name, value in {
        "LANCE_REST_IMPL": "dir",
        "LANCE_REST_ROOT": f"s3://{bucket}",
        "LANCE_CONTROL_ROOT": f"s3://{bucket}",
        "LANCE_S3_ENDPOINT": moto_url,
        "LANCE_S3_ACCESS_KEY_ID": "test",
        "LANCE_S3_SECRET_ACCESS_KEY": "test",
        "LANCE_MULTIBASE_DATA_BASES": f"s3://{second}/data",
        "LANCE_CONTROL_EMIT_ENABLED": "false",
        "LANCE_TRASH_GRACE_DAYS": "1",
    }.items():
        monkeypatch.setenv(name, value)
    from catalog.core.config import get_settings

    get_settings.cache_clear()
    from catalog.main import app

    with TestClient(app) as client:
        yield _Estate(moto_url, client, bucket, second, maintenance_database)
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("days", "needed", "superseded_kept"),
    [
        pytest.param(0, False, True, id="a-file-younger-than-the-age-is-kept"),
        pytest.param(8, False, False, id="a-file-past-the-age-is-reclaimed"),
        pytest.param(8, True, True, id="a-file-past-the-age-is-kept-while-another-record-names-the-directory"),
    ],
)
def test_the_expiry_pass_reclaims_a_base_file_nothing_references(  # noqa: PLR0913 — the case and what it reads
    estate: _Estate, days: int, needed: bool, superseded_kept: bool, caplog: pytest.LogCaptureFixture, catalog_database: PostgresDatabase
) -> None:
    """A file no version names may belong to a write still under way, so it is kept for 7 days, as Lance's cleanup does.

    A branch still reads the first file, and the last one holds a deleted row that only a compaction can drop. A table
    that was deregistered may be registered again, and may read a file that this one no longer does.
    """
    table = f"lance_catalog$db$t{uuid.uuid4().hex[:8]}"
    location = estate.create(table, _ids(0, 3))
    directory = estate.directory(location)
    branched = estate.files(directory)
    estate.door(table, "branches/create", name="keep")
    estate.create(table, _ids(3, 6), mode="overwrite")
    superseded = {name: size for name, size in estate.files(directory).items() if name not in branched}
    estate.create(table, _ids(6, 9), mode="overwrite")
    current = {name: size for name, size in estate.files(directory).items() if name not in branched and name not in superseded}
    estate.door(table, "delete", predicate="id = 6")
    assert len(branched) == len(superseded) == len(current) == 1, f"precondition: one base file per write: {estate.files(directory)}"
    transactions = f"{location.removeprefix(f'{estate.root}/')}/_transactions/"
    held = set(estate.keys(estate.bucket, transactions))
    caplog.set_level(logging.INFO, logger=FILE_AUDIT_LOGGER)
    if needed:
        seeding.put_base_record(catalog_database.url, f"{estate.root}/copy", [_data_at(f"s3://{directory}")])

    result = estate.maintained(table, location, now=datetime.now(UTC) + timedelta(days=days))

    assert (result.error, result.refused) == (None, None), result
    assert estate.files(directory) == {**branched, **current, **(superseded if superseded_kept else {})}
    assert (result.base_files_removed, result.base_bytes_removed) == ((0, 0) if superseded_kept else (1, sum(superseded.values())))
    assert result.base_fragments_holding_deleted_rows == 1
    # Lance logs nothing about the transaction files its cleanup removes, so the pass must.
    removed = sorted(f"{estate.bucket}/{key}" for key in held - set(estate.keys(estate.bucket, transactions)))
    assert removed, "precondition: the pass reclaimed versions, and with them their transaction files"
    assert sorted(path for path in _deleted(caplog) if path in removed) == removed, "a transaction file the pass removed has no delete line"
    if needed:
        seeding.end_base_record(catalog_database.url, f"{estate.root}/copy")
        estate.maintained(table, location, now=datetime.now(UTC) + timedelta(days=days))
        assert estate.files(directory) == {**branched, **current}, "the pass left the file though no other record names the directory any more"


def test_the_expiry_pass_keeps_a_large_value_with_the_data_file_of_its_row(estate: _Estate) -> None:
    """Lance writes a value past 64 kB to a file of its own, in a directory named after the data file, and no fragment lists it."""
    table = f"lance_catalog$db$v{uuid.uuid4().hex[:8]}"

    def _holding(value: bytes) -> pa.Table:
        return pa.table({"id": pa.array([1], pa.int64()), "image": lance.blob_array([value * 200_000])})

    location = estate.create(table, _holding(b"a"))
    directory = estate.directory(location)
    superseded = estate.files(directory)
    estate.create(table, _holding(b"b"), mode="overwrite")
    current = {name: size for name, size in estate.files(directory).items() if name not in superseded}
    assert [sum("/" in name for name in files) for files in (superseded, current)] == [1, 1], f"precondition: each value has a file: {superseded}, {current}"

    result = estate.maintained(table, location, now=datetime.now(UTC) + timedelta(days=8))

    assert (result.error, result.refused, result.base_files_removed, result.base_fragments_holding_deleted_rows) == (None, None, len(superseded), 0), result
    assert estate.files(directory) == current


def test_the_expiry_pass_keeps_the_base_files_of_a_branch_a_recoverable_delete_hides(estate: _Estate) -> None:
    """Lance does not list a deleted branch, but restoring it needs every file it wrote."""
    name = f"r{uuid.uuid4().hex[:8]}"
    table, location = f"lance_catalog$db${name}", f"{estate.root}/{name}"
    options = estate.key.in_clear()
    main = estate.write_own(location)
    lance.write_dataset(_ids(10, 13), main.create_branch("work"), mode="append", target_bases=["data"], storage_options=options)
    estate.door(table, "register", location=name)
    estate.door(table, "branches/delete", name="work")

    result = estate.maintained(table, location, now=datetime.now(UTC) + timedelta(days=8))

    restored = estate.client.post(f"/management/v1/table/{quote(table, safe='$')}/branches/restore", json={"name": "work"})
    assert (result.error, result.base_files_removed, restored.status_code) == (None, 0, 200), restored.text
    work = lance.dataset(location, storage_options=options).checkout_version(("work", None))
    assert sorted(work.to_table()["id"].to_pylist()) == [0, 1, 2, 10, 11, 12]


def _clean_report() -> ReconcileReport:
    return ReconcileReport(
        checked_at=datetime.now(UTC).isoformat(),
        counts=dict.fromkeys(CATEGORIES, 0),
        total=0,
    )


def _expired(database_url: str, table: str) -> str:
    """Makes the drop of `table` one that is past its deadline and released, and returns the table's uuid."""
    (dropped,) = [str(row["object_uuid"]) for row in seeding.trashed(database_url) if row["dropped_as"] == table]
    past = datetime.now(UTC) - timedelta(days=1)
    seeding.put_trash(database_url, dropped, name=table, dropped_at=past - timedelta(days=7), deadline=past, released_at=datetime.now(UTC))
    return dropped


def test_the_purge_deletes_a_trashed_tables_data_directory_with_its_root(
    estate: _Estate, catalog_database: PostgresDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    table = f"lance_catalog$db$p{uuid.uuid4().hex[:8]}"
    location = estate.create(table, _ids(0, 3))
    estate.create(table, _ids(3, 6), mode="overwrite")
    directory = estate.directory(location)
    root_prefix = f"{location.removeprefix(f'{estate.root}/')}/"
    estate.door(table, "drop")
    held = {**estate.keys(estate.bucket, root_prefix), **estate.files(directory)}
    assert len(estate.files(directory)) == 2, "precondition: the create and the overwrite each left a file on the base"
    _expired(catalog_database.url, table)
    markers = {key for key in estate.keys(estate.bucket, "") if key.endswith("/")}
    removed = sorted(
        [*(f"{estate.bucket}/{key}" for key in estate.keys(estate.bucket, root_prefix)), *(f"{directory}/{name}" for name in estate.files(directory))]
    )
    caplog.set_level(logging.INFO, logger=FILE_AUDIT_LOGGER)

    out = estate.purged()

    assert out.refused == [], out.refused
    assert [(purged.id, purged.files_deleted, purged.bytes_deleted) for purged in out.purged] == [(table, len(held), sum(held.values()))]
    assert (estate.keys(estate.bucket, root_prefix), estate.files(directory)) == ({}, {}), "the purge left bytes of the table it reclaimed"
    assert sorted(path for path in _deleted(caplog) if path in removed) == removed, "a file the purge removed has no delete line of its own"
    # The purge's credential may not write a directory marker. moto does not check that, AWS does.
    assert {key for key in estate.keys(estate.bucket, "") if key.endswith("/")} <= markers, "the purge wrote a directory marker"
    assert base_registry.read_base_record(estate.database, location) is None, "the base record outlived the bytes it named"
    assert seeding.data_directory_holder(catalog_database.url, directory) is None


def test_the_purge_leaves_a_directory_no_row_holds_for_its_table_and_still_purges_the_table(estate: _Estate, catalog_database: PostgresDatabase) -> None:
    table = f"lance_catalog$db$q{uuid.uuid4().hex[:8]}"
    location = estate.create(table, _ids(0, 3))
    root_prefix = f"{location.removeprefix(f'{estate.root}/')}/"
    # The table's record names the whole data base, which other tables keep their files on too.
    seeding.end_base_record(catalog_database.url, location)
    seeding.put_base_record(catalog_database.url, location, [RecordedBase(path=estate.data_base, role=BaseRole.DATA, origin=BaseOrigin.CREATE)])
    estate.door(table, "drop")
    on_the_base = estate.keys(estate.second, "data/")
    _expired(catalog_database.url, table)

    out = estate.purged()

    assert (out.refused, [purged.id for purged in out.purged]) == ([], [table]), out
    assert (estate.keys(estate.bucket, root_prefix), estate.keys(estate.second, "data/")) == ({}, on_the_base), "the purge reached the shared base"
    assert base_registry.read_base_record(estate.database, location) is None


@contextmanager
def _withdrawn_by_the_catalog(estate: _Estate, database_url: str, dropped: str) -> Generator[None]:
    """A release of the table `dropped` outlasts its lease while it revokes the grants, and the catalog's timer withdraws it."""

    async def _outlasts_its_lease(*_args: object) -> list[object]:
        seeding.age_trash(database_url, dropped, by=2 * LEASE)
        await owed_steps.tick(Tick(app_of(estate.client), get_settings()))
        return []

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(object_grants, "revoke_expired_object", _outlasts_its_lease)
        yield


@pytest.mark.parametrize(
    ("withdrawn", "answered"),
    [
        pytest.param(False, (503, None), id="the-database-did-not-answer"),
        pytest.param(True, (200, False), id="the-catalog-withdrew-it"),
    ],
)
def test_a_release_that_did_not_finish_takes_no_data_directory_and_can_be_sent_again(
    estate: _Estate, withdrawn: bool, answered: tuple[int, bool | None], catalog_database: PostgresDatabase
) -> None:
    """The table may still be restored, so it keeps the directory, which another record names too."""
    table = f"lance_catalog$db$s{uuid.uuid4().hex[:8]}"
    directory, dropped = estate.directory(estate.create(table, _ids(0, 3))), _uuid_of(estate, table)
    seeding.put_base_record(catalog_database.url, f"{estate.root}/copy", [_data_at(f"s3://{directory}")])
    _relayed(estate, catalog_database.url)
    estate.door(table, "drop")
    seeding.age_trash(catalog_database.url, dropped, by=timedelta(days=8))
    unanswered = _failing(directory_endings, "decide", DatabaseUnansweredError("the catalog's database did not answer"))

    with _withdrawn_by_the_catalog(estate, catalog_database.url, dropped) if withdrawn else unanswered:
        unfinished = estate.client.post(f"/management/v1/trash/table/{dropped}/release")
    holder = seeding.data_directory_holder(catalog_database.url, directory)
    again = estate.client.post(f"/management/v1/trash/table/{dropped}/release")

    assert ((unfinished.status_code, unfinished.json().get("stamped")), holder) == (answered, dropped), unfinished.text
    assert (again.status_code, again.json().get("stamped")) == (200, True), again.text


@contextmanager
def _writes_after(then: Callable[[pytest.MonkeyPatch, str], None]) -> Generator[None]:
    """Runs `then` with the table's key once each version is made final, before Lance is told."""
    call = native.call
    with pytest.MonkeyPatch.context() as patched:

        def _lands(ns: LanceNamespace, method: str, *args: Any) -> object:  # noqa: ANN401 — the call's own arguments
            answer = call(ns, method, *args)
            if method == "create_table_version":
                then(patched, dict(args[0])["manifest_path"].split("/_versions/")[0])
            return answer

        patched.setattr(native, "call", _lands)
        yield


def _raising(told: Exception) -> Callable[[pytest.MonkeyPatch, str], None]:
    def _tell(_patched: pytest.MonkeyPatch, _key: str) -> None:
        raise told

    return _tell


def _uuid_of(estate: _Estate, table: str) -> str:
    return str(estate.client.post(f"/v1/table/{quote(table, safe='$')}/describe", json={}).json()["properties"][UUID_PROPERTY])


def _relayed(estate: _Estate, database_url: str) -> None:
    """Has the relay judge every event a door filed and never settled, as if its request had ended long ago."""
    with psycopg.connect(database_url, autocommit=True) as superuser:
        superuser.execute("UPDATE sjobod.events_owed SET owed_at = owed_at - %s WHERE state = 'intended'", (2 * LEASE,))
    assert estate.client.portal is not None
    estate.client.portal.call(events_relay.tick, Tick(app_of(estate.client), get_settings()))


def _checked(estate: _Estate) -> commit_reconcile.CommitReconcileTick:
    """Runs the commit check over every table, as a catalog that signs its callers in, on commits of any age."""
    signed_in = {"oidc_enabled": True, "oidc_issuer": "https://issuer.test", "oidc_audience": "lance-catalog", "oidc_idp_id": "dex"}
    # The store stamps whole seconds, so a grace of zero would leave out a version written this second.
    settings = get_settings().model_copy(update={**signed_in, "commit_reconcile_grace_seconds": -1})
    assert estate.client.portal is not None
    return estate.client.portal.call(commit_reconcile.walk, Tick(app_of(estate.client), settings))


def _dropped_whole(estate: _Estate, database_url: str, table: str) -> dict[str, int]:
    """Drops `table`, reclaims it, and returns what that leaves on the second bucket."""
    table_uuid = _uuid_of(estate, table)
    # No table's bytes go before its events are sent.
    _relayed(estate, database_url)
    assert estate.client.post(f"/v1/table/{quote(table, safe='$')}/drop", params={"purge": "true"}, json={}).status_code == 200
    residue_task.reclaim(estate.client, estate.database, database_url, table_uuid, residue_task.settings_on(estate.url, estate.bucket))
    return estate.keys(estate.second, "")


@pytest.mark.parametrize("declared", [pytest.param(True, id="a-declared-name"), pytest.param(False, id="an-undeclared-name")])
@pytest.mark.parametrize(
    "told",
    [
        pytest.param(StoreUnansweredError("the store did not answer the write", response={}), id="its-answer-was-lost"),
        # The backend's words when a retried put meets the manifest its first try wrote.
        pytest.param(ConcurrentModificationError("Version 1 already exists"), id="its-retry-met-its-own-manifest"),
    ],
)
def test_a_create_whose_commit_landed_is_answered_as_a_success(estate: _Estate, catalog_database: PostgresDatabase, told: Exception, declared: bool) -> None:
    """It records the files and the author, and tells of the create once, as a write whose answer arrived does."""
    control = ControlEmitterDouble()
    estate.overrides[security.authenticate] = lambda: person("alice")
    estate.overrides[get_control_emitter] = lambda: control
    table = f"lance_catalog$db$l{uuid.uuid4().hex[:8]}"
    if declared:
        estate.door(table, "declare")

    with _writes_after(_raising(told)):
        answer = estate.creating(table, _ids(0, 3))

    assert (answer.status_code, answer.json().get("version")) == (200, 1), answer.text
    assert estate.client.post(f"/v1/table/{quote(table, safe='$')}/count_rows", json={}).text == "3"
    table_uuid = _uuid_of(estate, table)
    with psycopg.connect(catalog_database.url) as superuser:
        files = superuser.execute("SELECT count(*) FROM sjobod.committed_files WHERE table_uuid = %s", (table_uuid,)).fetchone()
        authors = superuser.execute("SELECT version, author FROM sjobod.commit_authors WHERE table_uuid = %s", (table_uuid,)).fetchall()
        untold = superuser.execute("SELECT count(*) FROM sjobod.events_owed WHERE state = 'intended'").fetchone()
    assert (files, authors) == ((1,), [(1, "dex~alice")])
    created = [event.object_name for event in control.events if event.action == "table_created"]
    assert (created, untold) == ([table], (0,)), "the create is told once, and no event is left for the relay to tell"
    assert _dropped_whole(estate, catalog_database.url, table) == {}


@pytest.mark.parametrize(
    "told",
    [
        pytest.param(StoreUnansweredError("the store did not answer the write", response={}), id="its-answer-was-lost"),
        # The backend's words when the store landed the put, lost the answer, and calls the retried upload unknown.
        pytest.param(InvalidInputError("Staging manifest not found"), id="its-retry-was-refused"),
    ],
)
def test_a_create_whose_version_cannot_be_read_keeps_a_readable_table(
    estate: _Estate, catalog_database: PostgresDatabase, caplog: pytest.LogCaptureFixture, told: Exception
) -> None:
    """It is answered as unknown, whatever the put raised, and what it did is told and answered later.

    The table was declared before, so it stays. Its version may name the directory, so the table keeps that too.
    """
    control = ControlEmitterDouble()
    estate.overrides[security.authenticate] = lambda: person("alice")
    estate.overrides[get_control_emitter] = lambda: control
    table, key = f"lance_catalog$db$u{uuid.uuid4().hex[:8]}", str(uuid.uuid4())
    estate.door(table, "declare")

    def _lost_with_every_read(patched: pytest.MonkeyPatch, _key: str) -> None:
        call = native.call

        def _unanswered(ns: LanceNamespace, method: str, *args: object) -> object:
            if method == "describe_table_version":
                raise OSError("the store did not answer the read")
            return call(ns, method, *args)

        patched.setattr(native, "call", _unanswered)
        raise told

    with _writes_after(_lost_with_every_read):
        failed = estate.creating(table, _ids(0, 3), key=key)

    counted = estate.client.post(f"/v1/table/{quote(table, safe='$')}/count_rows", json={})
    answered = (failed.status_code, failed.json().get("title"), counted.status_code, counted.text)
    assert answered == (500, "CommitOutcomeUnknownError", 200, "3"), failed.text
    assert [record.levelno for record in caplog.records if record.getMessage() == "committed_files_unrecorded"] == [logging.ERROR]
    checked = _checked(estate)
    assert (checked.tables, checked.unauthored, checked.unreadable) == (1, 0, 0), checked
    _relayed(estate, catalog_database.url)
    resent = estate.creating(table, _ids(0, 3), key=key)
    assert (resent.status_code, resent.json().get("version")) == (200, 1), resent.text
    with psycopg.connect(catalog_database.url) as superuser:
        # This catalog has no bus, so an event the relay would publish stays owed.
        relayed = superuser.execute("SELECT state, body::json->>'actor' FROM sjobod.events_owed WHERE body::json->>'action' = 'table_created'").fetchall()
    sent = [event.object_name for event in control.events if event.action == "table_created"]
    assert (relayed, sent) == ([("owed", "user:dex~alice")], []), "the create is told once, by the relay"
    assert _dropped_whole(estate, catalog_database.url, table) == {}, "the drop left the create's data file on the base"


def _while_it_uploads(racing: pytest.MonkeyPatch, rival: Callable[[], None]) -> None:
    """Runs `rival` before the last row of the next write."""
    write = lance.write_dataset

    def _overtaken(rows: pa.Table, *args: Any, **options: Any) -> lance.LanceDataset:  # noqa: ANN401 — the write's own arguments
        racing.setattr(lance, "write_dataset", write)

        def _batches() -> Iterator[pa.RecordBatch]:
            *early, last = rows.to_batches(max_chunksize=1)
            yield from early
            rival()
            yield last

        return write(pa.RecordBatchReader.from_batches(rows.schema, _batches()), *args, **options)

    racing.setattr(lance, "write_dataset", _overtaken)


def _right_before_its_put(racing: pytest.MonkeyPatch, rival: Callable[[], None]) -> None:
    """Runs `rival` when the next version is about to be made final, after Lance's last look at the table."""
    call = native.call

    def _overtaken(ns: LanceNamespace, method: str, *args: object) -> object:
        if method == "create_table_version":
            racing.setattr(native, "call", call)
            rival()
        return call(ns, method, *args)

    racing.setattr(native, "call", _overtaken)


@pytest.mark.parametrize(
    ("based", "beaten_by", "lands"),
    [
        pytest.param(False, "a-create", _while_it_uploads, id="by-a-create"),
        pytest.param(False, "a-create", _right_before_its_put, id="by-a-create-right-before-its-put"),
        pytest.param(True, "a-create", _while_it_uploads, id="by-a-create-on-a-data-base"),
        pytest.param(False, "a-stock-client", _while_it_uploads, id="by-a-stock-clients-commit"),
    ],
)
def test_the_create_that_loses_a_declared_table_leaves_the_winner_whole(
    estate: _Estate, catalog_database: PostgresDatabase, based: bool, beaten_by: str, lands: Callable[[pytest.MonkeyPatch, Callable[[], None]], None]
) -> None:
    """The loser's file on a data base stays until the table ends.

    The winner's manifest does not declare the loser's directory, and the pass's credential covers only what the manifest
    declares.
    """
    estate.overrides[security.authenticate] = lambda: person("alice")
    table = f"lance_catalog$db$r{uuid.uuid4().hex[:8]}"
    estate.door(table, "declare")
    won: list[Response] = []
    exported = Exported()

    def _rival() -> None:
        rows = _ids(0, 3)
        won.append(estate.creating(table, rows, based=based) if beaten_by == "a-create" else commit_first_version(estate.client, estate.s3, table, rows))

    with pytest.MonkeyPatch.context() as racing:
        racing.setattr(commit_attempts, "_attempts", exported.meter.create_counter("catalog.commit.attempts"))
        lands(racing, _rival)
        lost = estate.creating(table, _ids(3, 9), based=based)

    assert ([winner.status_code for winner in won], lost.status_code, lost.json().get("code")) == ([200], 409, ErrorCode.TABLE_ALREADY_EXISTS), lost.text
    counted = {tuple(point.values()): count for point, count in exported.points("catalog.commit.attempts")}
    winner = "catalog" if beaten_by == "a-create" else "client"
    assert counted == {(winner, "create_table", "landed"): 1, ("catalog", "create_table", "lost"): 1}
    location = str(estate.client.post(f"/v1/table/{quote(table, safe='$')}/describe", json={}).json()["location"])
    standing = lance.dataset(location, storage_options=estate.key.in_clear())
    assert (len(standing.versions()), standing.to_table()) == (1, _ids(0, 3))
    made = standing.read_transaction(1)
    assert made is not None
    assert seeding.commit_authors_of(catalog_database.url, _uuid_of(estate, table)) == [(made.uuid, 1)], "the loser left an author of its own"
    held = estate.keys(estate.second, "")
    at_the_root = estate.keys(estate.bucket, f"{location.removeprefix(f'{estate.root}/')}/data/")
    assert (len(at_the_root), len(held)) == ((0, 2) if based else (2, 0)), "precondition: both creates uploaded a file"
    passed = estate.maintained(table, location, now=datetime.now(UTC) + timedelta(days=8))
    assert (passed.error, passed.refused, estate.keys(estate.second, "")) == (None, None, held), passed
    assert estate.client.post(f"/v1/table/{quote(table, safe='$')}/count_rows", json={}).text == "3"
    assert _dropped_whole(estate, catalog_database.url, table) == {}, "the drop left a create's data file on the base"


@pytest.mark.parametrize("replaced", [pytest.param(True, id="another-table-took-the-name"), pytest.param(False, id="the-table-kept-its-name")])
def test_a_create_that_outlives_its_lease_lands_only_in_the_table_it_was_given(
    estate: _Estate, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, replaced: bool
) -> None:
    """In another table its version would name data files at the old location, which that table cannot read."""
    table = f"lance_catalog$db$o{uuid.uuid4().hex[:8]}"
    estate.door(table, "declare")
    before = _uuid_of(estate, table)

    def _rival() -> None:
        seeding.age_table_step(catalog_database.url, before, by=2 * LEASE)
        assert estate.client.portal is not None
        estate.client.portal.call(owed_steps.tick, Tick(app_of(estate.client), get_settings()))
        if replaced:
            estate.door(table, "drop")
            estate.door(table, "declare")

    _while_it_uploads(monkeypatch, _rival)
    late = estate.creating(table, _ids(0, 3), based=False)

    after = _uuid_of(estate, table)
    assert (after != before) == replaced, "precondition: another table took the name while the create uploaded"
    assert (late.status_code, len(estate.keys(estate.bucket, f"{after}/_versions/"))) == ((409, 0) if replaced else (200, 1)), late.text
    assert estate.creating(table, _ids(3, 9), mode="ExistOk", based=False).status_code == 200
    assert estate.client.post(f"/v1/table/{quote(table, safe='$')}/count_rows", json={}).text == ("6" if replaced else "3")


@pytest.mark.parametrize("refused", [pytest.param(False, id="in-the-request"), pytest.param(True, id="by-the-catalog-when-the-request-could-not")])
def test_an_undeclared_create_that_fails_after_its_upload_leaves_nothing_on_the_base(
    estate: _Estate, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, refused: bool
) -> None:
    table = f"lance_catalog$db$f{uuid.uuid4().hex[:8]}"
    refusals = iter([OSError("the store refused the delete")] if refused else [])
    delete_objects = data_directories.delete_objects

    def _refused_at_first(uri: str, storage_options: StorageOptions, paths: list[str], **asked: Any) -> None:  # noqa: ANN401 — the delete's own arguments
        if (refusal := next(refusals, None)) is not None:
            raise refusal
        delete_objects(uri, storage_options, paths, **asked)

    monkeypatch.setattr(data_directories, "delete_objects", _refused_at_first)
    uploaded: list[str] = []

    def _uncommitted(_patched: pytest.MonkeyPatch, key: str) -> None:
        uploaded.append(key)
        for version in estate.keys(estate.bucket, f"{key}/_versions/"):
            estate.s3.delete_object(Bucket=estate.bucket, Key=version)
        raise StoreUnansweredError("the store did not answer the write", response={})

    with _writes_after(_uncommitted):
        failed = estate.creating(table, _ids(0, 3))

    assert (failed.status_code, len(uploaded)) == (500, 1), failed.text
    assert (estate.keys(estate.second, "") != {}) == refused, "the request left the create's data file on the base"
    table_uuid = uploaded[0].rsplit("/", 1)[-1]
    assert seeding.owed_tables(catalog_database.url) == ([table_uuid] if refused else [])
    if refused:
        seeding.age_table_step(catalog_database.url, table_uuid, by=2 * LEASE)
        assert estate.client.portal is not None
        estate.client.portal.call(owed_steps.tick, Tick(app_of(estate.client), get_settings()))
    assert estate.keys(estate.second, "") == {}, "the catalog ended the create and left its data file on the base"
    assert estate.creating(table, _ids(0, 1)).status_code == 200, "the name is not free again"


class _Warehoused(_Estate):
    """The same, with a project, and a namespace in a warehouse that has its own bucket."""

    def __init__(self, url: str, client: TestClient, bucket: str, second: str, database: Database) -> None:
        self.database = database
        self.url = url
        self.client = client
        self.bucket = bucket
        self.second = second
        self.root = f"s3://{bucket}"
        self.data_base = f"s3://{second}/data"
        self.key = lance_storage_options(url, S3KeyPair(access_key_id="test", secret_access_key=SecretStr("test")), "us-east-1")
        self.s3 = boto3.client("s3", endpoint_url=url, aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
        suffix = uuid.uuid4().hex[:8]
        self.warehouse = f"wh{suffix}"
        self.namespace = f"{self.warehouse}$ns{suffix}"
        assert client.post("/management/v1/projects", json={"id": f"p{suffix}"}).status_code == 200
        assert client.post("/management/v1/warehouses", json={"id": self.warehouse, "project": f"p{suffix}"}).status_code == 200
        made = client.post(f"/v1/namespace/{self.namespace}/create", json={})
        assert made.status_code == 200, made.text

    def delete(self, *, purge: bool, warehouse: str | None = None) -> Response:
        """The answer to a cascading delete of the warehouse, or of another `warehouse`."""
        params = {"cascade": "true", "purge_bucket": str(purge).lower()}
        return self.client.delete(f"/management/v1/warehouses/{warehouse or self.warehouse}", params=params)

    def lose_the_bucket(self, bucket: str) -> None:
        for key in self.keys(bucket, ""):
            self.s3.delete_object(Bucket=bucket, Key=key)
        self.s3.delete_bucket(Bucket=bucket)

    def copy_the_root(self, location: str, name: str, *, bucket: str) -> None:
        """Copies the root at `location` to `name` in `bucket`. Both share one data directory."""
        source, _, root_key = location.removeprefix("s3://").partition("/")
        for key in self.keys(source, f"{root_key}/"):
            self.s3.copy_object(Bucket=bucket, Key=f"{name}{key.removeprefix(root_key)}", CopySource={"Bucket": source, "Key": key})

    def register_a_copy(self, location: str, table: str, *, bucket: str) -> Response:
        """The answer to a register of `table` over a copy of the root at `location`, made in `bucket`."""
        parent, _, name = table.rpartition("$")
        self.copy_the_root(location, name, bucket=bucket)
        assert self.client.post(f"/v1/namespace/{quote(parent, safe='$')}/create", json={"mode": "ExistOk"}).status_code == 200
        return self.client.post(f"/v1/table/{quote(table, safe='$')}/register", json={"location": name})


@pytest.fixture
def warehoused(moto_url: str, monkeypatch: pytest.MonkeyPatch, maintenance_database: Database) -> Iterator[_Warehoused]:
    suffix = uuid.uuid4().hex[:10]
    bucket, second = f"estate-{suffix}", f"base-{suffix}"
    s3 = boto3.client("s3", endpoint_url=moto_url, aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    for name in (bucket, second):
        s3.create_bucket(Bucket=name)
    for name, value in {
        "LANCE_REST_IMPL": "dir",
        "LANCE_REST_ROOT": f"s3://{bucket}",
        "LANCE_CONTROL_ROOT": f"s3://{bucket}",
        "LANCE_S3_ENDPOINT": moto_url,
        "LANCE_S3_ACCESS_KEY_ID": "test",
        "LANCE_S3_SECRET_ACCESS_KEY": "test",
        "LANCE_MULTIBASE_DATA_BASES": f"s3://{second}/data",
        "LANCE_CONTROL_EMIT_ENABLED": "false",
        "LANCE_TRASH_GRACE_DAYS": "1",
    }.items():
        monkeypatch.setenv(name, value)
    from catalog.core.config import get_settings

    get_settings.cache_clear()
    from catalog.main import app

    with TestClient(app) as client:
        yield _Warehoused(moto_url, client, bucket, second, maintenance_database)
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("door", "before", "purge"),
    [
        pytest.param("table", None, True, id="a-destructive-drop"),
        pytest.param("namespace", None, True, id="a-namespace-cascade"),
        pytest.param("warehouse", "drop", True, id="a-warehouse-cascade-over-a-trashed-table"),
        pytest.param("warehouse", "deregister", True, id="a-warehouse-cascade-after-a-deregister"),
        pytest.param("warehouse", "lose its row", True, id="a-warehouse-cascade-over-a-table-no-uuid-identifies"),
        pytest.param("warehouse", "spell its directory with an escape", True, id="a-warehouse-cascade-over-a-directory-recorded-with-an-escape"),
        pytest.param("warehouse", "be deregistered beside an unfinished table", True, id="a-warehouse-cascade-beside-an-unfinished-table-with-no-directory"),
        pytest.param("warehouse", None, False, id="a-warehouse-cascade-keeping-its-bucket-over-a-live-table"),
        pytest.param("warehouse", "drop", False, id="a-warehouse-cascade-keeping-its-bucket-over-a-trashed-table"),
        pytest.param("warehouse", "lose its bucket", False, id="a-warehouse-cascade-purging-nothing-of-a-missing-bucket"),
        pytest.param("warehouse", "drop, then lose its bucket", False, id="a-warehouse-cascade-purging-nothing-of-a-missing-bucket-over-a-trashed-table"),
    ],
)
def test_every_door_that_ends_a_tables_bytes_ends_its_data_directory_with_them(  # noqa: PLR0913 — the case and what it reads
    warehoused: _Warehoused, door: str, before: str | None, purge: bool, caplog: pytest.LogCaptureFixture, catalog_database: PostgresDatabase
) -> None:
    """Purging the warehouse's bucket does not reach the data directory, which lies in another. A delete that keeps the
    bucket keeps the directory too, until a second one purges. Only where the bucket is missing does it end the directory
    of a table whose drop was final, since nothing would purge that table later."""
    table, destroyed = f"{warehoused.namespace}$t", f"{warehoused.namespace}$destroyed"
    location = warehoused.create(table, _ids(0, 3))
    table_uuid = str(warehoused.client.post(f"/v1/table/{quote(table, safe='$')}/describe", json={}).json()["properties"][UUID_PROPERTY])
    created = warehoused.keys(warehoused.second, "")
    assert created, "precondition: the create put the table's fragments in its data directory"
    bucket, _, root_key = location.removeprefix("s3://").partition("/")
    removed = sorted([*(f"{bucket}/{key}" for key in warehoused.keys(bucket, f"{root_key}/")), *(f"{warehoused.second}/{key}" for key in created)])
    caplog.set_level(logging.INFO, logger=FILE_AUDIT_LOGGER)
    match before:
        case "drop" | "deregister":
            warehoused.door(table, before)
        case "lose its row":
            seeding.end_trash(catalog_database.url, table_uuid)
        case "spell its directory with an escape":
            directory = warehoused.directory(location)
            warehoused.door(table, "deregister")
            seeding.end_base_record(catalog_database.url, location)
            seeding.put_base_record(catalog_database.url, location, [_data_at(f"s3://{_with_an_escape(directory)}")])
        case "be deregistered beside an unfinished table":
            warehoused.door(table, "deregister")
            owed: dict[str, Any] = {"owed_step": "deregister", "owed_by": uuid.uuid4().hex, "owed_since": datetime.now(UTC)}
            seeding.put_table(catalog_database.url, str(uuid.uuid4()), name=f"{warehoused.namespace}$owing", location=f"s3://{bucket}/owing", **owed)
            seeding.put_base_record(catalog_database.url, f"s3://{bucket}/owing", [])
        case "lose its bucket":
            warehoused.lose_the_bucket(bucket)
        case "drop, then lose its bucket":
            warehoused.door(table, "drop")
            warehoused.create(destroyed, _ids(0, 3))
            final = warehoused.client.post(f"/v1/table/{quote(destroyed, safe='$')}/drop", params={"purge": "true"}, json={})
            assert final.status_code == 200, final.text
            warehoused.lose_the_bucket(bucket)
        case _:
            assert before is None, f"no step is called {before!r}"

    match door:
        case "table":
            answer = warehoused.client.post(f"/v1/table/{quote(table, safe='$')}/drop", params={"purge": "true"}, json={})
        case "namespace":
            answer = warehoused.client.post(f"/v1/namespace/{warehoused.namespace}/drop", params={"purge": "true"}, json={"behavior": "Cascade"})
        case _:
            answer = warehoused.delete(purge=purge)

    assert answer.status_code == 200, answer.text
    if door in {"table", "namespace"}:
        # These two doors leave the bytes to the table's trash task.
        assert warehoused.keys(warehoused.second, "") == created, "the request deleted the table's data directory"
        residue_task.reclaim(
            warehoused.client, warehoused.database, catalog_database.url, table_uuid, residue_task.settings_on(warehoused.url, warehoused.bucket)
        )
    answers = [answer]
    if not purge:
        # The second delete finds the directory by the base record alone.
        kept = (warehoused.keys(warehoused.second, ""), seeding.base_record_locations(catalog_database.url))
        assert kept == (created, [location.removeprefix("s3://")]), "the first delete did not leave exactly the table's directory and its base record"
        answers.append(warehoused.delete(purge=True))
        assert answers[1].status_code == 200, answers[1].text
    assert warehoused.keys(warehoused.second, "") == {}, "a data directory outlived its table's bytes"
    if door in {"table", "namespace"}:
        assert sorted(path for path in _deleted(caplog) if path in removed) == removed, "a file the drop removed has no delete line of its own"
    else:
        assert sum(each.json()["objects_purged"] for each in answers) == len(_deleted(caplog)), "the answers do not count every file that went"
    assert seeding.base_record_locations(catalog_database.url) == [], "a base record outlived the bytes it named"


@pytest.mark.parametrize(
    ("door", "before"),
    [
        pytest.param("warehouse", None, id="a-warehouse-cascade-over-a-live-table"),
        pytest.param("warehouse", "drop", id="a-warehouse-cascade-over-a-trashed-table"),
        pytest.param("table", None, id="a-destructive-drop"),
        pytest.param("table", "lose its data", id="a-destructive-drop-of-a-table-without-data"),
    ],
)
def test_every_door_that_ends_a_table_leaves_the_data_directory_another_tables_record_names(
    warehoused: _Warehoused, door: str, before: str | None, catalog_database: PostgresDatabase
) -> None:
    """The other table was deregistered, which promises to keep its bytes: it is registered again and read.

    A second directory, which only the ended table's record names, goes with that table. The other record's escaped path
    is compared with it decoded, and lies elsewhere.
    """
    table, copy = f"{warehoused.namespace}$t", "lance_catalog$db$copy"
    location = warehoused.create(table, _ids(0, 3))
    shared, elsewhere = warehoused.keys(warehoused.second, ""), _data_at(f"{warehoused.data_base}/else%77here")
    seeding.put_base_record(catalog_database.url, f"{warehoused.root}/copy", [_data_at(f"s3://{warehoused.directory(location)}"), elsewhere])
    seeding.put_base_record(catalog_database.url, location, [_data_at(f"{warehoused.data_base}/alone")])
    warehoused.s3.put_object(Bucket=warehoused.second, Key="data/alone/0.lance", Body=b"")
    refused = warehoused.register_a_copy(location, copy, bucket=warehoused.bucket)
    assert refused.status_code == 400, f"precondition: the first table holds the directory: {refused.text}"
    if before == "lose its data":
        bucket, _, root_key = location.removeprefix("s3://").partition("/")
        for key in warehoused.keys(bucket, f"{root_key}/"):
            warehoused.s3.delete_object(Bucket=bucket, Key=key)
    elif before is not None:
        warehoused.door(table, before)

    if door == "table":
        _dropped_whole(warehoused, catalog_database.url, table)
    else:
        assert warehoused.delete(purge=True).status_code == 200

    assert warehoused.keys(warehoused.second, "") == shared, "the end took files another table may need, or left the ended table's own"
    warehoused.door(copy, "register", location="copy")
    assert lance.dataset(f"{warehoused.root}/copy", storage_options=warehoused.key.in_clear()).to_table() == _ids(0, 3)


type _Keeper = Callable[[_Warehoused, PostgresDatabase, str, str], None]


def _a_record_in_a_bucket_whose_name_begins_the_same(warehoused: _Warehoused, database: PostgresDatabase, location: str, directory: str) -> None:
    del warehoused
    bucket = location.removeprefix("s3://").partition("/")[0]
    seeding.put_base_record(database.url, f"s3://{bucket}-2/t", [_data_at(f"s3://{directory}")])


def _a_table_lying_beneath_it(warehoused: _Warehoused, database: PostgresDatabase, location: str, directory: str) -> None:
    del warehoused, location
    seeding.put_table(database.url, str(uuid.uuid4()), name="lance_catalog$db$inner", location=f"s3://{directory}/inner")


def _a_record_of_a_table_beneath_it(warehoused: _Warehoused, database: PostgresDatabase, location: str, directory: str) -> None:
    del warehoused, location
    seeding.put_base_record(database.url, f"s3://{directory}/inner", [])


def _data_at(path: str) -> RecordedBase:
    return RecordedBase(path=path, role=BaseRole.DATA, origin=BaseOrigin.REGISTER)


def _a_record_of_a_wider_base(warehoused: _Warehoused, database: PostgresDatabase, location: str, directory: str) -> None:
    del location
    seeding.put_base_record(database.url, f"{warehoused.root}/elsewhere", [_data_at(f"s3://{directory.rpartition('/')[0]}")])


def _with_an_escape(path: str) -> str:
    """The same place, its last character percent-encoded."""
    return f"{path[:-1]}%{ord(path[-1]):02X}"


def _a_record_spelling_a_place_beneath_it_with_an_escape(warehoused: _Warehoused, database: PostgresDatabase, location: str, directory: str) -> None:
    del location
    seeding.put_base_record(database.url, f"{warehoused.root}/elsewhere", [_data_at(f"s3://{_with_an_escape(directory)}/inner")])


def _a_record_beneath_it_where_its_own_record_has_an_escape(warehoused: _Warehoused, database: PostgresDatabase, location: str, directory: str) -> None:
    seeding.end_base_record(database.url, location)
    seeding.put_base_record(database.url, location, [_data_at(f"s3://{_with_an_escape(directory)}")])
    _a_record_of_a_table_beneath_it(warehoused, database, location, directory)


@pytest.mark.parametrize(
    "keep",
    [
        pytest.param(_a_table_lying_beneath_it, id="a-table-lies-beneath-it"),
        pytest.param(_a_record_of_a_table_beneath_it, id="a-record-is-of-a-table-beneath-it"),
        pytest.param(_a_record_of_a_wider_base, id="a-record-names-a-place-above-it"),
        pytest.param(_a_record_spelling_a_place_beneath_it_with_an_escape, id="a-record-spells-a-place-beneath-it-with-an-escape"),
        pytest.param(_a_record_beneath_it_where_its_own_record_has_an_escape, id="a-record-is-of-a-table-beneath-it-and-its-own-has-an-escape"),
        pytest.param(_a_record_in_a_bucket_whose_name_begins_the_same, id="a-record-in-a-bucket-whose-name-begins-the-same-names-it"),
    ],
)
def test_a_purging_warehouse_cascade_leaves_a_data_directory_that_another_table_may_need(
    warehoused: _Warehoused, keep: _Keeper, catalog_database: PostgresDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    table = f"{warehoused.namespace}$t"
    location = warehoused.create(table, _ids(0, 3))
    directory = warehoused.directory(location)
    created = warehoused.files(directory)
    warehoused.door(table, "deregister")
    recorded = set(seeding.base_record_locations(catalog_database.url))
    keep(warehoused, catalog_database, location, directory)
    others = set(seeding.base_record_locations(catalog_database.url)) - recorded

    answer = warehoused.delete(purge=True)

    assert answer.status_code == 200, answer.text
    assert created and warehoused.files(directory) == created, "the delete took files another table may need"
    assert set(seeding.base_record_locations(catalog_database.url)) == others, "the purged table's record stayed, or another table's went"
    left = [vars(record)["directories"] for record in caplog.records if record.message == "data_directory_left_to_its_holder"]
    assert [[decoded_path(path) for path in paths] for paths in left] == [[directory]], "the log does not name the directory that was left"


@contextmanager
def _failing(module: ModuleType, function: str, failure: Exception) -> Generator[None]:
    """`function` raises `failure` at every call in the block."""

    def _fails(*_args: object, **_kwargs: object) -> None:
        raise failure

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(module, function, _fails)
        yield


_STORE_REFUSES = (data_directories, "delete_objects", OSError("the store refused the delete"))


@pytest.mark.parametrize(
    ("before", "fault"),
    [
        pytest.param(None, _STORE_REFUSES, id="over-a-live-table"),
        pytest.param("delete", (base_registry, "_forget", TransactionRolledBackError()), id="after-the-directory-went-and-nothing-else-did"),
        pytest.param(
            "delete beside a record without a directory",
            (table_rows, "hold_unidentified", ConcurrentModificationError("another claim held the place")),
            id="after-a-record-went-and-no-file-did",
        ),
        pytest.param(
            "drop a table without a data directory",
            (object_endings, "_end_rows", TransactionRolledBackError()),
            id="after-a-trashed-tables-record-went-and-no-file-did",
        ),
    ],
)
def test_a_purging_warehouse_cascade_that_fails_at_the_data_directory_finishes_when_reissued(
    warehoused: _Warehoused, before: str | None, fault: tuple[ModuleType, str, Exception], catalog_database: PostgresDatabase
) -> None:
    """Every error but the first is a 409 of its own. Once a directory or a record is gone, the answer must say that part of
    the delete landed: a 409 would let an undrop follow."""
    table, based = f"{warehoused.namespace}$t", before != "drop a table without a data directory"
    location = warehoused.create(table, _ids(0, 3), based=based)
    created = warehoused.keys(warehoused.second, "")
    assert bool(created) is based, "precondition: only a table made on the data base has files there"
    if not based:
        warehoused.door(table, "drop")
    if before is not None and before.startswith("delete"):
        assert warehoused.delete(purge=False).status_code == 200
    if before == "delete beside a record without a directory":
        # Its place comes first in the bucket, so its record goes before the delete fails at the other one.
        seeding.put_base_record(catalog_database.url, f"{location.rpartition('/')[0]}/0", [])
    with _failing(*fault):
        refused = warehoused.delete(purge=True)
    told = (refused.status_code, refused.json().get("partial"), refused.json().get("objects_purged"))
    assert told == (503, True, len(created) - len(warehoused.keys(warehoused.second, ""))), refused.text
    assert seeding.owed_tables(catalog_database.url) == [], "the failed delete kept its hold"

    answer = warehoused.delete(purge=True)

    assert answer.status_code == 200, answer.text
    assert warehoused.keys(warehoused.second, "") == {}, "the re-issued cascade left the data directory the failed one did not delete"
    assert base_registry.read_base_record(warehoused.database, location) is None


@pytest.mark.parametrize(
    ("others_come_before", "others", "status"),
    [
        pytest.param("the delete", [400, 409], 200, id="the-timer-runs-after-the-purge-renewed-its-hold"),
        pytest.param("the question", [200], 503, id="the-timer-ended-the-hold-first"),
        pytest.param("the decision", [200], 503, id="the-timer-ended-the-hold-before-the-purge-decided"),
        pytest.param("the listing", [200], 503, id="the-timer-ended-the-hold-once-the-purge-had-decided"),
    ],
)
def test_a_purge_deletes_from_a_data_directory_only_while_it_holds_it(  # noqa: PLR0913 — the case and what it reads
    warehoused: _Warehoused, others_come_before: str, others: list[int], status: int, monkeypatch: pytest.MonkeyPatch, catalog_database: PostgresDatabase
) -> None:
    """Its leases on the directory and on the warehouse have both passed. Beside its request the catalog's timer runs and a
    table is registered over the files. A second purge finds the first at work.

    A purge that lost its hold keeps the base record as it was, for the next one to find the directory by.
    """
    table = f"{warehoused.namespace}$t"
    location = warehoused.create(table, _ids(0, 3))
    directory = warehoused.directory(location)
    kept = (warehoused.files(directory), base_registry.read_base_record(warehoused.database, location))
    warehoused.door(table, "deregister")
    write_blocking, delete_objects = Database.write_blocking, data_directories.delete_objects
    meanwhile: list[Response] = []

    def _before(step: str) -> None:
        if step == others_come_before:
            assert warehoused.client.portal is not None
            warehoused.client.portal.call(owed_steps.tick, Tick(app_of(warehoused.client), get_settings()))
            meanwhile.append(warehoused.register_a_copy(location, "lance_catalog$db$copy", bucket=warehoused.bucket))

    def _decides_late(database: Database, change: Callable[..., Awaitable[object]]) -> object:
        if getattr(change, "func", None) is not directory_endings.decide:
            return write_blocking(database, change)
        (held,) = seeding.owed_tables(catalog_database.url)
        seeding.age_table_step(catalog_database.url, held, by=2 * LEASE)
        with psycopg.connect(catalog_database.url, autocommit=True) as superuser:
            superuser.execute("UPDATE sjobod.warehouses SET deleting_since = deleting_since - %s WHERE deleting_by IS NOT NULL", (2 * LEASE,))
        _before("the decision")
        decided = write_blocking(database, change)
        _before("the listing")
        return decided

    def _deletes(uri: str, storage_options: StorageOptions, paths: list[str], *, before_each_delete: Callable[[], None]) -> None:
        def _asks() -> None:
            _before("the question")
            before_each_delete()
            _before("the delete")
            meanwhile.append(warehoused.delete(purge=True))

        delete_objects(uri, storage_options, paths, before_each_delete=_asks)

    monkeypatch.setattr(Database, "write_blocking", _decides_late)
    monkeypatch.setattr(data_directories, "delete_objects", _deletes)

    answer = warehoused.delete(purge=True)

    assert [each.status_code for each in meanwhile] == others, [each.text for each in meanwhile]
    left = (warehoused.files(directory), base_registry.read_base_record(warehoused.database, location))
    assert (answer.status_code, left) == (status, ({}, None) if status == 200 else kept), answer.text


@pytest.mark.parametrize(
    ("first", "second"),
    [
        pytest.param("purge", "purge the other", id="a-purge-during-a-purge"),
        pytest.param("drop", "purge the other", id="a-purge-during-a-drop"),
        pytest.param("purge the other", "drop", id="a-drop-during-a-purge"),
    ],
)
def test_of_two_ends_at_once_one_deletes_the_data_directory_both_records_name(
    warehoused: _Warehoused, first: str, second: str, monkeypatch: pytest.MonkeyPatch, catalog_database: PostgresDatabase
) -> None:
    """The second end runs whole when the first has judged the directory and deleted nothing yet.

    A registration claims the directory for the table's row before it writes the table's record. In the last case the
    purge judges between the two.
    """
    table, other = f"{warehoused.namespace}$t", f"{warehoused.warehouse}b"
    location = warehoused.create(table, _ids(0, 3))
    table_uuid, directory = _uuid_of(warehoused, table), warehoused.directory(location)
    named = [_data_at(f"s3://{directory}")]
    made = warehoused.client.post("/management/v1/warehouses", json={"id": other, "project": f"p{warehoused.warehouse[2:]}"})
    assert made.status_code == 200, made.text
    seeding.put_base_record(catalog_database.url, f"s3://{made.json()['bucket']}/copy", named)
    if second == "drop":
        seeding.end_base_record(catalog_database.url, location)
    delete_directories = data_directories.delete_directories
    pending, asked_for, holders = [second], list[int](), list[str | None]()

    def _end(which: str) -> None:
        if which == "drop":
            if second == "drop":
                seeding.put_base_record(catalog_database.url, location, named)
            _dropped_whole(warehoused, catalog_database.url, table)
        else:
            assert warehoused.delete(purge=True, warehouse=other if which == "purge the other" else None).status_code == 200

    def _meanwhile(directories: list[RecordedBase], *args: Any, **options: Any) -> data_directories.Deleted:  # noqa: ANN401 — the delete's own arguments
        asked_for.append(len(directories))
        if pending:
            holders.append(seeding.data_directory_holder(catalog_database.url, directory))
            _end(pending.pop())
        return delete_directories(directories, *args, **options)

    monkeypatch.setattr(data_directories, "delete_directories", _meanwhile)
    monkeypatch.setattr("maintenance.services.purge.delete_directories", _meanwhile)

    _end(first)

    assert (sorted(asked_for), warehoused.keys(warehoused.second, "")) == ([0, 1], {}), "not exactly one end deleted the directory"
    assert holders == [table_uuid if second == "drop" else None], "the first end took the directory from the table that holds it, or kept one it had left"


@pytest.mark.parametrize(
    ("deletes", "at", "ends", "told"),
    [
        pytest.param("a purge", (data_directories, "delete_directories"), "maintenance's purge", (503, True), id="a-purge-beside-maintenances"),
        pytest.param("maintenance's purge", (purge, "delete_directories"), "a delete", ([], []), id="maintenances-purge-beside-a-delete"),
        pytest.param("a pass", (base_reclaim, "delete_objects"), "a delete", (None, HISTORY_FENCED), id="a-pass-beside-a-delete"),
    ],
)
def test_a_delete_in_a_data_directory_stops_once_the_tables_row_has_ended(  # noqa: PLR0913 — the case and what it reads
    warehoused: _Warehoused,
    deletes: str,
    at: tuple[ModuleType, str],
    ends: str,
    told: tuple[object, object],
    monkeypatch: pytest.MonkeyPatch,
    catalog_database: PostgresDatabase,
) -> None:
    """A table registered over a copy of the root then holds the directory, and every file in it is that table's."""
    table, copy = f"{warehoused.namespace}$t", "lance_catalog$db$copy"
    location = warehoused.create(table, _ids(0, 3))
    bucket, _, prefix = warehoused.directory(location).partition("/")
    warehoused.copy_the_root(location, "copy", bucket=warehoused.bucket)
    assert warehoused.client.post("/v1/namespace/lance_catalog$db/create", json={}).status_code == 200
    warehoused.create(table, _ids(3, 6), mode="overwrite")
    if deletes != "a pass":
        warehoused.door(table, "drop")
        _expired(catalog_database.url, table)
    (module, function), pending = at, [ends]
    delete, theirs = getattr(module, function), dict[str, int]()

    def _run(what: str) -> tuple[object, object]:
        match what:
            case "a pass":
                result = warehoused.maintained(table, location, now=datetime.now(UTC) + timedelta(days=8))
                return result.error, result.skipped
            case "maintenance's purge":
                out = warehoused.purged(location.rpartition("/")[0])
                return out.refused, out.purged
            case _:
                answer = warehoused.delete(purge=what == "a purge")
                return answer.status_code, answer.json().get("partial")

    def _meanwhile(*args: Any, **options: Any) -> object:  # noqa: ANN401 — the delete's own arguments
        if pending:
            _run(pending.pop())
            warehoused.door(copy, "register", location="copy")
            warehoused.s3.put_object(Bucket=bucket, Key=f"{prefix}/new.lance", Body=b"new")
            theirs.update(warehoused.keys(bucket, prefix))
        return delete(*args, **options)

    monkeypatch.setattr(module, function, _meanwhile)

    answered = _run(deletes)

    assert warehoused.keys(bucket, prefix) == theirs, "a file went that the directory's new holder had there"
    assert answered == told


def test_a_purge_that_another_attempt_took_over_ends_no_more_records(
    warehoused: _Warehoused, monkeypatch: pytest.MonkeyPatch, catalog_database: PostgresDatabase
) -> None:
    """It is taken over once the first directory is deleted. The next record names none, so no delete of files notices it."""
    location = warehoused.create(f"{warehoused.namespace}$t", _ids(0, 3))
    later = f"{location.rpartition('/')[0]}/z"
    seeding.put_base_record(catalog_database.url, later, [])
    delete_directories = data_directories.delete_directories

    def _then_taken_over(*args: Any, **options: Any) -> data_directories.Deleted:  # noqa: ANN401 — the delete's own arguments
        deleted = delete_directories(*args, **options)
        with psycopg.connect(catalog_database.url, autocommit=True) as connection:
            connection.execute("UPDATE sjobod.warehouses SET deleting_attempt = 'another', deleting_since = now() WHERE deleting_by IS NOT NULL")
        return deleted

    monkeypatch.setattr(data_directories, "delete_directories", _then_taken_over)

    answer = warehoused.delete(purge=True)

    assert (answer.status_code, seeding.base_record_locations(catalog_database.url)) == (409, [later.removeprefix("s3://")]), answer.text


def _a_deregister_stops(warehoused: _Warehoused, table: str) -> None:
    warehoused.create(table, _ids(0, 3))
    with _failing(table_claims, "end", DatabaseUnansweredError("the catalog's database did not answer")):
        assert warehoused.client.post(f"/v1/table/{quote(table, safe='$')}/deregister", json={}).status_code == 503


def _a_create_stops(warehoused: _Warehoused, table: str) -> None:
    with _failing(table_claims, "settle", DatabaseUnansweredError("the catalog's database did not answer")):
        warehoused.creating(table, _ids(0, 3))


def _a_rename_stops_at(module: ModuleType, function: str, warehoused: _Warehoused, table: str) -> None:
    warehoused.create(table, _ids(0, 3))
    served = [warehoused.warehouse, "served"]
    assert warehoused.client.post(f"/v1/namespace/{'$'.join(served)}/create", json={}).status_code == 200
    with _failing(module, function, DatabaseUnansweredError("the catalog's database did not answer")):
        stopped = warehoused.client.post(f"/v1/table/{quote(table, safe='$')}/rename", json={"new_namespace_id": served, "new_table_name": "b"})
    assert stopped.status_code == 503, stopped.text


def _a_rename_stops_without_a_name(warehoused: _Warehoused, table: str) -> None:
    _a_rename_stops_at(rename, "_register_destination", warehoused, table)


def _a_rename_stops_at_a_new_name_whose_namespace_is_lost(warehoused: _Warehoused, table: str) -> None:
    """No listing of a namespace shows the table then, and its new name still stands."""
    _a_rename_stops_at(table_claims, "settle", warehoused, table)
    root = warehoused.client.get(f"/management/v1/warehouses/{warehoused.warehouse}").json()["root_uri"].rstrip("/")
    lance.dataset(f"{root}/__manifest", storage_options=warehoused.key.in_clear()).delete(f"object_id = '{warehoused.warehouse}$served'")


def _a_registration_again_stops(warehoused: _Warehoused, table: str) -> None:
    """The base record that the first registration wrote stands all the while."""
    warehoused.write_own(f"s3://{warehoused.warehouse}/mine")
    warehoused.door(table, "register", location="mine")
    warehoused.door(table, "deregister")
    unanswered = DatabaseUnansweredError("the catalog's database did not answer")
    with _failing(table_claims, "record", unanswered), _failing(table_claims, "end", unanswered):
        assert warehoused.client.post(f"/v1/table/{quote(table, safe='$')}/register", json={"location": "mine"}).status_code == 503


def _an_earlier_purge_stops(warehoused: _Warehoused, table: str) -> None:
    """Its process died before it deleted the directory, so nothing gave its hold back."""
    warehoused.create(table, _ids(0, 3))
    warehoused.door(table, "deregister")
    with _failing(*_STORE_REFUSES), _failing(kept_directories, "_give_back", DatabaseUnansweredError("the catalog's database did not answer")):
        assert warehoused.delete(purge=True).status_code == 503


@pytest.mark.parametrize(
    ("stop", "bucket_missing", "aged", "refused", "settled"),
    [
        pytest.param(_a_create_stops, False, False, 409, 1, id="a-create"),
        pytest.param(_a_deregister_stops, False, False, 503, 1, id="a-deregister"),
        pytest.param(_a_deregister_stops, True, False, 409, 1, id="a-deregister-and-the-bucket-is-missing"),
        pytest.param(_a_rename_stops_without_a_name, False, False, 409, 1, id="a-rename-without-a-name"),
        pytest.param(_a_rename_stops_without_a_name, True, False, 409, 0, id="a-rename-and-the-bucket-is-missing"),
        pytest.param(_a_rename_stops_at_a_new_name_whose_namespace_is_lost, False, True, 503, 0, id="a-rename-whose-new-name-stands-in-a-lost-namespace"),
        pytest.param(_a_registration_again_stops, False, False, 503, 1, id="a-registration-again"),
        pytest.param(_an_earlier_purge_stops, False, False, 409, 1, id="an-earlier-purge"),
    ],
)
def test_a_purge_refused_over_an_unfinished_change_of_a_table_ends_its_data_directory_when_sent_again(  # noqa: PLR0913 — the case and what it reads
    warehoused: _Warehoused,
    stop: Callable[[_Warehoused, str], None],
    bucket_missing: bool,
    aged: bool,
    refused: int,
    settled: int,
    catalog_database: PostgresDatabase,
) -> None:
    """The purge is sent again after one tick of the catalog's timer. `settled` is how many steps that tick finished."""
    stop(warehoused, f"{warehoused.namespace}$t")
    (table_uuid,) = seeding.owed_tables(catalog_database.url)
    row = seeding.read_table(catalog_database.url, table_uuid)
    assert row is not None
    directory = warehoused.directory(f"s3://{row.path}")
    created = warehoused.files(directory)
    assert created, "precondition: the table has files in its data directory"
    if bucket_missing:
        warehoused.lose_the_bucket(row.path.partition("/")[0])
    if aged:
        seeding.age_table_step(catalog_database.url, table_uuid, by=2 * LEASE)

    first = warehoused.delete(purge=True)

    assert (first.status_code, first.json().get("bucket_purged", False)) == (refused, False), first.text
    assert (seeding.owed_tables(catalog_database.url), warehoused.files(directory)) == ([table_uuid], created), "the refused purge went past the table"
    seeding.age_table_step(catalog_database.url, table_uuid, by=2 * LEASE)
    assert warehoused.client.portal is not None
    ticked = warehoused.client.portal.call(owed_steps.tick, Tick(app_of(warehoused.client), get_settings()))
    assert ticked.settled == settled, ticked
    again = warehoused.delete(purge=True)
    assert again.status_code == 200, again.text
    assert warehoused.files(directory) == {}, "the table's data directory outlived its warehouse"
    assert (seeding.table_at(catalog_database.url, row.path), seeding.base_record_locations(catalog_database.url)) == (None, [])

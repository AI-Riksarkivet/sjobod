"""The catalog reclaims the history of each root's `__manifest`, which Lance's `dir` backend never does.

Every namespace operation writes a version of it. A connection must be younger than the retention: the backend reloads a
held `__manifest` by probing only the version after it, so it would never see past a reclaimed one.
"""

import importlib.util
import io
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_hex
from typing import TYPE_CHECKING, cast
from unittest.mock import create_autospec

import boto3
import lance
import psycopg
import pyarrow as pa
import pytest
from fastapi.testclient import TestClient
from lance_namespace import CreateNamespaceRequest, DropNamespaceRequest, LanceNamespace, RegisterTableRequest, ServiceUnavailableError, connect
from pydantic import BaseModel, ConfigDict

from lakehouse.database import Database
from lakehouse.lancekit.versions import committed_at
from lakehouse.records.warehouse_records import WarehouseRecord
from lakehouse.storage import stored_objects
from lakehouse.storage.errors import StorageError
from lakehouse.storage.options import StorageOptions
from tests import seeding, served_warehouses
from tests.app_state import app_of
from tests.postgres_server import PostgresDatabase
from tests.store_answers import answered


if TYPE_CHECKING:
    from catalog.api.manifest_reclaim import ManifestReclaimTick


class Catalog(BaseModel):
    """The catalog app over an estate root, a registered warehouse on its bucket, and the database its row is in."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    client: TestClient
    estate: str
    warehouse: WarehouseRecord
    database_url: str


@pytest.fixture
def catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, moto_url: str, catalog_database: PostgresDatabase) -> Iterator[Catalog]:
    """The catalog with its own namespace connections, keeping only the latest `__manifest` version."""
    estate = tmp_path / "estate"
    for key, value in {
        "LANCE_REST_IMPL": "dir",
        "LANCE_REST_ROOT": str(estate),
        "LANCE_S3_ENDPOINT": moto_url,
        "LANCE_S3_ACCESS_KEY_ID": "test",
        "LANCE_S3_SECRET_ACCESS_KEY": "test",
        "LANCE_MANIFEST_RETAIN_SECONDS": "0",
    }.items():
        monkeypatch.setenv(key, value)
    from catalog.core.config import get_settings

    get_settings.cache_clear()
    from catalog.main import app

    served = served_warehouses.serve_warehouse(catalog_database.url, get_settings(), {"id": "tenant", "project": "p"})
    with TestClient(app) as client:
        yield Catalog(client=client, estate=str(estate), warehouse=served, database_url=catalog_database.url)
    get_settings.cache_clear()


def _tenant(catalog: Catalog) -> LanceNamespace:
    """The tenant warehouse's directory catalog, as a second writer to its root opens it."""
    from catalog.core.config import get_settings

    return served_warehouses.catalog_of(get_settings(), catalog.warehouse)


def _reclaim(catalog: Catalog, *, now: datetime | None = None) -> ManifestReclaimTick:
    """Run one reclaim tick on the catalog's own event loop, judging ages at `now` if given."""
    from catalog.api import manifest_reclaim
    from catalog.api.ticks import Tick
    from catalog.core.config import get_settings

    assert catalog.client.portal is not None, "the reclaim ticks inside the app's lifespan"
    return catalog.client.portal.call(manifest_reclaim.tick, Tick(app_of(catalog.client), get_settings(), clock=lambda: now or datetime.now(UTC)))


@pytest.fixture
def failed_roots(monkeypatch: pytest.MonkeyPatch) -> Callable[[], list[int]]:
    """Each exported series of `catalog.manifest_reclaim.failed`. Request it before the catalog, which starts on it."""
    from opentelemetry import metrics as otel_metrics
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader, NumberDataPoint

    from catalog.api import manifest_reclaim as tick

    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    spec = importlib.util.find_spec(tick.__name__)
    assert spec is not None and spec.loader is not None, "the tick's module has no loader to run it again with"
    measured = importlib.util.module_from_spec(spec)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(otel_metrics, "get_meter", lambda name, *_args, **_kwargs: provider.get_meter(name))
        spec.loader.exec_module(measured)
    monkeypatch.setattr(tick, "_failed", measured._failed)

    def counts() -> list[int]:
        found: list[int] = []
        data = reader.get_metrics_data()
        for resource in data.resource_metrics if data is not None else ():
            for scope in resource.scope_metrics:
                for metric in scope.metrics:
                    if metric.name != "catalog.manifest_reclaim.failed":
                        continue
                    # A counter only ever yields `NumberDataPoint`, the member of the reader's point union that has a value.
                    found.extend(int(point.value) for point in cast(Sequence[NumberDataPoint], metric.data.data_points))
        return found

    return counts


def _index(root: str, version: int | None = None) -> lance.LanceDataset:
    """The `__manifest` of `root` at `version`, or its latest."""
    from catalog.core.config import get_settings

    return lance.dataset(f"{root}/__manifest", version=version, storage_options=get_settings().storage_options().in_clear())


def _object_ids(root: str, version: int) -> list[str]:
    return _index(root, version).to_table(columns=["object_id"]).column(0).to_pylist()


def _versions(root: str) -> list[int]:
    return [int(v["version"]) for v in _index(root).versions()]


def test_the_reclaim_keeps_each_roots_history_bounded_and_the_catalog_reads_the_latest(catalog: Catalog) -> None:
    """A connection the catalog built before another writer moved the root on still lists what that writer made."""
    assert catalog.client.post("/v1/namespace/lance_catalog$kept/create", json={}).status_code == 200
    replica = connect("dir", {"root": catalog.estate})
    replica.create_namespace(CreateNamespaceRequest(id=["lance_catalog", "other"]))
    replica.create_namespace(CreateNamespaceRequest(id=["lance_catalog", "gone"]))
    replica.drop_namespace(DropNamespaceRequest(id=["lance_catalog", "gone"]))
    tenant = _tenant(catalog)
    for name in ("w_kept", "w_gone"):
        tenant.create_namespace(CreateNamespaceRequest(id=["tenant", name]))
    tenant.drop_namespace(DropNamespaceRequest(id=["tenant", "w_gone"]))

    _reclaim(catalog)

    warehouse = catalog.warehouse.root_uri
    assert {root: len(_versions(root)) for root in (catalog.estate, warehouse)} == {catalog.estate: 1, warehouse: 1}
    assert [v for v in _versions(catalog.estate) if "lance_catalog$gone" in _object_ids(catalog.estate, v)] == []
    assert [v for v in _versions(warehouse) if "tenant$w_gone" in _object_ids(warehouse, v)] == []
    listed = catalog.client.get("/v1/namespace/lance_catalog/list")
    assert listed.status_code == 200, listed.text
    assert sorted(listed.json()["namespaces"]) == ["kept", "other"]


def test_a_root_the_reclaim_cannot_read_is_counted_and_leaves_the_others(failed_roots: Callable[[], list[int]], catalog: Catalog, moto_url: str) -> None:
    """The counter's series starts at 0 with the catalog, so the first failure is an increase an alert can see."""
    broken = f"broken-{token_hex(4)}"
    store = boto3.client("s3", endpoint_url=moto_url, aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    store.create_bucket(Bucket=broken)
    store.put_object(Bucket=broken, Key="__manifest/_versions/1.manifest", Body=b"not a Lance manifest")
    seeding.put_warehouse(catalog.database_url, {"id": "broken", "bucket": broken, "project": "p"})
    tenant = _tenant(catalog)
    for name in ("one", "two"):
        tenant.create_namespace(CreateNamespaceRequest(id=["tenant", name]))

    at_start = failed_roots()

    tick = _reclaim(catalog)

    expected = ([0], 1, [catalog.estate, catalog.warehouse.root_uri], [1])
    assert (at_start, tick.failed, [done.root for done in tick.reclaimed], failed_roots()) == expected


def _with_a_lost_file(catalog: Catalog, moto_url: str) -> str:
    """The tenant's root with namespace `kept`, whose index's newest version, the one that adds `lost`, names a deleted file."""
    for name in ("kept", "lost"):
        assert catalog.client.post(f"/v1/namespace/tenant${name}/create", json={}).status_code == 200
    _lose_the_newest_file(catalog, moto_url)
    return catalog.warehouse.root_uri


def _lose_the_newest_file(catalog: Catalog, moto_url: str) -> None:
    (written,) = [file.path for fragment in _index(catalog.warehouse.root_uri).get_fragments() for file in fragment.data_files()]
    store = boto3.client("s3", endpoint_url=moto_url, aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    store.delete_object(Bucket=catalog.warehouse.bucket, Key=f"__manifest/data/{written}")


def _settle_owed_steps(catalog: Catalog) -> None:
    from catalog.api import owed_steps
    from catalog.api.ticks import Tick
    from catalog.core.config import get_settings

    assert catalog.client.portal is not None, "the timer ticks inside the app's lifespan"
    catalog.client.portal.call(owed_steps.tick, Tick(app_of(catalog.client), get_settings()))


def _with_lost_index_files(catalog: Catalog, moto_url: str) -> str:
    """As `_with_a_lost_file`, but `lost` was added by a client that builds indexes over the list, and only their files are gone."""
    from catalog.core.config import get_settings

    assert catalog.client.post("/v1/namespace/tenant$kept/create", json={}).status_code == 200
    root, so = catalog.warehouse.root_uri, get_settings().storage_options()
    options = {"root": root, "inline_optimization_enabled": "true"} | {f"storage.{key}": value for key, value in so.in_clear().items()}
    connect("dir", options).create_namespace(CreateNamespaceRequest(id=["tenant", "lost"]))
    store = boto3.client("s3", endpoint_url=moto_url, aws_access_key_id="test", aws_secret_access_key="test", region_name="us-east-1")
    for held in store.list_objects_v2(Bucket=catalog.warehouse.bucket, Prefix="__manifest/_indices/")["Contents"]:
        store.delete_object(Bucket=catalog.warehouse.bucket, Key=held["Key"])
    return root


@pytest.mark.parametrize("with_lost", [pytest.param(_with_a_lost_file, id="data-file"), pytest.param(_with_lost_index_files, id="index-files")])
def test_an_index_whose_newest_version_lost_its_file_is_brought_back_to_the_version_before(
    with_lost: Callable[[Catalog, str], str], catalog: Catalog, moto_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    """A commit whose answer was lost leaves such a version, and the owed-steps tick undoes it; a whole index is left as it is."""
    root = with_lost(catalog, moto_url)
    newest, estate = _index(root).version, _versions(catalog.estate)

    _settle_owed_steps(catalog)

    said = [vars(line) for line in caplog.records if line.getMessage() == "manifest_version_undone"]
    assert [(line["root"], line["undone"], line["restored"]) for line in said] == [(root, newest, newest - 1)]
    listed = catalog.client.get("/v1/namespace/tenant/list")
    assert (listed.status_code, listed.json()["namespaces"]) == (200, ["kept"])
    assert _versions(catalog.estate) == estate


def _with_a_table(catalog: Catalog) -> None:
    """Create `tenant$n$t` with one row."""
    assert catalog.client.post("/v1/namespace/tenant$n/create", json={}).status_code == 200
    rows = pa.table({"id": [1]})
    sink = io.BytesIO()
    with pa.ipc.new_stream(sink, rows.schema) as stream:
        stream.write_table(rows)
    made = catalog.client.post("/v1/table/tenant$n$t/create", content=sink.getvalue(), headers={"Content-Type": "application/vnd.apache.arrow.stream"})
    assert made.status_code == 200, made.text


@pytest.mark.parametrize("settled_before", [pytest.param(False, id="drop-still-owed"), pytest.param(True, id="drop-settled")])
def test_a_drop_whose_version_is_undone_after_its_answer_still_removes_the_name(
    settled_before: bool, catalog: Catalog, moto_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The index reads without the table once the deregister has failed, and loses that version's file only then."""
    from catalog.core import native

    _with_a_table(catalog)
    answer = native.call

    def unanswered(ns: LanceNamespace, method: str, request: BaseModel) -> object:
        done = answer(ns, method, request)
        if method == "deregister_table":
            monkeypatch.setattr(native, "call", answer)
            raise ServiceUnavailableError("the store did not answer")
        return done

    monkeypatch.setattr(native, "call", unanswered)
    dropped = catalog.client.post("/v1/table/tenant$n$t/drop?purge=true", json={})
    if settled_before:
        _settle_owed_steps(catalog)
    _lose_the_newest_file(catalog, moto_url)
    _settle_owed_steps(catalog)

    listed = catalog.client.get("/v1/namespace/tenant$n/table/list")
    with psycopg.connect(catalog.database_url) as held:
        owed = held.execute("SELECT owed_step, dropped_at IS NOT NULL FROM sjobod.governed_objects WHERE kind = 'table'").fetchall()
    assert (dropped.status_code, listed.status_code, listed.json().get("tables"), owed) == (503, 200, [], [(None, True)])


def test_a_table_whose_name_is_undone_after_its_answer_gets_it_back_under_its_uuid(catalog: Catalog, moto_url: str) -> None:
    """The version before the rename's newest lists neither name, and the locks and grants of a table are held on its uuid."""
    _with_a_table(catalog)
    renamed = catalog.client.post("/v1/table/tenant$n$t/rename", json={"new_table_name": "u", "new_namespace_id": ["tenant", "n"]})
    before = catalog.client.post("/v1/table/tenant$n$u/describe", json={})
    _lose_the_newest_file(catalog, moto_url)

    _settle_owed_steps(catalog)

    listed = catalog.client.get("/v1/namespace/tenant$n/table/list")
    assert (renamed.status_code, listed.status_code, listed.json().get("tables")) == (200, 200, ["u"])
    after = catalog.client.post("/v1/table/tenant$n$u/describe", json={})
    assert after.json() == before.json()
    with psycopg.connect(catalog.database_url) as held:
        assert held.execute("SELECT name, owed_step FROM sjobod.governed_objects WHERE kind = 'table'").fetchall() == [("tenant$n$u", None)]


def _sent(catalog: Catalog, path: str, body: dict[str, object] | None = None) -> None:
    answer = catalog.client.post(path, json=body or {})
    assert answer.status_code == 200, answer.text


def _from_an_older_list(catalog: Catalog, *later: tuple[str, dict[str, object]]) -> None:
    """Send the requests `later`, give the tenant's root the list it had before them, and create a namespace on that."""
    from catalog.core.config import get_settings

    root = catalog.warehouse.root_uri
    older = _index(root)
    for path, body in later:
        _sent(catalog, path, body)
    listed = lance.LanceOperation.Overwrite(older.schema, [fragment.metadata for fragment in older.get_fragments()])
    lance.LanceDataset.commit(older.uri, listed, read_version=_index(root).version, storage_options=get_settings().storage_options().in_clear())
    _tenant(catalog).create_namespace(CreateNamespaceRequest(id=["tenant", "lost"]))


def _renamed(catalog: Catalog) -> None:
    _from_an_older_list(catalog, ("/v1/table/tenant$n$t/rename", {"new_table_name": "u", "new_namespace_id": ["tenant", "n"]}))


def _declared_with_its_namespace(catalog: Catalog) -> None:
    _from_an_older_list(catalog, ("/v1/namespace/tenant$new/create", {}), ("/v1/table/tenant$new$t/declare", {}))


def _declared_two(catalog: Catalog) -> None:
    _from_an_older_list(catalog, ("/v1/table/tenant$n$a/declare", {}), ("/v1/table/tenant$n$b/declare", {}))


def _listed_since_its_drop(catalog: Catalog) -> None:
    """A dropped table that the list names, and a namespace created on that list."""
    place = catalog.client.post("/v1/table/tenant$n$t/describe", json={}).json()["location"].removeprefix(f"{catalog.warehouse.root_uri}/")
    _sent(catalog, "/v1/table/tenant$n$t/drop?purge=true")
    _tenant(catalog).register_table(RegisterTableRequest(id=["tenant", "n", "t"], location=place))
    _tenant(catalog).create_namespace(CreateNamespaceRequest(id=["tenant", "lost"]))


def _listed_long_since_its_drop(catalog: Catalog) -> None:
    """The same with a drop of a day ago, and the namespace dropped again."""
    _listed_since_its_drop(catalog)
    with psycopg.connect(catalog.database_url) as held:
        held.execute("UPDATE sjobod.governed_objects SET dropped_at = dropped_at - interval '1 day' WHERE kind = 'table'")
    _tenant(catalog).drop_namespace(DropNamespaceRequest(id=["tenant", "lost"]))


@pytest.mark.parametrize(
    ("arrange", "left"),
    [
        pytest.param(_renamed, ["tenant$n$u"], id="its-former-name-is-listed"),
        pytest.param(_declared_with_its_namespace, ["tenant$new$t"], id="its-namespace-is-not-listed"),
        pytest.param(_declared_two, ["tenant$n$a", "tenant$n$b"], id="more-than-one-table"),
        pytest.param(_listed_since_its_drop, ["tenant$n$t"], id="dropped-and-the-version-added-a-name"),
        pytest.param(_listed_long_since_its_drop, ["tenant$n$t"], id="dropped-long-before-the-list-was-written"),
    ],
)
def test_a_repair_leaves_a_difference_that_its_undone_version_cannot_have_made(
    arrange: Callable[[Catalog], None], left: list[str], catalog: Catalog, moto_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    """The list or the database came back from another time. A name taken away then may be a table's only one, or what keeps its files."""
    _with_a_table(catalog)
    arrange(catalog)
    root = catalog.warehouse.root_uri
    before = _object_ids(root, _index(root).version - 1)
    _lose_the_newest_file(catalog, moto_url)

    _settle_owed_steps(catalog)

    with psycopg.connect(catalog.database_url) as held:
        owed = held.execute("SELECT name FROM sjobod.governed_objects WHERE owed_step IS NOT NULL").fetchall()
    said = [vars(line) for line in caplog.records if line.getMessage() == "index_and_rows_differ"]
    assert (_object_ids(root, _index(root).version), owed) == (before, [])
    assert [(line["root"], line["count"], sorted(line["first"])) for line in said] == [(root, len(left), left)]


def test_a_repair_another_writer_outran_undoes_nothing(catalog: Catalog, moto_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Another replica repairs the index, and a namespace is created on it, after this repair read the index."""
    from catalog.core.config import get_settings
    from catalog.services import manifest_mend

    root, so = _with_a_lost_file(catalog, moto_url), get_settings().storage_options()
    missing_files, database = manifest_mend.missing_files, app_of(catalog.client).state.database

    def outrun(*read: str | lance.LanceDataset | StorageOptions) -> list[str]:
        monkeypatch.setattr(manifest_mend, "missing_files", missing_files)
        assert manifest_mend.mend(root, so, database) is not None
        _tenant(catalog).create_namespace(CreateNamespaceRequest(id=["tenant", "rival"]))
        return ["lost.lance"]

    monkeypatch.setattr(manifest_mend, "missing_files", outrun)
    with pytest.raises(OSError, match="Commit conflict"):
        manifest_mend.mend(root, so, database)

    assert "tenant$rival" in _object_ids(root, _index(root).version)


def test_an_index_is_not_repaired_while_the_store_does_not_answer(catalog: Catalog, moto_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from catalog.core.config import get_settings
    from catalog.services import manifest_mend

    root = _with_a_lost_file(catalog, moto_url)
    before = _versions(root)
    store = create_autospec(boto3.client("s3", region_name="us-east-1"), instance=True)
    store.head_object.side_effect = answered(503, "SlowDown", operation="HeadObject")
    monkeypatch.setattr(stored_objects, "object_client", lambda _options: store)

    with pytest.raises(StorageError):
        manifest_mend.mend(root, get_settings().storage_options(), app_of(catalog.client).state.database)

    assert _versions(root) == before


def test_a_repair_that_gets_no_answer_delays_a_tick_by_one_root_and_starves_none(catalog: Catalog, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each look takes as long as Lance tries a store that never answers, and the steps of locks are taken before the first."""
    from catalog.api import lock_steps, manifest_mend

    clock, met = _Clock(), []

    def unanswered(root: str, _options: StorageOptions, _database: Database) -> None:
        met.append(root)
        clock.now += 33
        raise ServiceUnavailableError("the store's credential is unavailable")

    async def locks(_ctx: object) -> lock_steps.LockStepsTick:
        met.append("locks")
        return lock_steps.LockStepsTick()

    monkeypatch.setattr(manifest_mend, "monotonic", clock)
    monkeypatch.setattr(manifest_mend.manifest_mend, "mend", unanswered)
    monkeypatch.setattr(lock_steps, "tick", locks)
    for _ in range(64):
        _settle_owed_steps(catalog)

    roots = {catalog.estate, catalog.warehouse.root_uri}
    assert (met[::2], len(met), set(met[1::2])) == (["locks"] * 64, 128, roots)


def test_the_reclaim_leaves_an_index_it_cannot_read_every_version(catalog: Catalog, moto_url: str) -> None:
    """The version before the newest is the only whole copy of the list, whatever its age."""
    root = _with_a_lost_file(catalog, moto_url)
    before = _versions(root)

    tick = _reclaim(catalog)

    assert (tick.failed, _versions(root)) == (1, before)


def test_the_reclaim_keeps_a_version_that_was_replaced_within_the_retention(catalog: Catalog) -> None:
    """The newest version may still lose its file, and the one before it may be older than the retention by then."""
    tenant, root = _tenant(catalog), catalog.warehouse.root_uri
    for name in ("one", "two"):
        tenant.create_namespace(CreateNamespaceRequest(id=["tenant", name]))
    *_, before, newest = _index(root).versions()

    _reclaim(catalog, now=committed_at(newest) - timedelta(microseconds=1))

    assert _versions(root) == [before["version"], newest["version"]]


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.mark.parametrize(
    ("age", "built_again"),
    [pytest.param(99.999, False, id="younger-than-a-quarter"), pytest.param(100.0, True, id="a-quarter-of-the-retention")],
)
def test_a_connection_is_built_again_once_a_quarter_of_the_retention_old(
    age: float, built_again: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other three quarters of the retention are the margin for clocks that disagree. Here it is 400 s."""
    for key, value in {
        "LANCE_REST_IMPL": "dir",
        "LANCE_REST_ROOT": str(tmp_path),
        "LANCE_S3_ACCESS_KEY_ID": "test",
        "LANCE_S3_SECRET_ACCESS_KEY": "test",
        "LANCE_MANIFEST_RETAIN_SECONDS": "400",
    }.items():
        monkeypatch.setenv(key, value)
    from catalog.core.config import Settings
    from catalog.core.namespace import NamespaceConnections

    settings, clock = Settings(), _Clock()
    connections = NamespaceConnections(clock=clock)
    first = connections.connection(settings)
    clock.now = age

    served = connections.connection(settings)

    assert (served is not first) is built_again


def test_the_namespace_index_is_written_without_indexes_of_its_own(catalog: Catalog) -> None:
    """The spec's three indexes cost more store requests than they save: `__manifest` is one data file, read in one GET."""
    assert catalog.client.post("/v1/namespace/lance_catalog$one/create", json={}).status_code == 200

    indexes = lance.dataset(f"{catalog.estate}/__manifest").describe_indices()

    assert indexes == []

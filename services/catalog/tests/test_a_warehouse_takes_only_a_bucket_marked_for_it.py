"""A warehouse takes a standing bucket only on that warehouse's mark, the bucket tag `sjobod.warehouse`.

An unmarked bucket is taken over only by a create naming `adopt_bucket` from a holder of the estate's `can_adopt_bucket`.
A bucket marked for another warehouse is refused even then, and so is one in which tables may have a base.
"""

import json
from secrets import token_hex
from typing import Any

import boto3
import pytest

from catalog.core.config import get_settings
from catalog.services.warehouses import BUCKET_MARK
from lakehouse.records.base_registry import BaseOrigin, BaseRole, RecordedBase, claim_bases
from tests import seeding
from tests.app_state import app_of
from tests.control_emitter_double import ControlEmitterDouble
from tests.governed_catalog import GovernedCatalog
from tests.postgres_server import PostgresDatabase


def _store(moto_url: str) -> Any:  # noqa: ANN401 — boto3's client is untyped
    return boto3.client("s3", endpoint_url=moto_url, region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test")


def _mark(store: Any, bucket: str) -> str | None:  # noqa: ANN401 — boto3's client is untyped
    try:
        tags = store.get_bucket_tagging(Bucket=bucket)["TagSet"]
    except store.exceptions.ClientError:
        return None
    return {tag["Key"]: tag["Value"] for tag in tags}.get(BUCKET_MARK)


def test_a_bucket_standing_unmarked_or_marked_for_another_is_taken_only_by_the_estates_adoption(
    administered: tuple[GovernedCatalog, ControlEmitterDouble], catalog_database: PostgresDatabase, moto_url: str
) -> None:
    catalog, _ = administered
    store = _store(moto_url)
    assert catalog.client.post("/management/v1/projects", json={"id": "acme"}, headers=catalog.bearer("root")).status_code == 200
    catalog.store.write((catalog.person("alice"), "admin", "project:acme"))
    found, foreign = f"found-{token_hex(4)}", f"foreign-{token_hex(4)}"
    store.create_bucket(Bucket=found)
    store.put_object(Bucket=found, Key="kept", Body=b"x")
    store.create_bucket(Bucket=foreign)
    store.put_bucket_tagging(Bucket=foreign, Tagging={"TagSet": [{"Key": BUCKET_MARK, "Value": "elsewhere"}]})

    def create(caller: str, warehouse: str, bucket: str, **asked: bool) -> tuple[int, int | None]:
        answer = catalog.client.post(
            "/management/v1/warehouses", json={"id": warehouse, "project": "acme", "bucket": bucket, **asked}, headers=catalog.bearer(caller)
        )
        return answer.status_code, answer.json().get("code")

    unmarked = create("alice", "wh-found", found)
    not_hers = create("alice", "wh-found", found, adopt_bucket=True)
    another = create("root", "wh-foreign", foreign, adopt_bucket=True)
    refused = (seeding.read_warehouse(catalog_database.url, "wh-found"), seeding.read_warehouse(catalog_database.url, "wh-foreign"), _mark(store, found))
    adopted = create("root", "wh-found", found, adopt_bucket=True)
    made = create("alice", "wh-made", f"made-{token_hex(4)}")

    assert (unmarked, not_hers, another, refused) == ((409, 2), (403, 15), (409, 2), (None, None, None))
    assert (adopted, _mark(store, found), _mark(store, foreign)) == ((200, None), "wh-found", "elsewhere")
    assert "kept" in [held["Key"] for held in store.list_objects_v2(Bucket=found)["Contents"]]
    assert made == (200, None)


def test_a_bucket_in_which_tables_may_have_a_base_backs_no_new_warehouse(
    administered: tuple[GovernedCatalog, ControlEmitterDouble], catalog_database: PostgresDatabase, moto_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog, _ = administered
    store, run = _store(moto_url), token_hex(4)
    approved, pointed_at, written_to, stands = (f"{name}-{run}" for name in ("approved", "pointed", "written", "stands"))
    catalog.store.write((catalog.person("root"), "operator", "estate:sjobod"))
    catalog.ok("/management/v1/projects", "root", json={"id": "acme"})
    catalog.ok("/management/v1/warehouses", "root", json={"id": "wh-stands", "project": "acme", "bucket": stands})
    monkeypatch.setenv("LANCE_EXTERNAL_BLOB_BASES", json.dumps({f"s3://{bucket}/photos": ["wh-elsewhere"] for bucket in (approved, stands)}))
    get_settings.cache_clear()
    for bucket, role in ((pointed_at, BaseRole.EXTERNAL_BLOB), (written_to, BaseRole.DATA)):
        # `%2D` is a hyphen, which a base may be spelled with.
        base = RecordedBase(path=f"s3://{bucket.replace('-', '%2D')}/photos", role=role, origin=BaseOrigin.CREATE)
        claim_bases(app_of(catalog.client).state.database, "s3://wh-elsewhere/secret-table", [base])

    def create(warehouse: str, bucket: str, **asked: str | bool) -> Any:  # noqa: ANN401 — an httpx Response
        body = {"id": warehouse, "project": "acme", "bucket": bucket, **asked}
        return catalog.client.post("/management/v1/warehouses", json=body, headers=catalog.bearer("root"))

    for bucket in (approved, pointed_at, written_to):
        made = create("wh-late", bucket)
        assert bucket not in [listed["Name"] for listed in store.list_buckets()["Buckets"]]
        store.create_bucket(Bucket=bucket)
        for refused in (made, create("wh-late", bucket, adopt_bucket=True), create("wh-late", bucket, adopt_bucket=True, managed_by="git")):
            assert (refused.status_code, refused.json().get("code")) == (400, 13), refused.text
            assert [named for named in ("elsewhere", "secret-table") if named in refused.text] == []
        assert (seeding.read_warehouse(catalog_database.url, "wh-late"), _mark(store, bucket)) == (None, None)
    assert create("wh-stands", stands).status_code == 200

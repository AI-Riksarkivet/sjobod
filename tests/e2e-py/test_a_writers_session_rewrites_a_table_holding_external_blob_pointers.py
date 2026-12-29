"""A writer's credential can compact a table whose blobs live in another bucket, and cannot read that bucket.

The catalog vends no credential for the other bucket, since a prefix there may hold every tenant's objects. The rewrite
needs none, because Lance copies the pointers and opens nothing they name. Run by `make rustfs-provisioning`, since moto
enforces no session policy.
"""

import uuid
from collections.abc import Callable
from pathlib import Path

import lance
import pyarrow as pa
import pytest
from botocore.exceptions import ClientError
from lance.blob import Blob, blob_array
from lance.optimize import Compaction
from pydantic import SecretStr
from throwaway_rustfs import ThrowawayStore, catalog_vendor, s3_client, vended_client

from lakehouse.storage.credential import S3KeyPair
from lakehouse.storage.objectfs import lance_storage_options


pytestmark = pytest.mark.rustfs_provisioning


def _answer(call: Callable[[], object]) -> str:
    """The store's error code for `call`, or `taken`."""
    try:
        call()
    except ClientError as refused:
        return str(refused.response["Error"]["Code"])
    return "taken"


def test_a_writers_session_rewrites_the_table_and_is_refused_all_but_reads_and_puts_in_it(rustfs_store: ThrowawayStore, tmp_path: Path) -> None:
    suffix = uuid.uuid4().hex[:8]
    warehouse, external = f"wh-{suffix}", f"ext-{suffix}"
    root = s3_client(rustfs_store, rustfs_store.root_access_key, rustfs_store.root_secret())
    for bucket in (warehouse, external):
        root.create_bucket(Bucket=bucket)
    root_pair = S3KeyPair(access_key_id=rustfs_store.root_access_key, secret_access_key=SecretStr(rustfs_store.root_secret()))
    prefix = f"ns/{uuid.uuid4()}"
    location = f"s3://{warehouse}/{prefix}"
    base = lance.DatasetBasePath(f"s3://{external}/media/", name="media", is_dataset_root=False)
    for page in range(4):
        root.put_object(Bucket=external, Key=f"media/page-{page}.bin", Body=b"scan")
        rows = pa.table({"id": pa.array([page], pa.int64()), "payload": blob_array([Blob.from_uri(f"s3://{external}/media/page-{page}.bin")])})
        # The base is registered by the create and inherited by each append.
        lance.write_dataset(
            rows,
            location,
            mode="append" if page else "create",
            storage_options=lance_storage_options(rustfs_store.endpoint, root_pair, "us-east-1").in_clear(),
            data_storage_version="2.2",
            enable_stable_row_ids=True,
            initial_bases=None if page else [base],
        )
    root.put_object(Bucket=warehouse, Key="ns/sibling/data/1.lance", Body=b"sibling")
    vended = catalog_vendor(rustfs_store, tmp_path).vend(table_location=location, tier="write", session_name="compact")
    assert vended is not None

    # Executed and left uncommitted: the writer's policy leaves the final manifest to the catalog.
    table = lance.dataset(location, storage_options=vended.as_storage_options().in_clear())
    rewrites = [task.execute(table) for task in Compaction.plan(table, options={"target_rows_per_fragment": 1024}).tasks]

    assert len(rewrites) == 1, "the four one-row fragments were not planned as one rewrite"
    assert rewrites[0].new_fragments, "the rewrite wrote no fragment"
    writer = vended_client(rustfs_store, vended)
    own_file = next(item["Key"] for item in root.list_objects_v2(Bucket=warehouse, Prefix=f"{prefix}/data/")["Contents"])
    assert {
        "read an object a pointer names": _answer(lambda: writer.get_object(Bucket=external, Key="media/page-0.bin")),
        "read a sibling table": _answer(lambda: writer.get_object(Bucket=warehouse, Key="ns/sibling/data/1.lance")),
        "delete the table's own file": _answer(lambda: writer.delete_object(Bucket=warehouse, Key=own_file)),
    } == {
        "read an object a pointer names": "AccessDenied",
        "read a sibling table": "AccessDenied",
        "delete the table's own file": "AccessDenied",
    }

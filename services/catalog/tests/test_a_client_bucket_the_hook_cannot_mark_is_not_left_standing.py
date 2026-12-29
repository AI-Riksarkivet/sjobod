"""`catalog.object_store` creates a client's bucket and then marks it. When the mark fails it removes the bucket, because
every later run refuses an unmarked one. When the removal fails too, it says what the bucket's operator does.

The store is moto and its client fails the calls, since a tag value a store refuses would fail the next run too.
"""

import uuid
from pathlib import Path

import boto3
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from catalog import object_store
from lakehouse.storage.client import S3Client


@pytest.fixture
def plan(moto_url: str, tmp_path: Path) -> object_store.Plan:
    """A plan of one bucket, a client's, which is not there yet."""
    secret = tmp_path / "root-secret"
    secret.write_text("moto-never-checks")
    owners = {f"client-{uuid.uuid4().hex[:10]}": "client"}
    return object_store.Plan(endpoint=moto_url, root_access_key="root", root_secret_file=secret, buckets=(), client_buckets=owners, policies={})


@pytest.fixture
def store(moto_url: str, monkeypatch: pytest.MonkeyPatch) -> S3Client:
    """The root's client of the store, which each run uses."""
    client = boto3.client("s3", endpoint_url=moto_url, aws_access_key_id="root", aws_secret_access_key="moto-never-checks", region_name="us-east-1")
    monkeypatch.setattr(object_store, "_s3", lambda _plan, _secret: client)
    return client


def test_a_bucket_whose_mark_is_refused_is_removed_and_the_next_run_makes_it(plan: object_store.Plan, store: S3Client) -> None:
    [bucket] = plan.client_buckets
    refusals = [ClientError({"Error": {"Code": "InternalError"}}, "PutBucketTagging")]

    def refuse_once(**_: object) -> None:
        if refusals:
            raise refusals.pop()

    store.meta.events.register("before-call.s3.PutBucketTagging", refuse_once)

    with pytest.raises(object_store.ProvisionError, match=f"PutBucketTagging {bucket} refused: InternalError"):
        object_store.provision(plan)
    left = bucket in {entry["Name"] for entry in store.list_buckets()["Buckets"]}
    object_store.provision(plan)

    assert left is False, "the bucket the run could not mark was left standing"
    assert store.get_bucket_tagging(Bucket=bucket)["TagSet"] == [{"Key": "sjobod.client", "Value": "client"}]


def test_a_bucket_the_run_can_neither_mark_nor_remove_is_named_with_what_its_operator_does(plan: object_store.Plan, store: S3Client) -> None:
    [bucket] = plan.client_buckets

    def answer_nothing(**_: object) -> None:
        raise EndpointConnectionError(endpoint_url=plan.endpoint)

    for operation in ("PutBucketTagging", "DeleteBucket"):
        store.meta.events.register(f"before-call.s3.{operation}", answer_nothing)

    with pytest.raises(object_store.ProvisionError) as ended:
        object_store.provision(plan)

    assert bucket in {entry["Name"] for entry in store.list_buckets()["Buckets"]}
    assert str(ended.value).startswith(
        f"bucket {bucket} could be neither marked as client client's nor removed, and every later run stops on it until "
        "its operator removes it or tags it sjobod.client=client as the root: "
    )

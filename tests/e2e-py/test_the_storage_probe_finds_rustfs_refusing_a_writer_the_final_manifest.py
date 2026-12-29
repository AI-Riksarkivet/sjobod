"""RustFS lets a writer's credential stage a manifest and refuses it the final one, which only the catalog may write.

The writer's policy allows `_versions/*.manifest-*` and denies `*.manifest`. A name that matches both is refused only by a
store that puts a Deny above an Allow. Run by `make rustfs-provisioning`, since moto enforces no session policy.
"""

import uuid
from pathlib import Path

import pytest
from throwaway_rustfs import ThrowawayStore, catalog_vendor, s3_client

from catalog.services.storage_probe import run_scope_probe
from catalog.services.vend_probe import summarize_probe


pytestmark = pytest.mark.rustfs_provisioning


def test_the_probe_finds_rustfs_refusing_a_writer_the_final_manifest_and_every_ref(rustfs_store: ThrowawayStore, tmp_path: Path) -> None:
    bucket = f"wh-{uuid.uuid4().hex[:8]}"
    root = s3_client(rustfs_store, rustfs_store.root_access_key, rustfs_store.root_secret())
    root.create_bucket(Bucket=bucket)

    checks = run_scope_probe(f"s3://{bucket}", vendor=catalog_vendor(rustfs_store, tmp_path), store_endpoint=rustfs_store.endpoint, session_name="probe")

    report = summarize_probe(checks)
    assert {check.name: (check.outcome, check.detail) for check in checks if check.outcome != "pass"} == {}
    assert (report.enforced, report.commit_safe, report.versions_guarded) == (True, True, True)
    left = root.list_objects_v2(Bucket=bucket).get("Contents", [])
    assert [item["Key"] for item in left] == [], "the probe left objects in the warehouse's bucket"

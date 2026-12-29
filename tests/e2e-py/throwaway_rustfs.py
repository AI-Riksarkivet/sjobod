"""The throwaway RustFS that `make rustfs-provisioning` starts, clients on it, and tokens of the issuer it trusts.

Only that lane sets the `SJOBOD_RUSTFS_PROVISIONING_*` variables. These tests write a store's users and policies, so
nothing else may point them at a store.
"""

import os
import subprocess
import sys
from pathlib import Path

import boto3
from botocore.config import Config
from pydantic import BaseModel, ConfigDict

from catalog.core.vending import VendedSession, WebIdentityVendor
from catalog.object_store import AdminClient
from lakehouse.storage import client as product_client
from lakehouse.storage.client import S3Client
from lakehouse.storage.store_session import WebIdentity
from tests.chart.chart_render import DEFAULT_ARGS, render
from tests.script_module import SCRIPTS


#: The catalog ServiceAccount's subject in release `sjobod`, namespace `default`.
CATALOG_SUBJECT = "system:serviceaccount:default:sjobod-sa-catalog"
#: The audience the chart projects a store token for (`objectStore.identity.audience`).
STORE_AUDIENCE = "sjobod-object-store"


class ThrowawayStore(BaseModel):
    """The RustFS the lane binds, where its root secret is, and the issuer whose tokens it trusts."""

    model_config = ConfigDict(frozen=True)

    endpoint: str
    root_access_key: str
    root_secret_file: Path
    issuer: str
    #: The directory that holds the issuer's signing key.
    issuer_keys: Path

    def root_secret(self) -> str:
        return self.root_secret_file.read_text(encoding="utf-8").strip()


def bound_store() -> ThrowawayStore | None:
    """The store the lane bound, or `None` outside the lane."""
    endpoint = os.environ.get("SJOBOD_RUSTFS_PROVISIONING_ENDPOINT")
    if not endpoint:
        return None
    return ThrowawayStore(
        endpoint=endpoint,
        root_access_key=os.environ["SJOBOD_RUSTFS_PROVISIONING_ROOT_ACCESS_KEY"],
        root_secret_file=Path(os.environ["SJOBOD_RUSTFS_PROVISIONING_ROOT_SECRET_FILE"]),
        issuer=os.environ["SJOBOD_RUSTFS_PROVISIONING_ISSUER"],
        issuer_keys=Path(os.environ["SJOBOD_RUSTFS_PROVISIONING_ISSUER_KEYS"]),
    )


def admin(store: ThrowawayStore) -> AdminClient:
    """The provisioning hook's own admin client, signed with the store's root pair."""
    return AdminClient(store.endpoint, store.root_access_key, store.root_secret())


def canned_policy(component: str) -> str:
    """The store policy the chart renders for `component`'s ServiceAccount."""
    hook = next(d for d in render(*DEFAULT_ARGS) if d.get("kind") == "Job" and "object-store-provisioning" in d["metadata"]["name"])
    args = hook["spec"]["template"]["spec"]["containers"][0]["args"]
    return next(arg.split("=", 1)[1] for arg in args if arg.startswith("system:serviceaccount:") and arg.split("=", 1)[0].endswith(f"-sa-{component}"))


def lane_issuer(*arguments: str) -> None:
    """Run one command of the lane's stand-in issuer."""
    subprocess.run([sys.executable, str(SCRIPTS / "lane_store_issuer.py"), *arguments], check=True, timeout=60)


def web_identity(store: ThrowawayStore, token_file: Path) -> WebIdentity:
    """The exchange a workload holding `token_file` makes at the store."""
    return WebIdentity(token_file=token_file, endpoint=store.endpoint, region="us-east-1", role_arn="arn:aws:iam::000000000000:role/sjobod")


def catalog_vendor(store: ThrowawayStore, directory: Path) -> WebIdentityVendor:
    """The catalog's vendor on a token of its ServiceAccount, granted the policy the chart renders for it.

    The token is written to `directory`.
    """
    admin(store).put("add-canned-policy", {"name": CATALOG_SUBJECT}, canned_policy("catalog").encode())
    token = directory / "token"
    lane_issuer("mint", str(store.issuer_keys), store.issuer, CATALOG_SUBJECT, STORE_AUDIENCE, "600", str(token))
    return WebIdentityVendor(identity=web_identity(store, token))


def vended_client(store: ThrowawayStore, vended: VendedSession) -> S3Client:
    """An S3 client on the store, signed by a vended session."""
    return product_client.s3_client(store.endpoint, key_pair=vended.key_pair)


def s3_client(store: ThrowawayStore, access_key: str, secret_key: str, session_token: str | None = None):  # noqa: ANN201 — boto3's client type is generated at runtime
    """A path-style S3 client on the store, signed with `access_key` (and `session_token` for a session)."""
    return boto3.client(
        "s3",
        endpoint_url=store.endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        aws_session_token=session_token,
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 1}),
    )

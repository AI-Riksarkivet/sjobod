"""RustFS exchanges the catalog's ServiceAccount token for a session, and refuses every token that differs from it.

A workload holds no store key, so these refusals are all that keeps another workload out of the store. Run by
`make rustfs-provisioning`, whose store trusts a stand-in for the cluster's issuer.
"""

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from botocore.exceptions import ClientError
from pydantic import BaseModel, ConfigDict
from throwaway_rustfs import CATALOG_SUBJECT, STORE_AUDIENCE, ThrowawayStore, admin, canned_policy, lane_issuer, s3_client, web_identity

from lakehouse.storage.client import s3_client as session_client
from lakehouse.storage.store_session import exchange


pytestmark = pytest.mark.rustfs_provisioning

LIFETIME_SECONDS = 900


class _Token(BaseModel):
    """What one token claims, and whether the trusted issuer signed it. The defaults are the catalog's own token."""

    model_config = ConfigDict(frozen=True)

    subject: str = CATALOG_SUBJECT
    audience: str = STORE_AUDIENCE
    ttl_seconds: int = 600
    issuer: str | None = None
    forged: bool = False

    def mint(self, store: ThrowawayStore, directory: Path) -> Path:
        keys, out = store.issuer_keys, directory / "token"
        if self.forged:
            keys = directory / "forger"
            lane_issuer("key", str(keys))
        lane_issuer("mint", str(keys), self.issuer or store.issuer, self.subject, self.audience, str(self.ttl_seconds), str(out))
        return out


def _answer(store: ThrowawayStore, token: Path) -> str:
    """`issued`, or the refusal's status, code and message."""
    asked = datetime.now(UTC)
    try:
        session = exchange(web_identity(store, token), session_name="lane", duration_seconds=LIFETIME_SECONDS)
    except ClientError as refused:
        error = refused.response["Error"]
        return f"{refused.response['ResponseMetadata']['HTTPStatusCode']} {error['Code']}: {error['Message']}"
    lifetime = (session.expiration - asked).total_seconds()
    return "issued" if abs(lifetime - LIFETIME_SECONDS) < 60 else f"issued for {lifetime:.0f}s"


@pytest.mark.parametrize(
    ("token", "answer"),
    [
        pytest.param(_Token(), "issued", id="the-catalogs-own"),
        pytest.param(_Token(subject="system:serviceaccount:default:another"), "400 InvalidRequest: OIDC policy mapping .*", id="another-account"),
        pytest.param(_Token(subject="system:serviceaccount:other:sjobod-sa-catalog"), "400 InvalidRequest: OIDC policy mapping .*", id="another-namespace"),
        pytest.param(_Token(audience="sjobod-openfga"), "403 AccessDenied: .*audience.*", id="another-audience"),
        pytest.param(_Token(ttl_seconds=-120), "403 AccessDenied: .*Expired.*", id="expired"),
        pytest.param(_Token(forged=True), "403 AccessDenied: .*Signature.*", id="signed-by-another-key"),
        pytest.param(_Token(issuer="https://issuer.example"), "403 AccessDenied: .*issuer.*", id="another-issuer"),
    ],
)
def test_a_token_is_exchanged_only_when_every_claim_is_the_catalogs(rustfs_store: ThrowawayStore, tmp_path: Path, token: _Token, answer: str) -> None:
    """Each refusal is matched by its message, since a token refused for another reason would prove nothing."""
    admin(rustfs_store).put("add-canned-policy", {"name": CATALOG_SUBJECT}, canned_policy("catalog").encode())

    answered = _answer(rustfs_store, token.mint(rustfs_store, tmp_path))

    assert re.fullmatch(answer, answered), answered


def test_a_session_policy_grants_nothing_past_the_policy_the_token_names(rustfs_store: ThrowawayStore, tmp_path: Path) -> None:
    """The catalog narrows each vend by a session policy, which must never reach further than the catalog itself."""
    suffix = uuid.uuid4().hex[:8]
    subject, own, other = f"system:serviceaccount:default:narrow-{suffix}", f"own-{suffix}", f"other-{suffix}"
    root = s3_client(rustfs_store, rustfs_store.root_access_key, rustfs_store.root_secret())
    for bucket in (own, other):
        root.create_bucket(Bucket=bucket)
        root.put_object(Bucket=bucket, Key="x", Body=b"x")

    def reads(*buckets: str) -> str:
        statement = {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": [f"arn:aws:s3:::{bucket}/*" for bucket in buckets]}
        return json.dumps({"Version": "2012-10-17", "Statement": [statement]})

    admin(rustfs_store).put("add-canned-policy", {"name": subject}, reads(own).encode())
    token = _Token(subject=subject).mint(rustfs_store, tmp_path)
    issued = exchange(web_identity(rustfs_store, token), session_name="lane", duration_seconds=LIFETIME_SECONDS, policy=reads(own, other))
    session = session_client(rustfs_store.endpoint, key_pair=issued.key_pair)

    assert session.get_object(Bucket=own, Key="x")["Body"].read() == b"x"
    with pytest.raises(ClientError) as refused:
        session.get_object(Bucket=other, Key="x")
    assert refused.value.response["Error"]["Code"] == "AccessDenied"

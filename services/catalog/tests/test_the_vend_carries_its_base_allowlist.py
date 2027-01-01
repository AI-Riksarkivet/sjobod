"""What a vendor asks the store's token exchange for: a policy without a foreign base, and a session of the asked length."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from catalog.core.vending import WebIdentityVendor
from lakehouse.storage.credential import S3KeyPair
from lakehouse.storage.store_session import IssuedSession, WebIdentity


TABLE = "s3://lakehouse/acme-wh/mine$t"
FOREIGN = "s3://data-bases/acme"
#: One table's own directory beneath the base, as a create registers it.
TABLE_DIRECTORY = f"{FOREIGN}/t-1"

IDENTITY = WebIdentity(token_file=Path("projected-token"), endpoint=None, region="us-east-1", role_arn="arn:aws:iam::000000000000:role/lance-vend")


def _capturing_exchange(sink: dict[str, Any]):
    def _exchange(_identity: WebIdentity, *, session_name: str, duration_seconds: int, policy: str | None = None) -> IssuedSession:
        sink["policy"] = json.loads(str(policy))
        sink["duration_seconds"] = duration_seconds
        return IssuedSession(
            key_pair=S3KeyPair(access_key_id="AK", secret_access_key=SecretStr("SK"), session_token=SecretStr("ST")),
            expiration=datetime(2030, 1, 1, tzinfo=UTC),
        )

    return _exchange


def _base_resources(policy: dict[str, Any]) -> list[str]:
    statements = policy["Statement"]
    assert isinstance(statements, list)
    return [str(s.get("Resource")) for s in statements if isinstance(s, dict) and str(s.get("Sid", "")).startswith("BaseObjects")]


def test_a_vendor_with_no_allowlist_drops_the_same_base() -> None:
    sink: dict[str, Any] = {}
    vendor = WebIdentityVendor(identity=IDENTITY, exchange=_capturing_exchange(sink))

    vendor.vend(table_location=TABLE, tier="read", session_name="reader", bases=(TABLE_DIRECTORY,))

    assert _base_resources(sink["policy"]) == [], "an unsanctioned foreign base must not be granted"


@pytest.mark.parametrize(
    ("seconds", "lasts"),
    [pytest.param(None, 3600, id="the vendor's own length"), pytest.param(900, 900, id="the length the vend names")],
)
def test_a_session_lasts_what_its_vend_names(seconds: int | None, lasts: int) -> None:
    sink: dict[str, Any] = {}
    vendor = WebIdentityVendor(identity=IDENTITY, exchange=_capturing_exchange(sink), ttl_seconds=3600)

    vendor.vend(table_location=TABLE, tier="read", session_name="reader", seconds=seconds)

    assert sink["duration_seconds"] == lasts

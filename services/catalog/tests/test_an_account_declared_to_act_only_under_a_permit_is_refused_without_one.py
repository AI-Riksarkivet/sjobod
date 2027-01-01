"""An account the estate's declaration names under `permit_only` is refused every door while it presents no permit.

The refusal is the account's and never a grant's, so it holds whatever the account was granted. It is made before the
request's body is read, and the catalog reads the declaration afresh, so a change to it holds at the next request.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE
from tests.governed_catalog import GovernedCatalog


TABLE = "lance_catalog$sales$orders"
#: Two clients of the identity provider that hold the same grants. The declaration names the first.
AGENT, PIPELINE = "agent", "pipeline"
#: A body no door can read, so an answer other than 400 was given before the body was.
UNREADABLE_BODY = b"{"
DOORS = {
    "read": ("POST", f"/v1/table/{TABLE}/describe", UNREADABLE_BODY, "application/json"),
    "list": ("GET", "/v1/namespace/lance_catalog$sales/table/list", None, None),
    "write": ("POST", f"/v1/table/{TABLE}/insert", UNREADABLE_BODY, ARROW_STREAM_MEDIA_TYPE),
}


@pytest.fixture
def declaration(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The estate's declaration as the chart mounts it, naming nobody yet."""
    mounted = tmp_path_factory.mktemp("declaration") / "declaration.json"
    mounted.write_text(json.dumps({"permit_only": []}))
    monkeypatch.setenv("LANCE_DECLARATION_FILE", str(mounted))
    return mounted


@pytest.fixture
def estate(declaration: Path, governed_catalog: GovernedCatalog) -> GovernedCatalog:
    """A table `alice` made, in an estate whose two clients own everything beneath its warehouse."""
    governed_catalog.store.write(
        (governed_catalog.person("alice"), "owner", governed_catalog.ESTATE),
        *((f"user:dex-client~{client}", "owner", governed_catalog.ESTATE) for client in (AGENT, PIPELINE)),
    )
    governed_catalog.ok("/v1/namespace/lance_catalog$sales/create", "alice", json={})
    governed_catalog.create_table("alice", TABLE)
    return governed_catalog


def _ask(estate: GovernedCatalog, dex_issuer: Any, client: str, door: str) -> Any:  # noqa: ANN401 — the root conftest's DexIssuer, and an httpx Response
    method, path, content, media_type = DOORS[door]
    headers = {"Authorization": f"Bearer {dex_issuer.mint_client(client, audience='lance-catalog')}"}
    return estate.client.request(method, path, content=content, headers=headers | ({"Content-Type": media_type} if media_type else {}))


def test_a_declared_account_with_every_grant_is_refused_alike_at_every_door_and_another_is_not(
    estate: GovernedCatalog,
    declaration: Path,
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
) -> None:
    """The catalog was already serving when the declaration came to name the account."""
    before = {door: _ask(estate, dex_issuer, AGENT, door).status_code for door in DOORS}

    declaration.write_text(json.dumps({"permit_only": [f"dex-client~{AGENT}"]}))
    refused = {door: _ask(estate, dex_issuer, AGENT, door) for door in DOORS}
    other = {door: _ask(estate, dex_issuer, PIPELINE, door).status_code for door in DOORS}

    assert before == other == {"read": 400, "list": 200, "write": 400}
    assert {(answer.status_code, answer.json()["code"], answer.json()["detail"]) for answer in refused.values()} == {
        (403, 15, "this account acts only under a permit, and this request presents none that stands for it")
    }


@pytest.mark.parametrize(
    "written",
    [
        pytest.param(b'{"permit_only": ["dex~alice"]}', id="a-person"),
        pytest.param(b'{"permit_only": ["kubernetes~system:serviceaccount:jobs"]}', id="a-service-account-without-its-namespace"),
        pytest.param(b'{"permit_only": ["dex-client~pipeline "]}', id="a-client-and-a-space"),
        pytest.param(b'{"permit_only": ["dex-client~\xe4"]}', id="not-utf-8"),
    ],
)
def test_no_machine_account_is_admitted_on_a_declaration_that_cannot_be_read(
    estate: GovernedCatalog,
    declaration: Path,
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    written: bytes,
) -> None:
    """Nobody can then tell which accounts act only under a permit. People are never such an account."""
    declaration.write_bytes(written)

    machines = {client: _ask(estate, dex_issuer, client, "list").status_code for client in (AGENT, PIPELINE)}

    assert machines == {AGENT: 503, PIPELINE: 503}
    assert estate.ok(f"/v1/table/{TABLE}/count_rows", "alice", json={}) == 2

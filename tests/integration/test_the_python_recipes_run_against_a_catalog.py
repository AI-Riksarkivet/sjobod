"""The two pages a client of the catalog copies its code from, run as published against a served catalog: the recipes for a
pipeline writer (`docs/getting-started/python.md`) and the guide for an AI assistant (`skills/sjobod/SKILL.md`)."""

import json
import re
import uuid
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import lance
import lance_namespace
import pyarrow as pa
import pytest
import urllib3
from lance_namespace import (
    CreateNamespaceRequest,
    DescribeNamespaceRequest,
    DescribeTableRequest,
    InsertIntoTableRequest,
    ListTablesRequest,
    PermissionDeniedError,
    UnauthenticatedError,
)

from lakehouse.arrow_ipc import encode_arrow_stream
from tests.governed_catalog import GovernedCatalog, governed_app
from tests.integration.live_catalog import catalog_bus
from tests.live_server import serve


_WAREHOUSE = GovernedCatalog.ESTATE.removeprefix("warehouse:")


@pytest.fixture
def sign_in(
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., str]:
    """Put a person's token in the file the pages read, and return it."""
    token_file = tmp_path / "token"
    monkeypatch.setenv("SJOBOD_TOKEN_FILE", str(token_file))

    def signed_in(person: str = "alice", **claims: object) -> str:
        token = dex_issuer.mint(person, connector=GovernedCatalog.CONNECTOR, audience="lance-catalog", claims=claims)
        token_file.write_text(token)
        return token

    return signed_in


@pytest.fixture
def catalog_url(
    openfga_store: Any,  # noqa: ANN401 — the root conftest's OpenFgaStore
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[str]:
    """Serve the governed catalog where the pages look for it, with a bus, because it keeps the provenance of a commit it announces."""
    catalog_bus(monkeypatch)
    with governed_app(openfga_store, dex_issuer, tmp_path / "root", monkeypatch) as app, serve(app) as url:
        monkeypatch.setenv("SJOBOD_CATALOG_URL", url)
        monkeypatch.setenv("SJOBOD_WAREHOUSE", _WAREHOUSE)
        yield url


def _run_as_published(page: str) -> dict[str, Any]:
    """What `page`'s blocks leave, each run on what the ones before it left, as a reader pasting them into one session has it."""
    path = Path(__file__).parents[2] / page
    names: dict[str, Any] = {"__name__": "recipes"}
    for block in re.findall(r"^```python\n(.*?)^```$", path.read_text(), re.DOTALL | re.MULTILINE):
        exec(compile(block, str(path), "exec"), names)  # noqa: S102 — the repository's own page
    return names


@pytest.mark.usefixtures("catalog_url")
def test_the_python_recipes_run_as_published(
    openfga_store: Any,  # noqa: ANN401 — the root conftest's OpenFgaStore
    sign_in: Callable[..., str],
) -> None:
    openfga_store.write((f"user:{GovernedCatalog.IDP}~alice", "writer", GovernedCatalog.ESTATE))
    sign_in()

    page = _run_as_published("docs/getting-started/python.md")

    catalog, orders, totals = page["catalog"], page["ORDERS"], page["TOTALS"]
    assert page["rows"].to_pylist() == page["amounts"].to_pylist() == [{"id": 1, "amount": 10}, {"id": 2, "amount": 20}]

    table = lance.dataset(namespace_client=catalog, table_id=totals)
    transactions = [table.read_transaction(version["version"]) for version in table.versions()]
    runs = [transaction.transaction_properties or {} for transaction in transactions if transaction is not None]
    assert [(run["sjobod.job"], json.loads(run["sjobod.inputs"])) for run in runs] == [("daily-totals", [{"table": orders, "version": 1}])] * 3
    assert (page["inserted"].version, page["resent"].version, page["version"]) == (2, 2, 3)

    # The answer to a commit that landed was lost, and the writer sends it again.
    assert page["commit_once"](page["staged"], totals) == 3
    refused = replace(
        lance.fragment.write_fragments(pa.table({"day": [4], "total": [1]}), table, mode="append", return_transaction=True),
        transaction_properties={
            **page["run"],
            "sjobod.run_id": str(uuid.uuid4()),
            "sjobod.inputs": json.dumps([{"table": [*orders[:2], "absent"], "version": 1}]),
        },
    )
    with pytest.raises(OSError, match="may or may not have been applied"):
        page["commit_once"](refused, totals)
    assert sorted(lance.dataset(namespace_client=catalog, table_id=totals).to_table()["day"].to_pylist()) == [1, 2, 3]

    sign_in(exp=1)
    with pytest.raises(UnauthenticatedError):
        catalog.describe_table(DescribeTableRequest(id=orders))
    sign_in()
    gathered = lance.dataset(namespace_client=catalog, table_id=orders)
    assert (gathered.version, sorted(gathered.to_table()["id"].to_pylist())) == (2, [1, 2, 3, 4]), "the workers' rows are one version"


def test_the_assistants_guide_runs_as_published(  # noqa: PLR0913 — the root conftest's fixtures
    openfga_store: Any,  # noqa: ANN401 — the root conftest's OpenFgaStore
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    sign_in: Callable[..., str],
    catalog_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guide starts from a table its reader made. Another person's table of the same name stays out of every answer.

    Under a permit its requests reach what the permit covers, and not the table the account was granted beside it.
    """
    create = partial(lance.write_dataset, data_storage_version="2.2", enable_stable_row_ids=True)
    for person, namespace in (("bob", "hr"), ("alice", "sales")):
        openfga_store.write((f"user:{GovernedCatalog.IDP}~{person}", "creator", GovernedCatalog.ESTATE))
        client = lance_namespace.connect("rest", {"uri": catalog_url, "headers.Authorization": f"Bearer {sign_in(person)}"})
        client.create_namespace(CreateNamespaceRequest(id=[_WAREHOUSE, namespace]))
        rows = pa.table({"id": [1, 2, 3], "amount": [10, 20, 30]})
        create(rows, namespace_client=client, table_id=[_WAREHOUSE, namespace, "orders"], mode="create")

    page = _run_as_published("skills/sjobod/SKILL.md")

    orders, totals = f"{_WAREHOUSE}$sales$orders", f"{_WAREHOUSE}$sales$totals"
    assert page["found"] == page["find_tables"](orders) == [orders]
    assert page["sample"].to_pylist() == [{"id": 2, "amount": 20}, {"id": 3, "amount": 30}]
    assert page["totals"].to_table().to_pylist() == [{"day": 1, "total": 30}, {"day": 2, "total": 45}]
    last_write = page["last_write"]
    assert (last_write["version"], last_write["job"], last_write["run_id"]) == (2, "daily-totals", page["run"]["sjobod.run_id"])
    assert [(read["name"], read["version"]) for read in last_write["inputs"]] == [(orders, 1)]
    assert [table["name"] for table in page["made_from"]["tables"]] == [orders]
    assert page["written"] == 2
    assert page["landed_as"](page["new_run"]("daily-totals", {}), page["TOTALS"]) is None

    # A create that is refused takes the name, so the corrected one appends.
    monthly, month = [*page["TOTALS"][:-1], "monthly"], pa.table({"month": [1], "total": [75]})
    refused = page["new_run"]("monthly-totals", {(*page["ORDERS"][:-1], "absent"): 1})
    with pytest.raises(OSError, match="may or may not have been applied"):
        create(month, namespace_client=page["catalog"], table_id=monthly, mode="create", transaction_properties=refused)
    assert page["landed_as"](refused, monthly) is None
    corrected = page["new_run"]("monthly-totals", {tuple(page["ORDERS"]): 1})
    create(month, namespace_client=page["catalog"], table_id=monthly, mode="append", transaction_properties=corrected)
    assert page["landed_as"](corrected, monthly) == 1

    monkeypatch.setattr("catalog.api.pagination.MAX_LIST_LIMIT", 1)
    assert page["find_tables"]("sales$") == ["$".join(monthly), orders, totals]

    with pytest.raises(RuntimeError) as hidden:
        page["ask"](f"table/{_WAREHOUSE}$hr$orders/provenance")
    status, _, answer = str(hidden.value).partition(": ")
    assert (status, json.loads(answer)["detail"]) == ("404", f"table '{_WAREHOUSE}$hr$orders' not found")

    namespace = page["catalog"].describe_namespace(DescribeNamespaceRequest(id=[_WAREHOUSE, "sales"])).properties["sjobod.uuid"]
    openfga_store.write((f"user:{GovernedCatalog.IDP}-client~agent", "writer", f"namespace:{namespace}"))
    asked = {
        "account": f"{GovernedCatalog.IDP}-client~agent",
        "objects": [{"kind": "table", "id": orders, "rung": "writer"}],
        "ends_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }
    permit = urllib3.request("POST", f"{catalog_url}/management/v1/permits", json=asked, headers=page["headers"]()).json()["id"]
    (tmp_path / "token").write_text(dex_issuer.mint_client("agent", audience="lance-catalog"))
    assert page["ask"]("tables", q="sales$"), "precondition: without the permit the account finds tables"

    monkeypatch.setenv("SJOBOD_PERMIT", permit)
    catalog = page["catalog"]
    assert catalog.list_all_tables(ListTablesRequest()).tables == [orders]
    run = {"run-id": str(uuid.uuid4()), "job-namespace": "sales-pipeline", "job": "late-orders"}
    context = {f"header.x-sjobod-{name}": value for name, value in run.items()}
    row = encode_arrow_stream(pa.table({"id": [4], "amount": [40]}))
    assert catalog.insert_into_table(InsertIntoTableRequest(id=page["ORDERS"], mode="append", context=context), row).version == 2
    table = lance.dataset(namespace_client=catalog, table_id=page["ORDERS"])
    assert table.to_table()["id"].to_pylist() == [1, 2, 3, 4]
    transaction = table.read_transaction(2)
    stamped = (transaction.transaction_properties or {}) if transaction is not None else {}
    assert (stamped["sjobod.permit"], stamped["sjobod.run_id"]) == (permit, run["run-id"])
    with pytest.raises(PermissionDeniedError, match="can_get_metadata required"):
        catalog.describe_table(DescribeTableRequest(id=page["TOTALS"]))
    with pytest.raises(RuntimeError, match="403: .*this door takes no request that presents a permit"):
        page["find_tables"]("sales$")

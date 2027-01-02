"""A machine account presents a permit, and may do what the permit, its own grants and the person's grants all allow.

`carol` and two machine accounts read the namespace `sales`. The estate's declaration names the first account, which acts only
under a permit. The second may present one too.
"""

import json
import logging
import uuid
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import lance
import psycopg
import pyarrow as pa
import pytest
import router_walk
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from lance_namespace import RegisterTableRequest, connect
from openfga_sdk import OpenFgaClient
from openfga_sdk.exceptions import ApiException
from starlette.routing import Route

from catalog.api import commit_reconcile, table_credentials
from catalog.api.dependencies import get_vendor
from catalog.api.permit_gate import OPEN_DOORS
from catalog.api.table_credentials import store_address
from catalog.api.ticks import Tick
from catalog.core.config import get_settings
from catalog.services.owed_publisher import Delivery, OwedPublisher
from catalog.services.table_claims import DoorTable
from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream
from lakehouse.governed.audit import AUDIT_LOGGER
from tests.app_state import app_of
from tests.control_emitter_double import ControlEmitterDouble
from tests.database_statements import statements_naming
from tests.governed_catalog import ROWS, GovernedCatalog, governed_catalog_app
from tests.integration.live_catalog import CatalogBus, catalog_bus
from tests.postgres_server import PostgresDatabase
from tests.seeding import put_warehouse
from tests.traces import traceparent_named
from tests.vendor_double import RecordingVendor


PERMITS = "/management/v1/permits"
DECLARED, UNDECLARED = "agent", "pipeline"
SALES, ORDERS, RETURNS = "lance_catalog$sales", "lance_catalog$sales$orders", "lance_catalog$sales$returns"
HEADER = "x-lance-permit"
#: A body no door can read, so an answer other than 400 was given before the body was.
UNREADABLE_BODY = b"{"
CLOSED = "this door takes no request that presents a permit"
REFUSED = "the permit this request presents does not stand for this account"


class Estate:
    """The governed catalog, and the requests of its machine accounts."""

    def __init__(self, catalog: GovernedCatalog, dex_issuer: Any) -> None:  # noqa: ANN401 — the root conftest's DexIssuer
        self.catalog = catalog
        self._dex = dex_issuer
        namespace = f"namespace:{catalog.uuid('namespace', SALES, 'root')}"
        #: The grant each of the three holds, by who holds it.
        self.reads = {name: (f"user:{subject}", "reader", namespace) for name, subject in (("carol", "dex~carol"), *((c, self.account(c)) for c in _CLIENTS))}

    @staticmethod
    def account(client: str) -> str:
        return f"dex-client~{client}"

    def let_write(self) -> None:
        """Let all three write to the tables of `sales`, beside reading them."""
        self.catalog.store.write(*((user, "writer", namespace) for user, _, namespace in self.reads.values()))

    def permit(self, client: str, name: str = ORDERS, *, kind: str = "table", rung: str = "describer", minutes: int = 60) -> str:
        """The id of a permit carol gives `client`'s account."""
        asked = {
            "account": self.account(client),
            "objects": [{"kind": kind, "id": name, "rung": rung}],
            "ends_at": (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat(),
        }
        return str(self.catalog.ok(PERMITS, "carol", json=asked)["id"])

    def bearer(self, client: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._dex.mint_client(client, audience='lance-catalog')}"}

    def _headers(self, client: str, permit: str | None) -> dict[str, str]:
        """Every request sends the same trace, so that whole bodies can be compared."""
        return self.bearer(client) | traceparent_named("permit") | ({HEADER: permit} if permit is not None else {})

    def ask(self, client: str, path: str, permit: str | None, **body: object) -> Any:  # noqa: ANN401 — an httpx Response
        """POST `path` as `client` under `permit`: two rows to a door that writes them, and `body` to any other."""
        if path in _WRITES:
            return self.write(client, path, permit)
        return self.catalog.client.post(path, json=body, headers=self._headers(client, permit))

    def write(  # noqa: PLR0913 — the request
        self, client: str, path: str, permit: str | None, *, rows: bytes | Iterator[bytes] = ROWS, headers: Mapping[str, str] | None = None
    ) -> Any:  # noqa: ANN401 — an httpx Response
        """POST `rows` to `path` as `client` under `permit`."""
        arrow = {"Content-Type": ARROW_STREAM_MEDIA_TYPE}
        return self.catalog.client.post(path, content=rows, headers=self._headers(client, permit) | arrow | dict(headers or {}))

    def versions(self) -> list[int]:
        """Every version of `orders`, oldest first."""
        return sorted(entry["version"] for entry in self.catalog.ok(f"{_ORDERS_DOOR}/version/list", "root", json={})["versions"])

    def look(self, client: str, path: str, permit: str | None, **query: str | int) -> Any:  # noqa: ANN401 — an httpx Response
        """GET `path` as `client` under `permit`."""
        return self.catalog.client.get(path, params=query, headers=self._headers(client, permit))

    def listed(self, client: str, path: str, permit: str | None) -> list[str] | int:
        """Every name the listing at `path` answers, or the status it refuses with."""
        answer = self.look(client, path, permit)
        if answer.status_code != 200:
            return answer.status_code
        body = answer.json()
        assert body.get("page_token") is None
        return body["tables"] if "tables" in body else body["namespaces"]


_CLIENTS = (DECLARED, UNDECLARED)


@pytest.fixture
def declaration(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    mounted = tmp_path_factory.mktemp("declaration") / "declaration.json"
    mounted.write_text(json.dumps({"permit_only": [Estate.account(DECLARED)]}))
    monkeypatch.setenv("LANCE_DECLARATION_FILE", str(mounted))


@pytest.fixture
def estate(
    declaration: None,
    administered: tuple[GovernedCatalog, ControlEmitterDouble],
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    caplog: pytest.LogCaptureFixture,
) -> Estate:
    catalog, _ = administered
    catalog.store.write((catalog.person("root"), "owner", catalog.ESTATE))
    catalog.ok(f"/v1/namespace/{SALES}/create", "root", json={})
    for table in (ORDERS, RETURNS):
        catalog.create_table("root", table)
    estate = Estate(catalog, dex_issuer)
    catalog.store.write(*estate.reads.values())
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    return estate


@pytest.fixture
def asked_of_openfga(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The name of every request the catalog's client sends OpenFGA to decide something."""
    sent: list[str] = []
    for name in ("check", "batch_check", "list_objects"):
        monkeypatch.setattr(OpenFgaClient, name, _counting(getattr(OpenFgaClient, name), name, sent))
    return sent


def _counting(asked: Callable[..., Any], name: str, sent: list[str]) -> Callable[..., Any]:
    async def counting(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the SDK call's own arguments
        sent.append(name)
        return await asked(*args, **kwargs)

    return counting


def _audited(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    """Every audit record, in order."""
    return [r.__dict__ for r in caplog.records if r.name == AUDIT_LOGGER]


def _trail(caplog: pytest.LogCaptureFixture, *fields: str) -> list[tuple[object, ...]]:
    """The named `audit.*` fields of every authorization verdict, in order."""
    verdicts = [record for record in _audited(caplog) if record["audit.action"] == "authz"]
    return [tuple(verdict.get(f"audit.{field}") for field in fields) for verdict in verdicts]


def _doors(client: TestClient) -> Iterator[tuple[str, str]]:
    """Every method and path template the app serves, whatever kind of route serves it."""
    for context in iter_route_contexts(app_of(client).routes):
        route = context.original_route
        assert isinstance(route, Route), f"{route} is no plain route: it must be walked too"
        for method in route.methods or ():
            yield method, context.path or route.path


def test_every_door_but_the_open_ones_refuses_a_request_that_presents_a_permit(estate: Estate) -> None:
    """A door added later is closed until the table of open doors names it."""
    client = estate.catalog.client
    headers = estate.bearer(UNDECLARED) | {HEADER: estate.permit(UNDECLARED, SALES, kind="namespace", rung="reader"), "Content-Type": "application/json"}
    admitted: set[str] = set()
    with statements_naming("sjobod.permit") as read:
        for method, template in _doors(client):
            before = len(read)
            answer = client.request(method, router_walk.PARAM.sub(ORDERS.replace("$", "%24"), template), content=UNREADABLE_BODY, headers=headers)
            closed = answer.status_code == 403 and (method == "HEAD" or answer.json()["detail"] == CLOSED)
            if not closed:
                admitted.add(f"{method} {template}")
            else:
                assert len(read) == before, f"{method} {template} read the permit before refusing it"

    #: The probes and the documentation, which know no caller and answer everybody alike.
    know_no_caller = {f"GET {path}" for path in ("/livez", "/readyz", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc")}
    know_no_caller |= {f"HEAD {path}" for path in ("/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc")}
    assert admitted - know_no_caller == OPEN_DOORS
    unserved = {client.request(method, f"/v1/table/{ORDERS}/describe", headers=headers).status_code for method in ("HEAD", "OPTIONS", "GET")}
    assert unserved == {405}


def test_the_document_names_the_header_at_the_open_doors_alone(estate: Estate) -> None:
    paths = app_of(estate.catalog.client).openapi()["paths"]

    naming = {
        f"{method.upper()} {path}"
        for path, operations in paths.items()
        for method, operation in operations.items()
        if any(p["in"] == "header" and p["name"] == HEADER for p in operation.get("parameters", []))
    }

    assert naming == OPEN_DOORS


_ORDERS_DOOR, _SALES_DOOR = f"/v1/table/{ORDERS}", f"/v1/namespace/{SALES}"
#: The doors of a table that answer no row's value, and those that do, each with a body it takes.
_METADATA: dict[str, dict[str, object]] = {
    f"{_ORDERS_DOOR}/describe": {},
    f"{_ORDERS_DOOR}/exists": {},
    f"{_ORDERS_DOOR}/version/list": {},
    f"{_ORDERS_DOOR}/version/describe": {"version": 1},
    f"/management{_ORDERS_DOOR}/access/my-permissions": {},
}
_ONE_ROW: dict[str, object] = {"k": 1, "vector": {"single_vector": []}}
_ROWS: dict[str, dict[str, object]] = {
    f"{_ORDERS_DOOR}/count_rows": {"branch": "trial"},
    f"{_ORDERS_DOOR}/query": {**_ONE_ROW, "version": 1},
    f"{_ORDERS_DOOR}/explain_plan": {"query": _ONE_ROW},
    f"{_ORDERS_DOOR}/analyze_plan": _ONE_ROW,
}
_INSERT, _MERGE = f"{_ORDERS_DOOR}/insert", f"{_ORDERS_DOOR}/merge_insert?on=id&when_matched_update_all=true&when_not_matched_insert_all=true"
_WRITES: dict[str, dict[str, object]] = {_INSERT: {}, _MERGE: {}}
_OF_A_NAMESPACE: dict[str, dict[str, object]] = {
    f"{_SALES_DOOR}/describe": {},
    f"{_SALES_DOOR}/exists": {},
    f"/management{_SALES_DOOR}/access/my-permissions": {},
}


@pytest.mark.parametrize(
    ("client", "kind", "rung", "doors"),
    [
        pytest.param(DECLARED, "table", "describer", _METADATA, id="a-table"),
        pytest.param(UNDECLARED, "namespace", "describer", _METADATA, id="a-table-beneath-a-namespace"),
        pytest.param(DECLARED, "namespace", "describer", _OF_A_NAMESPACE, id="a-namespace"),
        pytest.param(DECLARED, "table", "reader", _ROWS, id="a-tables-rows"),
        pytest.param(UNDECLARED, "namespace", "reader", _ROWS, id="the-rows-of-a-table-beneath-a-namespace"),
        pytest.param(DECLARED, "table", "writer", _WRITES, id="a-write-to-a-table"),
        pytest.param(UNDECLARED, "namespace", "writer", _WRITES, id="a-write-to-a-table-beneath-a-namespace"),
    ],
)
@pytest.mark.parametrize("missing", ["person", "account", "permit"])
def test_an_account_is_answered_only_what_its_permit_its_grants_and_the_persons_all_reach(  # noqa: PLR0913 — the case and the trail
    estate: Estate, caplog: pytest.LogCaptureFixture, client: str, kind: str, rung: str, doors: dict[str, dict[str, object]], missing: str
) -> None:
    """Where a door answers or writes rows, the one that lacks something lacks that alone: it is shown the table."""
    if doors is _WRITES:
        estate.let_write()
    on = ORDERS if kind == "table" else SALES
    permit = estate.permit(client, on, kind=kind, rung=rung)
    lesser = estate.permit(client, RETURNS) if rung == "describer" else estate.permit(client, on, kind=kind)
    estate.catalog.ok(f"{_ORDERS_DOOR}/branches/create", "root", json={"name": "trial"})
    record = ("outcome", "subject", "person", "permit", "reason")
    caplog.clear()
    answered = [estate.ask(client, door, permit, **body) for door, body in doors.items()]
    assert [answer.status_code for answer in answered] == [200] * len(doors), [answer.text for answer in answered if answer.status_code != 200]
    assert set(_trail(caplog, *record)) == {("allow", estate.account(client), "dex~carol", permit, None)}

    if missing == "permit":
        permit = lesser
    else:
        user, _, held_on = read = estate.reads["carol" if missing == "person" else client]
        estate.catalog.store.delete((user, "writer", held_on) if rung == "writer" else read)
        if rung == "reader":
            estate.catalog.store.write((user, "describer", held_on))
    written = estate.versions()
    caplog.clear()
    refused = [estate.ask(client, door, permit, **body) for door, body in doors.items()]

    relation = {"describer": "can_get_metadata", "reader": "can_read_data", "writer": "can_write_data"}[rung]
    label = f"namespace:{SALES}" if doors is _OF_A_NAMESPACE else f"table:{ORDERS}"
    assert {(answer.status_code, answer.json()["detail"]) for answer in refused} == {(403, f"{relation} required on {label}")}
    lack = {"person": "person_lacks_it", "account": "account_lacks_it", "permit": "outside_the_permit"}[missing]
    assert _trail(caplog, *record) == [("deny", estate.account(client), "dex~carol", permit, lack)] * len(doors)
    assert estate.versions() == written


_RUN = {"x-sjobod-run-id": "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a07", "x-sjobod-job-namespace": "pipelines", "x-sjobod-job": "nightly"}


def _reading(table: str) -> dict[str, str]:
    """The headers of a write that names a run which read `table`."""
    return _RUN | {"x-sjobod-inputs": json.dumps([{"table": table.split("$"), "version": 1}])}


@pytest.mark.parametrize("missing", ["person", "account", "permit"])
def test_an_input_one_of_the_three_may_not_read_is_asked_and_answered_as_one_that_is_not_there(
    estate: Estate, asked_of_openfga: list[str], missing: str
) -> None:
    """All three may write to `orders` whatever becomes of the input, and what they hold on the input is held on it alone."""
    orders, returns = (f"table:{estate.catalog.uuid('table', table, 'root')}" for table in (ORDERS, RETURNS))
    holders = {who: estate.reads[who][0] for who in ("carol", UNDECLARED)}
    of_the_namespace = (holders["carol"], "writer", estate.reads["carol"][2])
    estate.catalog.store.write(of_the_namespace)
    permit = estate.permit(UNDECLARED, SALES, kind="namespace", rung="writer")
    estate.catalog.store.delete(of_the_namespace, *(estate.reads[who] for who in holders))
    estate.catalog.store.write(*((user, "writer", orders) for user in holders.values()), *((user, "reader", returns) for user in holders.values()))
    assert [estate.write(UNDECLARED, door, permit, headers=_reading(RETURNS)).status_code for door in _WRITES] == [200, 200]

    if missing == "permit":
        permit = estate.permit(UNDECLARED, rung="writer")
    else:
        estate.catalog.store.delete((holders["carol" if missing == "person" else UNDECLARED], "reader", returns))
    written = estate.versions()

    def told(door: str, table: str) -> tuple[int, str, list[str]]:
        asked_of_openfga.clear()
        answer = estate.write(UNDECLARED, door, permit, headers=_reading(table))
        return answer.status_code, answer.text.replace(table.rpartition("$")[2], "<name>"), list(asked_of_openfga)

    for door in _WRITES:
        hidden = told(door, RETURNS)
        assert hidden[0] == 400
        assert told(door, f"{SALES}$nothing") == hidden
    assert estate.versions() == written


@pytest.fixture
def bus(monkeypatch: pytest.MonkeyPatch) -> CatalogBus:
    """The bus the `estate` requested after it announces on, whose reconcile tick looks for a commit as soon as it is made."""
    monkeypatch.setenv("LANCE_COMMIT_RECONCILE_GRACE_SECONDS", "0")
    monkeypatch.setenv("LANCE_COMMIT_RECONCILE_PERIOD_SECONDS", "86400")
    return catalog_bus(monkeypatch)


def _named(answer: Mapping[str, object]) -> tuple[object, ...]:
    return tuple(answer.get(name) for name in ("author", "person", "permit"))


def _records_of(estate: Estate, bus: CatalogBus, database_url: str, version: int) -> dict[str, tuple[object, ...]]:
    """The author, the person and the permit each record of the commit at `version` of `orders` names, and each door that answers it."""
    # The estate's own warehouse is in no project, and a project's commits are found by its warehouses.
    put_warehouse(database_url, {"id": "lance_catalog", "project": "acme"})
    location = estate.catalog.ok(f"{_ORDERS_DOOR}/describe", "root", json={})["location"]
    committed = lance.dataset(location).read_transaction(version)
    assert committed is not None
    stamped = committed.transaction_properties or {}
    (event,) = [event for event in bus.events if "run" in event and event["outputs"][0]["facets"]["version"]["datasetVersion"] == str(version)]
    facets = event["run"]["facets"]

    def read(path: str, **params: int) -> Any:  # noqa: ANN401 — the door's JSON
        answer = estate.catalog.client.get(f"/management/v1/{path}", params=params, headers=estate.catalog.bearer("root"))
        assert answer.status_code == 200, answer.text
        return answer.json()

    (in_history,) = [row for row in read(f"table/{ORDERS}/history")["versions"] if row["version"] == version]
    of_orders = [commit for commit in read("projects/acme/commits")["commits"] if commit["table"] == ORDERS]
    (in_project,) = [commit for commit in of_orders if commit["version"] == version]
    return {
        "the commit": tuple(stamped.get(f"sjobod.{name}") for name in ("author", "person", "permit")),
        "the event": (facets["sjobod_author"]["sub"], facets["sjobod_lance"].get("originator"), facets["sjobod_lance"].get("permit")),
        "the provenance": _named(read(f"table/{ORDERS}/provenance", version=version)),
        "the history": _named(in_history),
        "the project's commits": _named(in_project),
    }


_RECORDS = ("the commit", "the event", "the provenance", "the history", "the project's commits")


@pytest.mark.parametrize("stopped", [pytest.param(False, id="at-once"), pytest.param(True, id="by-the-reconciler-after-a-stop")])
def test_a_write_under_a_permit_names_the_account_the_person_and_the_permit_in_every_record(  # noqa: PLR0913 — where each record is read
    bus: CatalogBus, estate: Estate, catalog_database: PostgresDatabase, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, stopped: bool
) -> None:
    """A door that stopped after its commit wrote neither the event nor the provenance, and the catalog makes both later."""
    estate.let_write()
    permit = estate.permit(DECLARED, SALES, kind="namespace", rung="writer")
    claimed = {"x-lance-originator": "dex~mallory"} | _reading(RETURNS)
    caplog.clear()

    async def nothing(self: OwedPublisher, *_: object) -> Delivery:
        return Delivery(owing=False)

    with monkeypatch.context() as stopping:
        if stopped:
            stopping.setattr(OwedPublisher, "owe", nothing)
        versions = [estate.write(DECLARED, door, permit, headers=claimed).json()["version"] for door in _WRITES]
    if stopped:
        client = estate.catalog.client
        assert client.portal is not None
        client.portal.call(commit_reconcile.tick, Tick(app_of(client), get_settings()))

    audited = {(r["audit.action"], r.get("audit.person"), r.get("audit.permit")) for r in _audited(caplog) if r["audit.action"] in _OF_A_WRITE}
    names = (estate.account(DECLARED), "dex~carol", permit)
    for version in versions:
        assert _records_of(estate, bus, catalog_database.url, version) == dict.fromkeys(_RECORDS, names)
    upstream = estate.catalog.client.get(f"/management/v1/table/{ORDERS}/upstream", headers=estate.catalog.bearer("root")).json()
    assert [_named(link["commit"]) for link in upstream["links"]] == [names]
    assert audited == {(action, "dex~carol", permit) for action in (_OF_A_WRITE if stopped else _OF_A_WRITE - {"commit_version_announced"})}


_OF_A_WRITE = frozenset({"authz", "write_judge", "commit_version_announced"})


def test_a_write_without_a_permit_names_neither_whatever_the_request_says(bus: CatalogBus, estate: Estate, catalog_database: PostgresDatabase) -> None:
    """Only the claim in `x-lance-originator` is kept, in the event alone, with no permit that would prove it."""
    estate.let_write()
    forged = {"x-lance-originator": "dex~mallory", "x-sjobod-person": "dex~carol", "x-sjobod-permit": _SOME, "sjobod.permit": _SOME}
    named = {"sjobod.person": "dex~carol", "sjobod.permit": _SOME}
    rows = encode_arrow_stream(pa.table({"id": pa.array([7], pa.int64())}).replace_schema_metadata(named))

    account = estate.account(UNDECLARED)

    versions = [estate.write(UNDECLARED, door, None, rows=rows, headers=forged).json()["version"] for door in _WRITES]

    unproven = dict.fromkeys(_RECORDS, (account, None, None)) | {"the event": (account, "dex~mallory", None)}
    assert [_records_of(estate, bus, catalog_database.url, version) for version in versions] == [unproven] * len(_WRITES)


def test_a_key_answers_only_the_permit_it_was_used_under(estate: Estate) -> None:
    estate.let_write()
    permit, another = (estate.permit(UNDECLARED, rung="writer") for _ in range(2))

    for door in _WRITES:
        key = {"Idempotency-Key": str(uuid.uuid4())}
        first = estate.versions()[-1] + 1
        written = [estate.write(UNDECLARED, door, presented, headers=key).json()["version"] for presented in (permit, another, None, permit, another, None)]

        assert written == [first, first + 1, first + 2] * 2


def test_a_permit_that_ends_while_the_body_arrives_opens_no_door(estate: Estate, catalog_database: PostgresDatabase, caplog: pytest.LogCaptureFixture) -> None:
    """A door that never reads its body answers on the permit read at the headers, a moment before."""
    estate.let_write()
    whole = (b"{", b"}")
    never_read: set[str] = set()

    for door in sorted(OPEN_DOORS):
        method, template = door.split(" ")
        kind, on = ("namespace", SALES) if "/namespace/" in template else ("table", ORDERS)
        plain = router_walk.PARAM.sub(on, template)
        path = next((write for write in _WRITES if write.partition("?")[0] == plain), plain)
        permit, written = estate.permit(UNDECLARED, on, kind=kind, rung="writer"), estate.versions()
        sent, media = ((ROWS[:8], ROWS[8:]), ARROW_STREAM_MEDIA_TYPE) if path in _WRITES else (whole, "application/json")
        ended: list[str] = []

        def arriving(body: tuple[bytes, bytes] = sent, permit: str = permit, ended: list[str] = ended) -> Iterator[bytes]:
            yield body[0]
            _run_out(catalog_database, permit)
            ended.append(permit)
            yield body[1]

        caplog.clear()
        answer = estate.catalog.client.request(method, path, content=arriving(), headers=estate.bearer(UNDECLARED) | {HEADER: permit, "Content-Type": media})

        if not ended:
            never_read.add(door)
            assert answer.status_code == 200
            continue
        assert (answer.status_code, answer.json().get("permit_state")) == (403, "expired"), door
        assert _trail(caplog, "outcome", "person", "permit", "reason") == [("deny", "dex~carol", permit, "permit_expired")], door
        assert estate.versions() == written

    lists = {"GET /v1/table", "GET /v1/namespace/{id}/list", "GET /v1/namespace/{id}/table/list", "POST /v1/table/{id}/version/list"}
    assert never_read == lists | {f"POST /management/v1/{kind}/{{id}}/access/my-permissions" for kind in ("table", "namespace")}


def test_a_permit_that_ends_while_a_write_waits_its_turn_writes_nothing(
    estate: Estate, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    estate.let_write()
    wait = DoorTable.wait_for_turn

    for door in _WRITES:
        permit, written = estate.permit(UNDECLARED, rung="writer"), estate.versions()

        def ended_meanwhile(table: DoorTable, ref: str | None, *, mine: str | None = None, permit: str = permit) -> None:
            wait(table, ref, mine=mine)
            _run_out(catalog_database, permit)

        with monkeypatch.context() as waiting:
            waiting.setattr(DoorTable, "wait_for_turn", ended_meanwhile)
            refused = estate.write(UNDECLARED, door, permit)

        assert (refused.status_code, refused.json().get("permit_state")) == (403, "expired"), door
        assert estate.versions() == written


def _run_out(database: PostgresDatabase, permit: str) -> None:
    """Move a permit two hours back, past its end."""
    with psycopg.connect(database.url, autocommit=True) as owner:
        owner.execute("UPDATE sjobod.permits SET made_at = made_at - '2 h'::interval, ends_at = ends_at - '2 h'::interval WHERE id = %s", (uuid.UUID(permit),))


_EVERY_TABLE, _WAREHOUSES = "/v1/table", "/v1/namespace/$/list"
_IN_THE_WAREHOUSE, _IN_SALES = "/v1/namespace/lance_catalog/list", f"{_SALES_DOOR}/list"
_TABLES_IN_SALES = f"{_SALES_DOOR}/table/list"


def _walked(estate: Estate, permit: str | None) -> dict[str, list[str] | int]:
    """What each listing answers the second account, from the root down."""
    return {path: estate.listed(UNDECLARED, path, permit) for path in (_WAREHOUSES, _IN_THE_WAREHOUSE, _IN_SALES, _TABLES_IN_SALES, _EVERY_TABLE)}


_NOTHING = {_WAREHOUSES: [], _IN_THE_WAREHOUSE: 403, _IN_SALES: 403, _TABLES_IN_SALES: 403, _EVERY_TABLE: []}


@pytest.mark.parametrize(
    ("kind", "on", "shown"),
    [
        pytest.param("table", ORDERS, {_IN_SALES: [], _TABLES_IN_SALES: ["orders"], _EVERY_TABLE: [ORDERS]}, id="a-table"),
        pytest.param(
            "namespace",
            SALES,
            {_IN_SALES: ["north"], _TABLES_IN_SALES: ["orders", "returns"], _EVERY_TABLE: [f"{SALES}$north$late", ORDERS, RETURNS]},
            id="a-namespace",
        ),
    ],
)
def test_a_list_starts_from_what_the_permit_covers(estate: Estate, asked_of_openfga: list[str], kind: str, on: str, shown: dict[str, list[str]]) -> None:
    """The warehouse and the namespace above a covered table are listed, as they are to a person who reads that table alone."""
    estate.catalog.ok(f"/v1/namespace/{SALES}$north/create", "root", json={})
    estate.catalog.create_table("root", f"{SALES}$north$late")
    permit = estate.permit(UNDECLARED, on, kind=kind)
    elsewhere = {_WAREHOUSES: ["lance_catalog"], _IN_THE_WAREHOUSE: ["sales"]}
    asked_of_openfga.clear()

    assert _walked(estate, permit) == elsewhere | shown
    assert set(asked_of_openfga) == {"batch_check"}, "what the account or the person sees in the whole estate was read"

    for who in ("carol", UNDECLARED):
        estate.catalog.store.delete(estate.reads[who])
        assert _walked(estate, permit) == _NOTHING, f"{who} holds nothing any more"
        only = (estate.reads[who][0], "reader", f"table:{estate.catalog.uuid('table', RETURNS, 'root')}")
        estate.catalog.store.write(only)
        beside = {_IN_SALES: [], _TABLES_IN_SALES: ["returns"], _EVERY_TABLE: [RETURNS]}
        assert _walked(estate, permit) == (elsewhere | beside if kind == "namespace" else _NOTHING), f"{who} holds one table alone"
        estate.catalog.store.delete(only)
        estate.catalog.store.write(estate.reads[who])
    estate.catalog.ok(f"/v1/table/{ORDERS}/drop", "root")
    if kind == "table":
        assert _walked(estate, permit) == _NOTHING, "the permit covers nothing any more"


@pytest.mark.parametrize(
    "path", [pytest.param(_TABLES_IN_SALES, id="tables"), pytest.param(_IN_SALES, id="namespaces"), pytest.param(_EVERY_TABLE, id="the-tables-of-the-estate")]
)
def test_a_page_token_continues_the_list_of_its_own_permit_alone(estate: Estate, path: str) -> None:
    for name in ("north", "south"):
        estate.catalog.ok(f"/v1/namespace/{SALES}${name}/create", "root", json={})
    permit, another = (estate.permit(UNDECLARED, SALES, kind="namespace") for _ in range(2))
    whole = estate.listed(UNDECLARED, path, permit)
    first = {presented: estate.look(UNDECLARED, path, presented, limit=1).json() for presented in (permit, None)}
    token, unpermitted = first[permit]["page_token"], first[None]["page_token"]

    def continued(presented: str | None, page_token: str) -> Any:  # noqa: ANN401 — an httpx Response
        return estate.look(UNDECLARED, path, presented, page_token=page_token)

    rest = continued(permit, token).json()
    names = "tables" if "tables" in rest else "namespaces"
    assert [*first[permit][names], *rest[names]] == whole
    assert [continued(*case).status_code for case in ((another, token), (None, token), (permit, unpermitted))] == [400, 400, 400]
    assert continued(None, unpermitted).status_code == 200


def test_an_account_is_told_what_its_permit_lets_it_do(estate: Estate) -> None:
    """Each action is true where all three allow it. One no permit covers is false, whatever the account and the person hold."""
    door = f"/management{_ORDERS_DOOR}/access/my-permissions"
    permit = estate.permit(UNDECLARED, rung="reader")
    obj = f"table:{estate.catalog.uuid('table', ORDERS, 'root')}"

    def told() -> set[str]:
        answer = estate.ask(UNDECLARED, door, permit).json()
        assert (answer["object"], answer["name"]) == (obj, ORDERS)
        return {relation for relation, held in answer["permissions"].items() if held}

    assert told() == {"can_get_metadata", "can_read_data", "can_vend_read"}
    estate.catalog.store.write(*((user, "owner", obj) for user, _, _ in (estate.reads["carol"], estate.reads[UNDECLARED])))
    assert told() == {"can_get_metadata", "can_read_data", "can_vend_read"}
    user, rung, namespace = estate.reads["carol"]
    estate.catalog.store.delete((user, "owner", obj), (user, rung, namespace))
    estate.catalog.store.write((user, "describer", obj))
    assert told() == {"can_get_metadata"}


def test_a_table_that_was_dropped_and_one_made_again_under_its_name_are_not_covered(estate: Estate) -> None:
    """The account and the person read the new table. Only the permit does not reach it."""
    permit = estate.permit(DECLARED, ORDERS)
    absent = estate.ask(DECLARED, f"/v1/table/{SALES}$nothing/describe", permit)

    estate.catalog.ok(f"/v1/table/{ORDERS}/drop", "root")
    dropped = estate.ask(DECLARED, f"/v1/table/{ORDERS}/describe", permit)
    estate.catalog.create_table("root", ORDERS)
    made_again = estate.ask(DECLARED, f"/v1/table/{ORDERS}/describe", permit)

    assert absent.status_code == 403
    assert (dropped.status_code, dropped.json()["code"]) == (404, 4)
    assert made_again.json() == dropped.json()
    assert estate.ask(UNDECLARED, f"/v1/table/{ORDERS}/describe", None).status_code == 200


def test_a_permit_that_does_not_stand_is_told_apart_only_to_the_account_it_names(
    estate: Estate, catalog_database: PostgresDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    door = f"/v1/table/{ORDERS}/describe"
    theirs, theirs_ended, ran_out, ended = (estate.permit(client) for client in (UNDECLARED, UNDECLARED, DECLARED, DECLARED))
    unknown = str(uuid.uuid4())
    for permit in (theirs_ended, ended):
        estate.catalog.ok(f"{PERMITS}/{permit}/end", "carol")
    _run_out(catalog_database, ran_out)
    caplog.clear()

    answers, statements = {}, {}
    for permit in (unknown, theirs, theirs_ended, ran_out, ended):
        with statements_naming("") as ran:
            answers[permit] = estate.ask(DECLARED, door, permit)
        statements[permit] = [one.statement for one in ran]

    nobodys = [answers[permit] for permit in (unknown, theirs, theirs_ended)]
    assert {(answer.status_code, answer.json()["code"], answer.json()["detail"]) for answer in nobodys} == {(403, 15, REFUSED)}
    assert len({(answer.content, tuple(sorted(answer.headers.items()))) for answer in nobodys}) == 1
    assert len({tuple(ran) for ran in statements.values()}) == 1, "one permit costs the database another statement than the next"
    own = [answers[permit].json() for permit in (ran_out, ended)]
    assert [(body["status"], body["code"], body["title"], body["permit_state"]) for body in own] == [
        (403, 15, "PermitEndedError", "expired"),
        (403, 15, "PermitEndedError", "ended"),
    ]
    assert _trail(caplog, "outcome", "subject", "person", "permit", "reason") == [
        ("deny", "dex-client~agent", None, unknown, "permit_unknown"),
        ("deny", "dex-client~agent", "dex~carol", theirs, "permit_of_another_account"),
        ("deny", "dex-client~agent", "dex~carol", theirs_ended, "permit_of_another_account"),
        ("deny", "dex-client~agent", "dex~carol", ran_out, "permit_expired"),
        ("deny", "dex-client~agent", "dex~carol", ended, "permit_ended"),
    ]


_SOME = "00000000-0000-4000-8000-000000000009"


@pytest.mark.parametrize(
    ("presented", "person", "status", "reason"),
    [
        pytest.param([_SOME, _SOME], False, 400, "permit_malformed", id="twice"),
        pytest.param([""], False, 400, "permit_malformed", id="empty"),
        pytest.param([_SOME.replace("-", "")], False, 400, "permit_malformed", id="no-uuid-as-one-is-written"),
        pytest.param([_SOME], True, 403, "permit_from_a_person", id="from-a-person"),
    ],
)
def test_a_header_that_names_no_permit_and_a_person_are_refused_before_the_body_is_read(  # noqa: PLR0913 — the case and the trail
    estate: Estate, caplog: pytest.LogCaptureFixture, presented: list[str], person: bool, status: int, reason: str
) -> None:
    bearer = estate.catalog.bearer("carol") if person else estate.bearer(UNDECLARED)
    headers = [*bearer.items(), ("Content-Type", "application/json"), *((HEADER, one) for one in presented)]
    caplog.clear()

    refused = estate.catalog.client.post(f"/v1/table/{ORDERS}/describe", content=UNREADABLE_BODY, headers=headers)

    assert refused.status_code == status
    assert _trail(caplog, "outcome", "reason") == [("deny", reason)]


def test_a_sign_in_is_recorded_with_the_permit_the_request_presents(estate: Estate, caplog: pytest.LogCaptureFixture) -> None:
    permit, door = estate.permit(DECLARED), f"/v1/table/{ORDERS}/exists"
    bearers = (estate.bearer(DECLARED), {"Authorization": "Bearer nobody's"}, {})
    caplog.clear()

    answered = [estate.catalog.client.post(door, json={}, headers=bearer | {HEADER: permit}).status_code for bearer in bearers]
    # No uuid, so the trail keeps none of it. The request before this one named a permit.
    unnamed = estate.catalog.client.post(door, json={}, headers={HEADER: "a secret"}).status_code

    assert (answered, unnamed) == ([200, 401, 401], 401)
    signed_in = [r.__dict__ for r in caplog.records if r.name == AUDIT_LOGGER and r.__dict__["audit.action"] == "authn"]
    assert [(r["audit.outcome"], r.get("audit.permit")) for r in signed_in] == [
        ("success", permit),
        ("failure", permit),
        ("failure", permit),
        ("failure", None),
    ]


@pytest.mark.usefixtures("catalog_database")
def test_a_permit_is_refused_where_authorization_is_off(
    openfga_store: Any,  # noqa: ANN401 — the root conftest's OpenFgaStore
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bearer = {"Authorization": f"Bearer {dex_issuer.mint_client(UNDECLARED, audience='lance-catalog')}"}
    with governed_catalog_app(openfga_store, dex_issuer, tmp_path, monkeypatch, SJOBOD_FGA_ENABLED="false") as catalog:
        refused = catalog.client.post(f"/v1/table/{ORDERS}/describe", json={}, headers=bearer | {HEADER: _SOME})

    assert (refused.status_code, refused.json()["code"]) == (406, 0)


@pytest.mark.parametrize("path", [pytest.param("/v1/namespace/$", id="the-root"), pytest.param("/v1/namespace/lance_catalog", id="a-warehouse")])
def test_what_holds_the_permitted_objects_is_not_shown(estate: Estate, path: str) -> None:
    """Without a permit the account is shown both: the root to everybody, and a warehouse to whoever reads something in it."""
    permit = estate.permit(UNDECLARED, SALES, kind="namespace", rung="reader")

    assert estate.ask(UNDECLARED, f"{path}/describe", None).status_code == 200
    assert [estate.ask(UNDECLARED, f"{path}/{door}", permit).status_code for door in ("describe", "exists")] == [403, 403]


_RIGHT_TO_READ = f"can_read_data required on table:{ORDERS} to vend credentials"
_TOO_LITTLE_LEFT = "the permit has less time left than a storage credential lasts"


@pytest.mark.parametrize(
    ("rung", "minutes", "without_rows", "refusal", "reason"),
    [
        pytest.param("writer", 60, None, None, None, id="read-only-where-all-three-may-write"),
        pytest.param("describer", 60, None, _RIGHT_TO_READ, "outside_the_permit", id="the-permit-lacks-the-rows"),
        pytest.param("writer", 60, "carol", _RIGHT_TO_READ, "person_lacks_it", id="the-person-lacks-the-rows"),
        pytest.param("writer", 60, UNDECLARED, _RIGHT_TO_READ, "account_lacks_it", id="the-account-lacks-the-rows"),
        pytest.param("writer", 14, None, _TOO_LITTLE_LEFT, "permit_ends_too_soon", id="the-permit-ends-within-the-shortest-life"),
    ],
)
def test_describe_gives_a_credential_that_reads_one_table_and_ends_before_the_permit(  # noqa: PLR0913 — the case and the trail
    estate: Estate, caplog: pytest.LogCaptureFixture, rung: str, minutes: int, without_rows: str | None, refusal: str | None, reason: str | None
) -> None:
    """Without a permit the account is given the write credential, for as long as the catalog is set to give one."""
    door, vendor = f"{_ORDERS_DOOR}/describe", RecordingVendor()
    app_of(estate.catalog.client).dependency_overrides[get_vendor] = lambda: vendor
    for user, _, namespace in (estate.reads["carol"], estate.reads[UNDECLARED]):
        estate.catalog.store.write((user, "writer", namespace))
    permit = estate.permit(UNDECLARED, rung=rung, minutes=minutes)
    if without_rows is not None:
        user, _, namespace = estate.reads[without_rows]
        estate.catalog.store.delete((user, "writer", namespace), (user, "reader", namespace))
        estate.catalog.store.write((user, "describer", namespace))
    caplog.clear()

    asked_for, unasked = estate.ask(UNDECLARED, door, permit, vend_credentials=True), estate.ask(UNDECLARED, door, permit)

    assert unasked.status_code == 200
    if refusal is not None:
        assert (asked_for.status_code, asked_for.json()["detail"], vendor.calls) == (403, refusal, [])
        assert unasked.json()["storage_options"] == store_address(vendor), "the answer names the store and holds no key"
        assert [told for told in _trail(caplog, "outcome", "relation", "reason") if told[0] == "deny"] == [("deny", "can_read_data", reason)]
        return
    asked = ("table_location", "tier", "seconds")
    assert asked_for.json()["storage_options"]["aws_access_key_id"] == "AK"
    assert [tuple(call[key] for key in asked) for call in vendor.calls] == [(asked_for.json()["location"], "read", 900)] * 2
    vendor.expires_at = datetime.now(UTC) + timedelta(hours=2)
    outlives = [estate.ask(UNDECLARED, door, permit, vend_credentials=True), estate.ask(UNDECLARED, door, permit)]
    assert [(answer.status_code, "AK" in answer.text) for answer in outlives] == [(403, False), (200, False)]
    vendor.calls.clear()
    assert estate.ask(UNDECLARED, door, None, vend_credentials=True).status_code == 200
    assert [tuple(call[key] for key in asked[1:]) for call in vendor.calls] == [("write", None)]


def test_no_credential_for_a_clone_opens_the_table_it_reads_through(estate: Estate, moto_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The warehouse the source is in was named a data base afterwards, so a storage policy could name the source too.

    The account may read the clone and not its source.
    """
    catalog, vendor, clone = estate.catalog, RecordingVendor(), "clones$sales$orders"
    app_of(catalog.client).dependency_overrides[get_vendor] = lambda: vendor
    catalog.ok("/management/v1/projects", "root", json={"id": "acme"})
    sources, clones = (catalog.serve_warehouse({"id": warehouse, "project": "acme"}) for warehouse in ("sources", "clones"))
    for warehouse in ("sources", "clones"):
        catalog.store.write(("project:acme", "project", f"warehouse:{warehouse}"))
        catalog.ok(f"/v1/namespace/{warehouse}$sales/create", "root", json={})
    catalog.create_table("root", "sources$sales$orders")
    store = {"endpoint": moto_url, "allow_http": "true", "region": "us-east-1", "aws_access_key_id": "test", "aws_secret_access_key": "test"}
    source = lance.dataset(catalog.ok("/v1/table/sources$sales$orders/describe", "root", json={})["location"], storage_options=store)
    source.shallow_clone(f"{clones.root_uri}/clone", source.version, storage_options=store)
    catalog.ok(f"/v1/table/{clone}/register", "root", json={"location": "clone"})
    for user in ("dex~carol", estate.account(UNDECLARED)):
        catalog.ok(f"/management/v1/table/{clone}/access/grant", "root", json={"user": user, "relation": "reader"})
    monkeypatch.setenv("LANCE_MULTIBASE_DATA_BASES", sources.root_uri)
    get_settings.cache_clear()
    vendor.calls.clear()

    under, without = (
        estate.ask(UNDECLARED, f"/v1/table/{clone}/describe", permit, vend_credentials=True)
        for permit in (estate.permit(UNDECLARED, clone, rung="reader"), None)
    )
    at_the_other_door = estate.ask(UNDECLARED, f"/management/v1/table/{clone}/credentials", None)

    assert [(answer.status_code, "AK" in answer.text) for answer in (under, without)] == [(200, False)] * 2
    assert (at_the_other_door.status_code, at_the_other_door.json()["mode"]) == (200, "server_mediated")
    assert vendor.calls == []


@pytest.mark.parametrize("asked", [pytest.param(True, id="asked-for"), pytest.param(False, id="offered")])
def test_a_permit_that_ends_while_the_table_is_opened_gives_no_credential(
    estate: Estate, catalog_database: PostgresDatabase, monkeypatch: pytest.MonkeyPatch, asked: bool
) -> None:
    door, vendor, permit = f"{_ORDERS_DOOR}/describe", RecordingVendor(), estate.permit(UNDECLARED, rung="reader")
    app_of(estate.catalog.client).dependency_overrides[get_vendor] = lambda: vendor
    opened = table_credentials.dataset_facts

    def ended_meanwhile(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — the open's own arguments and answer
        facts = opened(*args, **kwargs)
        _run_out(catalog_database, permit)
        return facts

    monkeypatch.setattr(table_credentials, "dataset_facts", ended_meanwhile)
    answer = estate.ask(UNDECLARED, door, permit, **({"vend_credentials": True} if asked else {}))

    assert vendor.calls == []
    assert (answer.status_code, answer.json().get("permit_state")) == ((403, "expired") if asked else (200, None))


@pytest.mark.parametrize(
    ("method", "door", "body", "without", "under"),
    [
        pytest.param("POST", f"{_ORDERS_DOOR}/exists", {}, (2, ["check"]), (4, ["batch_check"]), id="a-table"),
        pytest.param("POST", f"{_ORDERS_DOOR}/version/list", {}, (3, ["check"]), (4, ["batch_check"]), id="its-versions"),
        pytest.param("POST", f"{_ORDERS_DOOR}/count_rows", {}, (2, ["check"]), (4, ["batch_check"]), id="its-rows"),
        pytest.param("POST", _INSERT, {}, (9, ["check"]), (12, ["batch_check"]), id="an-insert"),
        pytest.param("POST", _MERGE, {}, (9, ["check"]), (12, ["batch_check"]), id="a-merge"),
        pytest.param(
            "POST",
            f"{_ORDERS_DOOR}/describe",
            {"vend_credentials": True},
            (2, ["batch_check", "check", "check"]),
            (5, ["batch_check", "batch_check"]),
            id="its-read-credential",
        ),
        pytest.param(
            "POST",
            f"/management{_ORDERS_DOOR}/access/my-permissions",
            {},
            (1, ["batch_check", "check"]),
            (2, ["batch_check", "batch_check", "batch_check"]),
            id="what-may-be-done",
        ),
        pytest.param("GET", _WAREHOUSES, {}, (1, ["list_objects"]), (2, ["batch_check"]), id="the-warehouses"),
        pytest.param("GET", _IN_SALES, {}, (0, ["check"]), (2, ["batch_check"]), id="the-namespaces-in-one"),
        pytest.param("GET", _TABLES_IN_SALES, {}, (1, ["batch_check", "check"]), (3, ["batch_check", "batch_check"]), id="the-tables-in-one"),
        pytest.param("GET", _EVERY_TABLE, {}, (1, ["batch_check", "list_objects"]), (2, ["batch_check"]), id="every-table"),
    ],
)
def test_a_request_asks_more_only_when_it_presents_a_permit(  # noqa: PLR0913 — the case and what it costs
    estate: Estate,
    asked_of_openfga: list[str],
    method: str,
    door: str,
    body: dict[str, object],
    without: tuple[int, list[str]],
    under: tuple[int, list[str]],
) -> None:
    app_of(estate.catalog.client).dependency_overrides[get_vendor] = RecordingVendor
    if door in _WRITES:
        estate.let_write()
    permit = estate.permit(UNDECLARED, SALES, kind="namespace", rung="writer" if door in _WRITES else "reader")
    cost: list[tuple[int, list[str]]] = []

    def answered(presented: str | None) -> int:
        answer = estate.look(UNDECLARED, door, presented) if method == "GET" else estate.ask(UNDECLARED, door, presented, **body)
        return answer.status_code

    statuses = [answered(None)]
    for presented in (None, permit):
        asked_of_openfga.clear()
        with statements_naming("") as ran:
            statuses.append(answered(presented))
        cost.append((len(ran), sorted(asked_of_openfga)))

    assert cost == [without, under]
    assert statuses == [200, 200, 200]


@pytest.mark.parametrize(
    ("cleared", "rung", "said"),
    [
        pytest.param("carol", "reader", ("account_lacks_it", "refused"), id="the-account-is-not-cleared"),
        pytest.param(UNDECLARED, "reader", ("person_lacks_it", "refused"), id="the-person-is-not-cleared"),
        pytest.param("carol", "describer", ("outside_the_permit", None), id="the-permit-lets-nobody-read"),
    ],
)
def test_a_refusal_under_a_permit_tells_of_a_lock_that_has_not_cleared_both(
    estate: Estate, caplog: pytest.LogCaptureFixture, cleared: str, rung: str, said: tuple[str, str | None]
) -> None:
    lock = "lock:0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a10"
    table = f"table:{estate.catalog.uuid('table', ORDERS, 'root')}"
    estate.catalog.store.write(("user:*", "everyone", lock), (estate.reads[cleared][0], "cleared", lock), (lock, "lock", table))
    app_of(estate.catalog.client).dependency_overrides[get_vendor] = RecordingVendor
    permit = estate.permit(UNDECLARED, SALES, kind="namespace", rung=rung)
    for door, body in (("count_rows", {}), ("describe", {"vend_credentials": True})):
        caplog.clear()
        assert estate.ask(UNDECLARED, f"{_ORDERS_DOOR}/{door}", permit, **body).status_code == 403
        assert [told for told in _trail(caplog, "outcome", "reason", "lock") if told[0] == "deny"] == [("deny", *said)], door


@pytest.fixture
def narrowed(estate: Estate, tmp_path: Path) -> Estate:
    """`estate`, the second account holding nothing but one table, through which it sees `sales`. It sees neither `orders` nor
    the namespace `sales$closed` and the table in it, and no uuid identifies `sales$lost`."""
    estate.catalog.ok(f"/v1/namespace/{SALES}$closed/create", "root", json={})
    estate.catalog.create_table("root", f"{SALES}$closed$kept")
    connect("dir", {"root": str(tmp_path)}).register_table(RegisterTableRequest(id=[*SALES.split("$"), "lost"], location="held"))
    estate.catalog.store.delete(estate.reads[UNDECLARED])
    subject, _, _ = estate.reads[UNDECLARED]
    estate.catalog.store.write((subject, "reader", f"table:{estate.catalog.uuid('table', RETURNS, 'root')}"))
    return estate


@pytest.mark.parametrize(
    ("kind", "action", "hidden", "alike"),
    [
        pytest.param("table", "describe", "orders", ("nothing", "lost"), id="a-table"),
        pytest.param("table", "describe", "closed$kept", ("closed$nothing", "absent$nothing"), id="a-table-in-a-hidden-namespace"),
        pytest.param("table", "count_rows", "orders", ("nothing", "lost"), id="a-tables-rows"),
        pytest.param("namespace", "describe", "closed", ("nothing",), id="a-namespace"),
        pytest.param("namespace", "list", "closed", ("nothing",), id="the-namespaces-in-one"),
        pytest.param("namespace", "table/list", "closed", ("nothing",), id="the-tables-in-one"),
    ],
)
def test_what_an_account_may_not_see_is_asked_and_answered_as_what_is_not_there(  # noqa: PLR0913 — the case and what was asked
    narrowed: Estate, asked_of_openfga: list[str], kind: str, action: str, hidden: str, alike: tuple[str, ...], caplog: pytest.LogCaptureFixture
) -> None:
    """One is compared with names of as many parts, since a longer name costs more whatever it names."""
    covering = narrowed.permit(UNDECLARED, SALES, kind="namespace", rung="reader")
    covering_nothing_here = narrowed.permit(UNDECLARED, RETURNS)

    def told(name: str, permit: str) -> tuple[int, str, list[str], int]:
        asked_of_openfga.clear()
        request = narrowed.look if action.endswith("list") else narrowed.ask
        with statements_naming("") as ran:
            answer = request(UNDECLARED, f"/v1/{kind}/{SALES}${name}/{action}", permit)
        return answer.status_code, answer.text.replace(name, "<name>"), list(asked_of_openfga), len(ran)

    for permit, status in ((covering, 404), (covering_nothing_here, 403)):
        of_the_hidden = told(hidden, permit)
        assert of_the_hidden[0] == status
        assert [told(name, permit) for name in alike] == [of_the_hidden] * len(alike)

    absent = [r.__dict__ for r in caplog.records if r.name == AUDIT_LOGGER][-1]
    assert (absent["audit.reason"], absent["audit.resource"]) == ("no_such_object", f"{kind}:{SALES}${alike[-1]}")


@pytest.mark.parametrize("presents", [True, False])
def test_an_openfga_outage_is_told_alike_of_what_an_account_may_not_see_and_what_is_not_there(
    narrowed: Estate, monkeypatch: pytest.MonkeyPatch, presents: bool
) -> None:
    """A list under a permit asks first, so the name of a namespace is told alike too."""
    permit = narrowed.permit(UNDECLARED, SALES, kind="namespace") if presents else None

    async def unanswered(*_: Any, **__: Any) -> None:  # noqa: ANN401 — the SDK call's own arguments
        raise ApiException(status=503, reason="Service Unavailable")

    for name in ("check", "batch_check", "list_objects"):
        monkeypatch.setattr(OpenFgaClient, name, unanswered)
    told = [narrowed.ask(UNDECLARED, f"/v1/table/{SALES}${name}/exists", permit).status_code for name in ("orders", "nothing")]
    if presents:
        told += [narrowed.look(UNDECLARED, f"/v1/namespace/{SALES}${name}/table/list", permit).status_code for name in ("closed", "nothing")]

    assert set(told) == {503}

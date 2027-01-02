"""No door tells somebody the lock has not cleared a value that stands in a locked table's rows.

The walk asks every door the router mounts and searches each answer, event and audit record for the values. A door that
lets the person past and cannot read the walk's request fails it: give a new one its body in `_BODIES`.
"""

import logging
from typing import Any, Literal

import lance
import pyarrow as pa
import pytest
import router_walk

from catalog.services.owed_lineage import LineageWiring, make_emitter
from catalog.services.owed_publisher import OwedPublisher
from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream
from lakehouse.governed.audit import AUDIT_LOGGER
from tests.app_state import app_of
from tests.bus_double import BusDouble
from tests.control_emitter_double import ControlEmitterDouble
from tests.governed_catalog import GovernedCatalog


PROJECT, WAREHOUSE, NAMESPACE, TABLE = "acme", "wh-acme", "wh-acme$care", "wh-acme$care$people"
_ON_PROJECT, _ON_TABLE, _MANAGED = f"/management/v1/projects/{PROJECT}", f"/v1/table/{TABLE}", f"/management/v1/table/{TABLE}"
_ARROW = {"Content-Type": ARROW_STREAM_MEDIA_TYPE}
#: An id nothing holds, for a parameter that names a role, a permit or an obligation.
_NOTHING = "00000000-0000-4000-8000-000000000001"

NUMBERS = ["19121212-1212", "19340506-7788", "19560708-9900", "19780910-1122", "19901112-3344"]
NAMES = ["Xanthippa", "Zebulonia", "Quirinius", "Wilhelmiina", "Ypsilantis"]
#: The first eight digits of a number are its value in the column `born`, which a zone map keeps the ends of.
VALUES = [*NAMES, *(number[:8] for number in NUMBERS)]
MESSAGE = f"{NAMES[0]} asked to be taken out"
INDEXES: list[tuple[str, Literal["BTREE", "BLOOMFILTER", "BITMAP", "NGRAM", "FM", "INVERTED", "LABEL_LIST", "ZONEMAP"]]] = [
    ("number", "BTREE"),
    ("number", "BLOOMFILTER"),
    ("name", "BITMAP"),
    ("name", "NGRAM"),
    ("name", "FM"),
    ("name", "INVERTED"),
    ("tags", "LABEL_LIST"),
    ("born", "ZONEMAP"),
]

_GRANT = {"user": "dex~erin", "relation": "describer"}
_TUPLE = {"user": "user:dex~erin", "relation": "admin", "object": f"project:{PROJECT}"}
_WHO = {"object": f"project:{PROJECT}", "relation": "admin"}
_SEARCH = {"k": 5, "vector": {}, "filter": "id = 1"}
_INDEX = {"column": "name", "index_type": "BTREE"}
_CONTRACT = {
    "apiVersion": "v3.0.2",
    "kind": "DataContract",
    "id": "people",
    "version": "1.0.0",
    "status": "active",
    "schema": [{"name": "people", "properties": [{"name": "number", "logicalType": "integer", "required": True}]}],
}
#: The body of each door that needs one, by the end of its route; the first that fits is sent.
_BODIES: dict[str, Any] = {
    "/v1/table/batch-commit": {"operations": []},
    "/v1/table/version/batch-create": {"entries": []},
    "/v1/table/{id}/delete": {"predicate": "CAST(name AS BIGINT) = 1"},
    "/v1/table/{id}/update": {"updates": [["born", "CAST(name AS BIGINT)"]]},
    "/add_columns": {"new_columns": [{"name": "n", "expression": "CAST(name AS BIGINT)"}]},
    "/alter_columns": {"alterations": [{"path": "name", "data_type": {"type": "int64"}}]},
    "/drop_columns": {"columns": ["known"]},
    "/backfill_column": {"column": "known"},
    "/create_index": _INDEX,
    "/create_scalar_index": _INDEX,
    "/query": _SEARCH,
    "/explain_plan": {"query": _SEARCH},
    "/analyze_plan": _SEARCH,
    "/count_rows": {"predicate": f"name = '{NAMES[1]}'"},
    "/v1/table/{id}/restore": {"version": 1},
    "/register": {"location": "elsewhere"},
    "/rename": {"new_table_name": "persons"},
    "/tags/create": {"tag": "other", "version": 1},
    "/tags/version": {"tag": "kept"},
    "/tags/update": {"tag": "kept", "version": 3},
    "/tags/delete": {"tag": "kept"},
    "/branches/create": {"name": "second"},
    "/branches/delete": {"name": "trial"},
    "/branches/restore": {"name": "trial"},
    "/update_field_metadata": {"updates": [{"path": "number", "metadata": {"note": "x"}}]},
    "/version/describe": {"version": 1},
    "/version/delete": {"ranges": [{"start_version": 1, "end_version": 2}]},
    "/version/create": {"version": 99, "manifest_path": "elsewhere"},
    "/alter": {"actions": []},
    "/v1/materialized_view/{id}/create": {"kind": "query", "source_query": "x", "output_schema": ""},
    "/v1/access/my-permissions": {"items": [{"kind": "table", "id": TABLE, "relations": ["can_read_data"]}]},
    "/v1/access/check": _TUPLE,
    "/access/tuples": _TUPLE,
    "/access/simulate": _TUPLE,
    "/access/expand": _WHO,
    "/access/list-users": _WHO,
    "/access/list-objects": {"user": "user:dex~erin", "relation": "admin", "type": "project"},
    "/access/check": _GRANT,
    "/access/grant": _GRANT,
    "/access/revoke": _GRANT,
    "/decisions/check": {"user": "dex~owen", "relation": "can_read_data", "tables": [TABLE]},
    "/decisions/list-users": _WHO,
    "/ghosts/revoke": {"objects": [f"project:{PROJECT}"]},
    "/links/rebuild": {"objects": [f"table:{_NOTHING}"]},
    "/tenancy/rebuild": {"warehouses": [WAREHOUSE]},
    "/permits": {"account": "dex-client~agent", "objects": [{"kind": "table", "id": TABLE, "rung": "reader"}], "ends_at": "2100-01-01T00:00:00Z"},
    "/principals/names": {"keys": ["dex~owen"]},
    "/principals/search": {"search": "owen"},
    "/v1/projects": {"id": "other"},
    "/v1/warehouses": {"id": "wh-other", "project": PROJECT},
    "/members": {"user": "dex~erin", "relation": "member"},
    "/lock-managers": {"principal": "dex~mina"},
    "/holders": {"role": "upkeep", "principal": "dex~erin"},
    "/places": {"kind": "table", "id": TABLE},
    "/roles": {"name": "nurses"},
    "/assignees": {"user": "dex~erin"},
    "/owners": {"user": "dex~erin"},
    "/description": {"description": "x"},
    "/labels/define": {"name": "other", "scope": ["table"], "kind": "marker"},
    "/labels/set": {"name": "other"},
    "/labels/remove": {"name": "other"},
    "/managed-access/set": {"enabled": False},
    "/protection": {"protected": False},
    "/policy/set": {"retention_days": 7},
    "/changes": {"begin_version": 1},
    "/contract/set": _CONTRACT,
    "/erasure": {"predicate": "id = 1"},
    "/verify": {"predicate": "id = 1"},
    "/maintenance/run": {"retain_versions": 50},
    "/maintenance/preview": {"retain_versions": 1},
    "/tables/figures": {"tables": [TABLE]},
    "/trash/{kind}/{uuid}": {"event": {}},
    "/refusals": {"reason": "x"},
}
#: The doors that take the table away from the others, in the order that shows each of them one to answer about.
_LAST = [
    "/v1/table/{id}/drop",
    "/management/v1/warehouses/{warehouse_id}/trash",
    "/management/v1/table/{id}/undrop",
    "/v1/table/{id}/deregister",
    "/v1/table/{id}/rename",
    "/v1/namespace/{id}/drop",
    "/management/v1/warehouses/{warehouse_id}/deactivate",
]


def _people(numbers: list[str], names: list[str]) -> pa.Table:
    return pa.table(
        {
            "id": pa.array(range(len(numbers)), pa.int64()),
            "number": numbers,
            "name": names,
            "tags": pa.array([[name] for name in names], pa.list_(pa.string())),
            "born": pa.array([int(number[:8]) for number in numbers], pa.int64()),
        }
    )


@pytest.fixture
def bus(administered: tuple[GovernedCatalog, ControlEmitterDouble], monkeypatch: pytest.MonkeyPatch) -> BusDouble:
    """The bus the catalog announces each write on, and reads its commit feed off."""
    bus, state = BusDouble(), app_of(administered[0].client).state
    publisher = OwedPublisher(bus, state.database, timeout_seconds=5.0, lineage_topic="lineage.events.v1")
    wiring = LineageWiring(job_namespace="lance-catalog", dataset_namespace="lance-namespace://localhost/api/catalog")
    monkeypatch.setattr(state, "lineage_emitter", make_emitter(enabled=True, publisher=publisher, wiring=wiring), raising=False)
    monkeypatch.setattr(state, "owed_publisher", publisher, raising=False)
    monkeypatch.setattr(state, "bus", bus, raising=False)
    return bus


def _written_by_value(catalog: GovernedCatalog, moto_url: str) -> None:
    """Make the table with an index of every kind and a commit message, and change rows named by their values."""
    catalog.ok(f"{_ON_TABLE}/create", "root", content=encode_arrow_stream(_people(NUMBERS, NAMES)), headers=_ARROW)
    location = catalog.ok(f"{_ON_TABLE}/describe", "root", json={})["location"]
    store = {"endpoint": moto_url, "allow_http": "true", "region": "us-east-1", "aws_access_key_id": "test", "aws_secret_access_key": "test"}
    dataset = lance.dataset(location, storage_options=store)
    for column, kind in INDEXES:
        dataset.create_scalar_index(column, kind, name=f"{column}_{kind.lower()}", replace=False)
    # The four others are the names of Lance's own answers, which the door shows everybody.
    written = {"lance.commit.message": MESSAGE, **dict.fromkeys(("operation", "version", "uuid", "read_version"), MESSAGE)}
    dataset.insert(_people(NUMBERS[:1], NAMES[:1]), mode="append", transaction_properties=written)
    catalog.ok(f"{_ON_TABLE}/branches/create", "root", json={"name": "trial"})
    catalog.ok(f"{_ON_TABLE}/tags/create", "root", json={"tag": "kept", "version": 2})
    catalog.ok(f"{_ON_TABLE}/delete", "root", json={"predicate": f"number = '{NUMBERS[0]}'"}, headers={"Idempotency-Key": _NOTHING})
    catalog.ok(f"{_ON_TABLE}/delete", "root", json={"predicate": f"number = '{NUMBERS[4]}'", "branch": "trial"})
    catalog.ok(f"{_ON_TABLE}/update", "root", json={"updates": [["name", f"'{NAMES[1]}'"]], "predicate": f"name = '{NAMES[2]}'"})
    merged = catalog.client.post(
        f"{_ON_TABLE}/merge_insert",
        params={
            "on": "number",
            "when_matched_update_all": True,
            "when_matched_update_all_filt": f"source.name = '{NAMES[3]}'",
            "when_not_matched_by_source_delete": True,
            "when_not_matched_by_source_delete_filt": f"name = '{NAMES[4]}'",
        },
        content=encode_arrow_stream(_people(NUMBERS[3:4], NAMES[3:4])),
        headers=catalog.bearer("root") | _ARROW,
    )
    assert merged.status_code == 200, merged.text
    catalog.ok(f"{_ON_TABLE}/add_columns", "root", json={"new_columns": [{"name": "known", "expression": f"number = '{NUMBERS[1]}'"}]})
    catalog.ok(f"{_MANAGED}/maintenance/run", "root", json={"retain_versions": 50})


def _requests() -> list[tuple[str, str, dict[str, Any]]]:
    """A request for each mounted door: its method, its path and what httpx sends with it."""
    named = {
        "project_id": PROJECT,
        "warehouse_id": WAREHOUSE,
        "index_name": "born_zonemap",
        "name": "pii",
        "kind": "table",
        "principal": "dex~erin",
    }
    ids = {"namespace": NAMESPACE, "project": PROJECT, "projects": PROJECT, "warehouse": WAREHOUSE, "transaction": f"{TABLE}$10"}
    asked: list[tuple[str, str, dict[str, Any]]] = []
    routes = {(path, method) for path, route in router_walk.mounted() for method in route.methods or ()}
    for path, method in sorted(routes, key=lambda each: (_LAST.index(each[0]) + 1 if each[0] in _LAST else 0, each[1] == "DELETE", each)):
        resource = path.removeprefix("/management").split("/")[2]
        names = {**named, "id": ids.get(resource, TABLE)}
        url = router_walk.PARAM.sub(lambda match, names=names: names.get(match.group(1), _NOTHING), path)
        sent: dict[str, Any] = {}
        if path in {"/v1/table/{id}/create", "/v1/table/{id}/insert", "/v1/table/{id}/merge_insert"}:
            sent = {"content": encode_arrow_stream(_people(NUMBERS[3:4] * 2, NAMES[3:4] * 2)), "headers": _ARROW}
        elif method != "GET":
            sent = {"json": next((body for end, body in _BODIES.items() if path.endswith(end)), {})}
        if path.endswith("/merge_insert"):
            sent["params"] = {"on": "number", "when_matched_update_all": True}
        elif path.endswith("/blobs"):
            sent["params"] = {"column": "name", "row": 1}
        asked.append((method, url, sent))
    return asked


def test_no_door_event_or_audit_record_tells_a_value_of_a_locked_tables_rows(
    administered: tuple[GovernedCatalog, ControlEmitterDouble], bus: BusDouble, moto_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    catalog, told = administered
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    catalog.ok("/management/v1/projects", "root", json={"id": PROJECT})
    catalog.serve_warehouse({"id": WAREHOUSE, "project": PROJECT, "delete_profile": {"mode": "soft", "grace_days": 7}})
    catalog.store.write((f"project:{PROJECT}", "project", f"warehouse:{WAREHOUSE}"))
    catalog.ok(f"/v1/namespace/{NAMESPACE}/create", "root", json={})
    _written_by_value(catalog, moto_url)
    for person, rung in (("owen", "owner"), ("cleo", "reader")):
        catalog.ok(f"{_MANAGED}/access/grant", "root", json={"user": f"dex~{person}", "relation": rung})

    def ask(user: str, method: str, path: str, **sent: Any) -> Any:  # noqa: ANN401 — httpx's own keywords, and its Response
        return catalog.client.request(method, path, headers=catalog.bearer(user) | sent.pop("headers", {}), **sent)

    for user, method, path, body in (
        ("root", "PUT", "lock-managers", {"principal": "dex~maud"}),
        ("maud", "POST", "labels/define", {"name": "pii", "scope": ["table", "namespace"], "kind": "marker", "locked": True}),
        ("maud", "PUT", "locks/pii/places", {"kind": "table", "id": TABLE}),
        ("maud", "PUT", "locks/pii/holders", {"role": "cleared", "principal": "dex~cleo"}),
    ):
        assert ask(user, method, f"{_ON_PROJECT}/{path}", json=body).status_code == 200

    versions = [row["version"] for row in ask("cleo", "GET", f"{_MANAGED}/history").json()["versions"]]
    requests = [
        *(("POST", f"/v1/transaction/{TABLE}${version}/describe", {"json": {}}) for version in versions),
        *(("POST", f"{_ON_TABLE}/index/{column}_{kind.lower()}/stats", {"json": {}}) for column, kind in INDEXES),
        ("POST", f"{_ON_TABLE}/describe", {"json": {"load_detailed_metadata": True}}),
        ("POST", f"{_ON_TABLE}/version/list", {"json": {"branch": "trial"}}),
        *_requests(),
    ]

    def holding_a_value(text: str) -> bool:
        return any(value in text for value in VALUES)

    cleared = [path for method, path, sent in requests[: len(versions)] if holding_a_value(ask("cleo", method, path, **sent).text)]
    answers = [(f"{user} {method} {path}", ask(user, method, path, **sent)) for method, path, sent in requests for user in ("owen", "root")]

    assert cleared == [f"/v1/transaction/{TABLE}${versions[-1] + len(INDEXES) + 1}/describe"], "a cleared person is shown the message"
    assert [asked for asked, answer in answers if "problems/validation" in answer.text] == [], "a request its door could not read"
    assert [(asked, answer.text) for asked, answer in answers if holding_a_value(answer.text)] == []
    assert dict(answers)[f"owen POST {cleared[0]}"].json()["properties"]["sjobod.properties_hidden"] == "1"
    trail = [repr(vars(record)) for record in caplog.records if record.name == AUDIT_LOGGER]
    assert [record for record in (*map(repr, told.events), *map(repr, bus.sent), *trail) if holding_a_value(record)] == []

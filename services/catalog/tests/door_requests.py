"""A request for each door the catalog's router mounts, for the tests that ask every one of them."""

import functools
from typing import Any

import router_walk
from pydantic import BaseModel

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE


#: An id nothing holds, for a parameter that names a role, a permit or an obligation.
NOTHING = "00000000-0000-4000-8000-000000000001"
ARROW = {"Content-Type": ARROW_STREAM_MEDIA_TYPE}
#: When a door is asked, by the end of its path: what makes a thing before what needs it, and what ends one after that.
_TURNS = ["/set /define /grant /create /insert /erasure", "", "/alter_columns", "/delete /remove /revoke /drop_columns /{index_name}/drop /restore"]
_TURNS += ["/{role_id}", "/table/{id}/drop", "/{warehouse_id}/trash", "/table/{id}/undrop", "/table/{id}/deregister", "/table/{id}/rename"]
_TURNS += ["/namespace/{id}/drop", "/namespace/{id}/undrop", "/deactivate", "/activate"]


class Target(BaseModel):
    """The objects the requests name: a table, the namespace it is in, and the warehouse and project above them."""

    project: str
    namespace: str
    table: str

    @property
    def warehouse(self) -> str:
        return self.namespace.split("$", 1)[0]

    def url(self, path: str, **names: str) -> str:
        """`path` with `names` in its parameters, its `{id}` the object of the kind the path serves."""
        ids = {"namespace": self.namespace, "project": self.project, "projects": self.project, "warehouse": self.warehouse}
        ids["transaction"] = f"{self.table}$2"
        known = {"project_id": self.project, "warehouse_id": self.warehouse, "id": ids.get(kind_of(path), self.table), **names}
        return router_walk.PARAM.sub(lambda match: known.get(match.group(1), NOTHING), path)


def kind_of(path: str) -> str:
    """The kind of object a route serves, as its path spells it."""
    return path.removeprefix("/management").split("/")[2]


@functools.cache
def doors() -> frozenset[tuple[str, str]]:
    """The path and the method of each mounted door."""
    return frozenset((path, method) for path, route in router_walk.mounted() for method in route.methods or ())


def turn(path: str, method: str) -> tuple[int, bool, str]:
    """Where a door comes when one person asks them all, so that none takes away what a later one needs."""
    turns = [n for n, ends in enumerate(_TURNS) if any(path.endswith(end) for end in ends.split())]
    return max(turns, default=3 if method == "DELETE" else 1), method == "DELETE", path


def sent_to(path: str, method: str, bodies: dict[str, Any], rows: bytes) -> dict[str, Any]:
    """What httpx sends to a door: the first of `bodies` whose key its route ends with, and `rows` where it takes some."""
    body = next((body for end, body in bodies.items() if path.endswith(end)), {})
    if path in {"/v1/table/{id}/create", "/v1/table/{id}/insert", "/v1/table/{id}/merge_insert"}:
        return {"content": rows, "headers": ARROW, "params": body}
    if path.endswith("/blobs"):
        return {"params": body}
    return {} if method == "GET" else {"json": body}


def bodies(at: Target, own: dict[str, Any]) -> dict[str, Any]:
    """The body of each door that needs one, by the end of its route, those of `own` first."""
    table = at.table.split("$")
    search = {"k": 5, "vector": {}, "filter": "id = 1"}
    index = {"column": "name", "index_type": "BTREE"}
    grant = {"user": "dex~erin", "relation": "describer"}
    held = {"user": "user:dex~erin", "relation": "admin", "object": f"project:{at.project}"}
    who = {"object": f"project:{at.project}", "relation": "admin"}
    contract = {"apiVersion": "v3.0.2", "kind": "DataContract", "id": "people", "version": "1.0.0", "status": "active"}
    column = {"name": "id", "logicalType": "integer", "physicalType": "int64"}
    shared = {
        "/v1/table/{id}/delete": {"predicate": "id = 99"},
        "/v1/table/{id}/update": {"updates": [["name", "'x'"]]},
        "/merge_insert": {"on": "id", "when_matched_update_all": True},
        "/add_columns": {"new_columns": [{"name": "n", "expression": "id + 1"}]},
        "/alter_columns": {"alterations": [{"path": "n", "rename": "m"}]},
        "/drop_columns": {"columns": ["m"]},
        "/backfill_column": {"column": "name"},
        "/update_field_metadata": {"updates": [{"path": "id", "metadata": {"note": "x"}}]},
        "/contract/set": contract | {"schema": [{"name": "people", "properties": [column]}]},
        "/declare": {"vend_credentials": True},
        "/namespace/{id}/drop": {"behavior": "Cascade"},
        "/v1/table/batch-commit": {"operations": [{"deregister_table": {"id": table}}]},
        "/v1/table/version/batch-create": {"entries": [{"id": table, "version": 99, "manifest_path": "elsewhere"}]},
        "/create_index": index,
        "/create_scalar_index": index,
        "/blobs": {"column": "name", "row": 1},
        "/query": search,
        "/explain_plan": {"query": search},
        "/analyze_plan": search,
        "/v1/table/{id}/restore": {"version": 1},
        "/register": {"location": "elsewhere"},
        "/rename": {"new_table_name": "persons"},
        "/tags/create": {"tag": "other", "version": 2},
        "/tags/version": {"tag": "kept"},
        "/tags/update": {"tag": "kept", "version": 3},
        "/tags/delete": {"tag": "kept"},
        "/branches/create": {"name": "second"},
        "/branches/delete": {"name": "trial"},
        "/branches/restore": {"name": "trial"},
        "/version/describe": {"version": 1},
        "/version/delete": {"ranges": [{"start_version": 1, "end_version": 2}]},
        "/version/create": {"version": 99, "manifest_path": "elsewhere"},
        "/alter": {"actions": [{"setStatusAction": {"status": "Succeeded"}}]},
        "/v1/materialized_view/{id}/create": {"kind": "query", "source_query": "x", "output_schema": ""},
        "/v1/access/my-permissions": {"items": [{"kind": "table", "id": at.table, "relations": ["can_read_data"]}]},
        "/v1/access/check": held,
        "/access/tuples": held,
        "/access/simulate": held,
        "/access/expand": who,
        "/access/list-users": who,
        "/access/list-objects": {"user": "user:dex~erin", "relation": "admin", "type": "project"},
        "/access/check": {"user": "dex~erin", "relation": "can_get_metadata"},
        "/access/grant": grant,
        "/access/revoke": grant,
        "/decisions/check": {"user": "dex~owen", "relation": "can_read_data", "tables": [at.table]},
        "/decisions/list-users": who,
        "/ghosts/revoke": {"objects": [f"project:{at.project}"]},
        "/links/rebuild": {"objects": [f"table:{NOTHING}"]},
        "/tenancy/rebuild": {"warehouses": [at.warehouse]},
        "/permits": {"account": "dex-client~agent", "objects": [{"kind": "table", "id": at.table, "rung": "reader"}], "ends_at": "2100-01-01T00:00:00Z"},
        "/principals/names": {"keys": ["dex~owen"]},
        "/principals/search": {"search": "owen"},
        "/v1/projects": {"id": "other"},
        "/v1/warehouses": {"id": "wh-other", "project": at.project},
        "/members": {"user": "dex~erin", "relation": "member"},
        "/lock-managers": {"principal": "dex~mina"},
        "/locks/{name}/release": {"managers": []},
        "/expected-locks": {"names": []},
        "/holders": {"role": "cleared", "principal": "dex~erin"},
        "/places": {"kind": "table", "id": at.table},
        "/roles": {"name": "nurses"},
        "/assignees": {"user": "dex~erin"},
        "/owners": {"user": "dex~erin"},
        "/description": {"description": "x"},
        "/labels/define": {"name": "other", "scope": ["table", "namespace"], "kind": "marker"},
        "/labels/set": {"name": "other"},
        "/labels/remove": {"name": "other"},
        "/managed-access/set": {"enabled": False},
        "/protection": {"protected": False},
        "/policy/set": {"retention_days": 7},
        "/changes": {"begin_version": 1},
        "/erasure": {"predicate": "id = 1"},
        "/verify": {"predicate": "id = 1"},
        "/maintenance/run": {"retain_versions": 50},
        "/maintenance/preview": {"retain_versions": 1},
        "/tables/figures": {"tables": [at.table]},
        "/trash/{kind}/{uuid}": {"event": {}},
        "/refusals": {"reason": "x"},
    }
    return own | {end: body for end, body in shared.items() if end not in own}

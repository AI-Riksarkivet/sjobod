"""Every door the router mounts refuses whom a lock has not cleared, or is named in `_RULES` with what it does instead.

`owen`, `cleo` and `root`, who administers the estate, own every table. The lock has cleared `cleo` and the agent her permit
names, and named the account `tidy` for upkeep. `maud` manages it and holds no grant. A new door is expected to refuse: name
it in `_RULES` if a lock leaves it alone, and give it its body in `door_requests` if the walk cannot get past it.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import lance
import pyarrow as pa
from door_requests import ARROW, NOTHING, Target, bodies, doors, kind_of, sent_to, turn

from catalog.api.dependencies import get_vendor
from catalog.api.permit_gate import OPEN_DOORS
from lakehouse.arrow_ipc import encode_arrow_stream
from tests.app_state import app_of
from tests.control_emitter_double import ControlEmitterDouble
from tests.governed_catalog import GovernedCatalog
from tests.vendor_double import RecordingVendor


#: Where the lock lies, by the namespace of the table that is asked about, and a word for when it is lifted.
ABOVE, ON_IT, ON_THE_SOURCE, LIFTED = "care", "own", "lab", "lifted"
OVERWRITE, WITH_A_KEY = "POST /v1/table/{id}/create over the old one", "POST /v1/table/{id}/describe with a key"
MOVE = "POST /v1/table/{id}/rename into another namespace"


def _named(rule: str, prefix: str, actions: str) -> dict[str, str]:
    return dict.fromkeys((prefix + action for action in actions.split()), rule)


_ACCESS = "access/check access/grant access/graph access/list access/my-permissions access/revoke"
_LABELS = "labels/describe labels/remove labels/set"
_PROJECT, _WAREHOUSE = "/management/v1/projects/{project_id}", "/management/v1/warehouses/{warehouse_id}"
#: What a door does under a lock where it is not for the cleared alone, which is expected of every door not named here.
_RULES: dict[str, str] = {
    # They show no row, and take none away for good.
    **_named("open", "POST /management/v1/table/{id}/", f"{_ACCESS} {_LABELS} contract/delete contract/describe contract/set protection undrop"),
    **_named("open", "POST /management/v1/table/{id}/", "branches/deleted/list branches/restore maintenance/preview policy/describe"),
    **_named("open", "GET /management/v1/table/{id}/", "downstream history protection provenance size tasks upstream"),
    **_named("open", "POST /v1/table/{id}/", "branches/create branches/list describe drop exists index/list index/{index_name}/stats rename stats"),
    **_named("open", "POST /v1/table/{id}/", "tags/create tags/list tags/version version/describe version/list"),
    **_named("open", "POST /management/v1/namespace/{id}/", f"{_ACCESS} {_LABELS} managed-access/describe managed-access/set"),
    **_named("open", "POST /management/v1/namespace/{id}/", "policy/describe protection undrop"),
    **_named("open", "GET /management/v1/namespace/{id}/", "access/declared grants protection tasks"),
    **_named("open", "POST /v1/", "namespace/{id}/create namespace/{id}/describe namespace/{id}/drop namespace/{id}/exists transaction/{id}/describe"),
    **_named("open", "GET /v1/", "table namespace/{id}/list namespace/{id}/table/list"),
    # No lock lies on a warehouse or a project. Deleting a project asks its locks' manager, after it refused one that has a warehouse.
    **_named("open", "POST /management/v1/warehouse/{id}/", f"{_ACCESS} managed-access/describe managed-access/set"),
    **_named("open", f"POST {_WAREHOUSE}/", "activate deactivate protection release validate"),
    **_named("open", "GET /management/v1/", "projects projects/{project_id} warehouses warehouses/{warehouse_id} warehouse/{id}/access/declared"),
    **_named("open", f"GET {_WAREHOUSE}/", "grants statistics trash"),
    **_named("open", "POST /management/v1/", "projects warehouses project/{id}/policy/delete project/{id}/policy/describe project/{id}/policy/set"),
    **_named("open", "POST /management/v1/projects/{id}/", f"{_ACCESS} labels/define labels/{{name}}/delete"),
    **_named("open", "GET /management/v1/projects/{id}/", "access/declared grants labels labels/objects policies"),
    **_named("open", f"GET {_PROJECT}/", "commits lock-managers locks/{name} members roles roles/{role_id}"),
    **_named("open", f"POST {_PROJECT}/", "protection release roles roles/{role_id}/release"),
    **_named("open", f"PUT {_PROJECT}/", "expected-locks lock-managers locks/{name}/holders locks/{name}/places members roles/{role_id}/assignees"),
    **_named("open", f"PUT {_PROJECT}/roles/{{role_id}}/", "description owners"),
    **_named("open", f"DELETE {_PROJECT}/", "lock-managers locks/{name}/holders locks/{name}/places members roles/{role_id}"),
    **_named("open", "DELETE /management/v1/projects/", "{project_id} {project_id}/roles/{role_id}/assignees {project_id}/roles/{role_id}/owners"),
    # Its files could be registered again without the lock.
    **_named("manager", "POST /v1/table/", "{id}/deregister batch-commit") | {f"DELETE {_WAREHOUSE}": "manager"},
    # A table's own lock travels with it, and one above it stays behind.
    MOVE: "travels",
    # Only a lock on the namespace counts.
    **_named("beneath", "POST /v1/", "table/{id}/create table/{id}/declare table/{id}/register materialized_view/{id}/create"),
    **_named("beneath", "POST /management/v1/namespace/{id}/", "policy/delete policy/set"),
    # The account named for upkeep passes too.
    **_named("upkeep", "POST /management/v1/table/{id}/", "credentials erasure/{obligation_id}/verify maintenance/disarm"),
    **{"POST /v1/table/{id}/version/create": "upkeep", WITH_A_KEY: "upkeep"},
    # No door makes a view, so nobody holds a right on one.
    "POST /v1/materialized_view/{id}/refresh": "nobody",
    # Git's identity alone releases a lock, and it is not among those who ask here.
    f"POST {_PROJECT}/locks/{{name}}/release": "nobody",
}
_KEYS = {"POST /v1/table/{id}/describe", "POST /v1/table/{id}/declare", "POST /management/v1/table/{id}/credentials", WITH_A_KEY}
#: The doors whose request succeeds for nobody here, and what they answer whoever they let past.
_SHORT: dict[str, int] = {
    # The catalog does not serve the operation.
    **dict.fromkeys((f"POST /v1/table/{{id}}/{action}" for action in ("backfill_column", "create_index", "create_scalar_index")), 406),
    **dict.fromkeys(("POST /v1/table/batch-commit", "POST /v1/table/version/batch-create", "POST /v1/transaction/{id}/alter"), 406),
    "POST /v1/materialized_view/{id}/create": 406,
    # It asks for a staged manifest, a blob column, a recorded write, a table with no erasure, a stricter store or an empty project.
    **{"POST /v1/table/{id}/version/create": 400, "GET /management/v1/table/{id}/blobs": 400, "GET /management/v1/table/{id}/provenance": 404},
    **{"POST /management/v1/table/{id}/branches/restore": 409, "POST /management/v1/warehouses": 400, f"DELETE {_PROJECT}": 409},
}
#: The doors whose path names no table, namespace, warehouse or project. They are not asked.
_ESTATE = {
    *_named("", "GET /management/v1/", "access/model access/principals/{principal:path} access/tuples clone-endings commit-events erasures events"),
    *_named("", "GET /management/v1/", "events-owed/refused grants/census maintenance/due me permits permits/{permit_id} tables"),
    *_named("", "POST /management/v1/access/", "check expand list-objects list-users my-permissions simulate tuples"),
    *_named("", "POST /management/v1/classification/{id}/access/", "grant my-permissions revoke"),
    *_named("", "POST /management/v1/", "clone-endings/{digest}/{filing}/finish decisions/check decisions/list-users events-owed/{event_id}/retry"),
    *_named("", "POST /management/v1/", "grants/ghosts/revoke grants/links/rebuild grants/tenancy/rebuild permits permits/{permit_id}/end"),
    *_named("", "POST /management/v1/", "principals/names principals/search tables/figures"),
    *_named("", "POST /management/v1/trash/{kind}/{uuid}/", "credentials refusals release"),
    *_named("", "DELETE /management/v1/", "access/principals/{principal:path} access/tuples events-owed/{event_id} trash/{kind}/{uuid}"),
}

_ROWS = encode_arrow_stream(pa.table({"id": pa.array([1, 2], pa.int64()), "name": ["a", "b"]}))


def _asks(at: Target, role: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Each door with the URL and what is sent, in the order they are asked in, and three asked another way too, before a table ends."""
    sent = bodies(at, {"/register": {"location": f"spare-{at.table.split('$')[1]}"}})
    asks: list[tuple[str, str, dict[str, Any]]] = []
    for path, method in sorted(doors(), key=lambda door: turn(*door)):
        names = {"name": "pii" if "/locks/" in path else "other", "index_name": "by_id", "role_id": role}
        if path in {"/v1/table/{id}/create", "/v1/table/{id}/register", "/v1/table/{id}/declare", "/v1/namespace/{id}/create"}:
            names["id"] = f"{at.namespace}${kind_of(path)}_{path.split('/')[-1]}"
        cascade = {"params": {"cascade": True}} if (path, method) == (_WAREHOUSE, "DELETE") else {}
        asks.append((f"{method} {path}", at.url(path, **names), sent_to(path, method, sent, _ROWS) | cascade))
    on, away = f"/v1/table/{at.table}", {"new_table_name": "moved", "new_namespace_id": [at.warehouse, "spare"]}
    ends = [door for door, _, _ in asks].index("POST /v1/table/{id}/drop")
    asks.insert(ends, (OVERWRITE, f"{on}/create", {"content": _ROWS, "headers": ARROW, "params": {"mode": "Overwrite"}}))
    asks.insert(ends, (WITH_A_KEY, f"{on}/describe", {"json": {"vend_credentials": True}}))
    asks.insert(ends, (MOVE, f"{on}/rename", {"json": away}))
    return asks


class _Project:
    """A project with a table in each place, and whoever asks at its doors."""

    def __init__(self, catalog: GovernedCatalog, dex_issuer: Any, moto_url: str) -> None:  # noqa: ANN401 — the root conftest's DexIssuer
        self.told: dict[tuple[str, str, str], str] = {}
        self._client, on = catalog.client, "/management/v1/projects/acme"
        self._store = {"endpoint": moto_url, "allow_http": "true", "region": "us-east-1", "aws_access_key_id": "test", "aws_secret_access_key": "test"}
        self._signed_in = {who: catalog.bearer(who) for who in ("root", "owen", "cleo", "maud")}
        for account in ("tidy", "agent"):
            self._signed_in[account] = {"Authorization": f"Bearer {dex_issuer.mint_client(account, audience='lance-catalog')}"}
        self.must("root", "POST", "/management/v1/projects", id="acme")
        self._root = catalog.serve_warehouse({"id": "wh-acme", "project": "acme", "delete_profile": {"mode": "soft", "grace_days": 7}}).root_uri
        catalog.store.write(("project:acme", "project", "warehouse:wh-acme"))
        self.must("root", "PUT", f"{on}/lock-managers", principal="dex~maud")
        for who, name in (("maud", "pii"), ("root", "other")):
            self.must(who, "POST", f"{on}/labels/define", name=name, scope=["table", "namespace"], kind="marker", locked=name == "pii")
        for role, who in (("cleared", "dex~cleo"), ("cleared", "dex-client~agent"), ("upkeep", "dex-client~tidy")):
            self.must("maud", "PUT", f"{on}/locks/pii/holders", role=role, principal=who)
        self._role = self.must("root", "POST", f"{on}/roles", name="staff")["id"]
        grants = [("warehouse/wh-acme", who, "registrar") for who in ("dex~cleo", "dex~owen")]
        for namespace in ("spare", ABOVE, ON_IT, ON_THE_SOURCE):
            self.must("root", "POST", f"/v1/namespace/wh-acme${namespace}/create")
            grants += [(f"namespace/wh-acme${namespace}", who, "owner") for who in ("dex~cleo", "dex~owen", "dex-client~agent")]
        source = self._make_table("wh-acme$spare$source")
        source.shallow_clone(f"{self._root}/cloned", source.version, storage_options=self._store)
        self.must("root", "POST", f"/v1/table/wh-acme${ON_THE_SOURCE}$people/register", location="cloned")
        self._make_table(f"wh-acme${ON_IT}$people")
        above = f"wh-acme${ABOVE}$people"
        self._make_table(above).create_scalar_index("id", "BTREE", name="by_id")
        self.must("root", "POST", f"/v1/table/{above}/tags/create", tag="kept", version=1)
        self.must("root", "POST", f"/v1/table/{above}/branches/create", name="trial")
        self._obligation = self.must("root", "POST", f"/management/v1/table/{above}/erasure", predicate="id = 1")["obligation_id"]
        for on, who, relation in (*grants, *((f"table/{above}", "dex-client~tidy", rung) for rung in ("reader", "maintainer"))):
            self.must("root", "POST", f"/management/v1/{on}/access/grant", user=who, relation=relation)
        covered, ends = [{"kind": "namespace", "id": f"wh-acme${ABOVE}", "rung": "writer"}], (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        for who in ("cleo", "owen"):
            permit = self.must(who, "POST", "/management/v1/permits", account="dex-client~agent", objects=covered, ends_at=ends)
            self._signed_in[f"agent for {who}"] = self._signed_in["agent"] | {"x-lance-permit": permit["id"]}

    def _make_table(self, table: str) -> lance.LanceDataset:
        """Make a table, and files beside it that can be registered as another."""
        made = self._client.post(f"/v1/table/{table}/create", content=_ROWS, headers=self._signed_in["root"] | ARROW)
        spare = f"{self._root}/spare-{table.split('$')[1]}"
        lance.write_dataset(pa.table({"id": [1]}), spare, storage_options=self._store, data_storage_version="2.2", enable_stable_row_ids=True)
        return lance.dataset(made.json()["location"], storage_options=self._store)

    def must(self, who: str, method: str, path: str, **body: Any) -> Any:  # noqa: ANN401 — JSON
        answer = self._client.request(method, path, headers=self._signed_in[who], json=body)
        assert answer.is_success, f"{method} {path}: {answer.text}"
        return answer.json()

    def walk(self, who: str, place: str, asked: set[str]) -> None:
        """Note what each door in `asked` does for `who` at the table at `place`. A table that was renamed is named back."""
        namespace = ON_IT if place == LIFTED else place
        at = Target(project="acme", namespace=f"wh-acme${namespace}", table=f"wh-acme${namespace}$people")
        for door, url, sent in _asks(at, self._role):
            if door not in asked:
                continue
            url = url.replace(NOTHING, self._obligation)
            answer = self._client.request(door.split(" ")[0], url, **sent | {"headers": self._signed_in[who] | sent.get("headers", {})})
            problem = {} if answer.is_success else answer.json()
            # Who sees nothing of the object is answered as if it were not there.
            hidden = who in {"maud", "tidy"} and answer.status_code == 404 and problem["code"] in {1, 4}
            if answer.is_success or answer.status_code == _SHORT.get(door):
                self.told[door, who, place] = "passes with a key" if '"AK"' in answer.text else "passes"
            else:
                refused = answer.status_code == 403 or hidden or problem.get("holds") == ["pii"]
                self.told[door, who, place] = "refused" if refused else f"{answer.status_code}: {problem['detail']}"
            if answer.is_success and door.endswith("/erasure"):
                self._obligation = answer.json()["obligation_id"]
            elif answer.is_success and "/rename" in door:
                left = "$".join([*sent["json"].get("new_namespace_id", ["wh-acme", namespace]), sent["json"]["new_table_name"]])
                self.must("root", "POST", f"/v1/table/{left}/rename", new_table_name="people", new_namespace_id=["wh-acme", namespace])


def _expected(door: str, who: str, place: str) -> str:
    """What the door does for `who`, by what its rule says of the lock at `place`."""
    rule = _RULES.get(door, "cleared")
    lies = place == ABOVE or (place != LIFTED and rule not in {"travels", "beneath"})
    passes = {"open"} | ({"upkeep"} if who == "tidy" else {"cleared", "beneath", "upkeep"} if who in {"cleo", "agent for cleo"} else set())
    if place == ON_THE_SOURCE and door == WITH_A_KEY:
        return "passes"  # A clone is given no key, lock or none, and nobody is refused one.
    if rule == "nobody" or (lies and rule not in passes):
        return "refused"
    return "passes with a key" if door in _KEYS and (who == "tidy" or not lies) else "passes"


def test_every_door_refuses_whom_a_lock_has_not_cleared_or_is_named_with_what_it_does(
    administered: tuple[GovernedCatalog, ControlEmitterDouble],
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
    moto_url: str,
) -> None:
    app_of(administered[0].client).dependency_overrides[get_vendor] = RecordingVendor
    project, places = _Project(administered[0], dex_issuer, moto_url), "/management/v1/projects/acme/locks/pii/places"
    locked = [("namespace", f"wh-acme${ABOVE}"), ("table", f"wh-acme${ON_IT}$people"), ("table", "wh-acme$spare$source")]
    for kind, name in locked:
        project.must("maud", "PUT", places, kind=kind, id=name)
    every = {f"{method} {path}" for path, method in doors()} | {OVERWRITE, WITH_A_KEY, MOVE}
    within = {door for door in every if kind_of(door.split(" ")[1]) in {"namespace", "table", "transaction", "materialized_view"}}
    around = {door for door in every if kind_of(door.split(" ")[1]) in {"project", "projects", "warehouse", "warehouses"}}
    guarded, permitted = {door for door in within if _RULES.get(door) != "open"}, OPEN_DOORS | {WITH_A_KEY}
    managed = {door for door in around if "/locks/" in door or door.endswith("/expected-locks")}

    for who, asked in (("owen", within), ("agent for owen", within & permitted), ("agent for cleo", guarded & permitted)):
        project.walk(who, ABOVE, asked)
    for who in ("root", "maud", "tidy", "cleo"):
        project.walk(who, ABOVE, guarded)
    project.walk("owen", ON_IT, guarded)
    project.walk("owen", ON_THE_SOURCE, {door for door in guarded if _RULES.get(door) != "beneath"})
    project.walk("maud", ABOVE, managed)
    project.walk("root", ABOVE, around - managed)
    for kind, name in locked:
        project.must("maud", "DELETE", places, kind=kind, id=name)
    # A lock on the table alone let the declare beside it through already, and its name is taken.
    project.walk("owen", LIFTED, {door for door in within if _RULES.get(door) in {"manager", "travels"}} | _KEYS - {"POST /v1/table/{id}/declare"})
    project.walk("root", LIFTED, {f"DELETE {_WAREHOUSE}"})

    assert every - within - around == _ESTATE, "a door of another kind, which the walk does not ask"
    assert (_RULES.keys() | _SHORT.keys()) - every == set(), "a door that is not mounted"
    assert {ask: answer for ask, answer in project.told.items() if answer != _expected(*ask)} == {}

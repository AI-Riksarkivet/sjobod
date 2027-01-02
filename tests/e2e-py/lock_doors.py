"""A project's locks as a lock manager drives them, and the doors of a table that a lock opens or shuts."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Literal

import pyarrow as pa
import requests
from byo_scenario import CATALOG, ok
from scratch_tenant import Tenant, provisioned

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream


#: What every table made here holds, and what each insert adds.
ROWS = pa.table({"id": pa.array([1, 2], pa.int64()), "name": pa.array(["a", "b"])})


def ask(http: requests.Session, table: str, door: str, *, headers: Mapping[str, str] | None = None, **body: Any) -> requests.Response:  # noqa: ANN401 — JSON
    """POST to `door` of `table`: `ROWS` to the two doors that take them, else `body`."""
    url, sent = f"{CATALOG}/v1/table/{table}/{door}", dict(headers or {})
    if door in {"create", "insert"}:
        return http.post(url, data=encode_arrow_stream(ROWS), headers=sent | {"content-type": ARROW_STREAM_MEDIA_TYPE}, timeout=60)
    return http.post(url, json=body, headers=sent, timeout=60)


def credential_for(http: requests.Session, table: str, tier: Literal["read", "write"]) -> requests.Response:
    """Ask for a key to the files of `table`."""
    return http.post(f"{CATALOG}/management/v1/table/{table}/credentials", params={"tier": tier}, timeout=60)


def make_namespace(admin: requests.Session, namespace: str, grants: Mapping[str, str]) -> None:
    """Make `namespace` and give each principal in `grants` its rung there."""
    ok(admin.post(f"{CATALOG}/v1/namespace/{namespace}/create", json={}, timeout=60))
    for principal, rung in grants.items():
        ok(admin.post(f"{CATALOG}/management/v1/namespace/{namespace}/access/grant", json={"user": principal, "relation": rung}, timeout=60))


@contextmanager
def tenant_with_locks() -> Generator[Tenant]:
    """A scratch tenant whose admin manages its locks. Only a lock manager deletes a project that a lock lies in."""
    with contextmanager(provisioned)("lock", grants=()) as made:
        appointed = {"principal": made.admin.principal}
        ok(made.admin.http.put(f"{CATALOG}/management/v1/projects/{made.project}/lock-managers", json=appointed, timeout=60))
        yield made


class Lock:
    """A new lock of a project, changed by `manager`, one of its lock managers."""

    def __init__(self, manager: requests.Session, project: str, name: str) -> None:
        self._manager = manager
        self._url = f"{CATALOG}/management/v1/projects/{project}"
        self.name = name
        asked = {"name": name, "scope": ["table", "namespace"], "kind": "marker", "locked": True}
        self.uuid = str(ok(manager.post(f"{self._url}/labels/define", json=asked, timeout=60))["uuid"])

    def shown(self) -> dict[str, Any]:
        """The lock as its door describes it."""
        return ok(self._manager.get(f"{self._url}/locks/{self.name}", timeout=60))

    def place(self, namespace: str) -> requests.Response:
        return self._change("PUT", "places", {"kind": "namespace", "id": namespace})

    def lift(self, namespace: str) -> requests.Response:
        return self._change("DELETE", "places", {"kind": "namespace", "id": namespace})

    def let_in(self, principal: str, *, ends_at: datetime | None = None) -> requests.Response:
        ends = {} if ends_at is None else {"ends_at": ends_at.isoformat()}
        return self._change("PUT", "holders", {"role": "cleared", "principal": principal} | ends)

    def let_go(self, principal: str) -> requests.Response:
        return self._change("DELETE", "holders", {"role": "cleared", "principal": principal})

    def name_for_upkeep(self, principal: str) -> requests.Response:
        return self._change("PUT", "holders", {"role": "upkeep", "principal": principal})

    def _change(self, method: str, what: str, body: dict[str, str]) -> requests.Response:
        return self._manager.request(method, f"{self._url}/locks/{self.name}/{what}", json=body, timeout=60)

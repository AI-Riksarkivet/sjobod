"""A machine account acts for a person under a permit, and reaches what the permit, its own grants and the person's all reach.

The agent is a Dex client. The person gives it one permit, and each refusal lacks exactly one of the three, or presents the
permit where it does not count.
"""

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import lance
import pyarrow as pa
import pytest
import requests
from byo_scenario import CATALOG, LIVE, REQUIRES, Identity, doors, machine_id_token, ok
from credentials import Credential, credential
from lance_namespace import ErrorCode
from refusals import assert_refused, described
from scratch_tenant import Tenant, provisioned
from telemetry import GREPTIME, RECENT, eventually, sql

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream
from lakehouse.naming import UUID_PROPERTY


#: The service account the release's `auth.permitOnly` names, as its principal. Most releases name none.
PERMIT_ONLY_ACCOUNT = os.environ.get("LANCE_E2E_PERMIT_ONLY_ACCOUNT", "")
ROWS = pa.table({"id": pa.array([1, 2], pa.int64()), "name": pa.array(["a", "b"])})

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not LIVE, reason=REQUIRES)]


def _post(http: requests.Session, table: str, door: str, permit: str | None = None) -> requests.Response:
    """POST to `door` of `table`: `ROWS` to the two doors that take them, else a body the door accepts."""
    headers = {} if permit is None else {"x-lance-permit": permit}
    url = f"{CATALOG}/v1/table/{table}/{door}"
    if door in {"create", "insert"}:
        return http.post(url, data=encode_arrow_stream(ROWS), headers=headers | {"content-type": ARROW_STREAM_MEDIA_TYPE}, timeout=60)
    bodies = {"update": {"updates": [["name", "'x'"]], "predicate": "id = 1"}, "describe": {"vend_credentials": True}}
    return http.post(url, json=bodies.get(door, {}), headers=headers, timeout=60)


class Scene:
    """The person, the agent, and a table for each way the agent's reach can fall short."""

    def __init__(self, tenant: Tenant) -> None:
        self.admin = tenant.admin
        self.person = tenant.job
        self.agent = Identity(machine_id_token())
        self.shared, self.person_only, self.account_only, self.unnamed = (
            f"{tenant.namespace}${name}" for name in ("shared", "person_only", "account_only", "unnamed")
        )
        self._given: list[str] = []

    def furnish(self) -> None:
        """Make the tables and the grants, and give the agent its permit."""
        for table in (self.shared, self.person_only, self.account_only, self.unnamed):
            ok(_post(self.admin.http, table, "create"))
            self.access("grant", table, self.person.principal)
        for table in (self.shared, self.account_only, self.unnamed):
            self.access("grant", table, self.agent.principal)
        self.permit = self.give(self.agent.principal, self.shared, self.person_only, self.account_only)
        # A person gives a permit only on what they hold, so this grant goes once the permit names the table.
        self.access("revoke", self.account_only, self.person.principal)
        for who, table in (
            (self.person, self.person_only),
            (self.person, self.unnamed),
            (self.agent, self.account_only),
            (self.agent, self.unnamed),
        ):
            ok(_post(who.http, table, "insert"))

    def access(self, change: str, table: str, principal: str) -> None:
        """Grant or revoke `writer` on `table`, as the tenant's admin."""
        ok(self.admin.http.post(f"{CATALOG}/management/v1/table/{table}/access/{change}", json={"user": principal, "relation": "writer"}, timeout=60))

    def give(self, account: str, *tables: str) -> str:
        """The id of an hour's permit by which the person lets `account` write `tables`."""
        asked = {
            "account": account,
            "objects": [{"kind": "table", "id": table, "rung": "writer"} for table in tables],
            "ends_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        }
        permit = str(ok(self.person.http.post(f"{CATALOG}/management/v1/permits", json=asked, timeout=60))["id"])
        self._given.append(permit)
        return permit

    def end(self, permit: str) -> None:
        ok(self.person.http.post(f"{CATALOG}/management/v1/permits/{permit}/end", timeout=60))

    def end_every_permit(self) -> None:
        """End each permit given, since one left standing counts towards the most a person may have."""
        for permit in self._given:
            self.end(permit)

    def standing(self, table: str) -> dict[str, object]:
        """`table` as the tenant's admin reads it, its version among the rest."""
        return described(CATALOG, table, {"authorization": f"Bearer {self.admin.bearer}"})

    def refused(self, http: requests.Session, table: str, door: str, permit: str | None) -> str:
        """Hold the request to a 403 that changes nothing and names nobody, and return its reason."""
        before = self.standing(table)
        properties = before["properties"]
        assert isinstance(properties, dict)
        answer = assert_refused(
            lambda: _post(http, table, door, permit),
            status=403,
            code=ErrorCode.PERMISSION_DENIED,
            unchanged=lambda: self.standing(table),
            foreign={self.admin.principal, self.person.principal, str(before["location"]), str(properties[UUID_PROPERTY])},
        )
        return str(answer.json()["detail"])


@pytest.fixture(scope="module")
def tenant() -> Iterator[Tenant]:
    yield from provisioned("permit", grants=())


@pytest.fixture(scope="module")
def scene(tenant: Tenant) -> Iterator[Scene]:
    made = Scene(tenant)
    try:
        made.furnish()
        yield made
    finally:
        made.end_every_permit()


def test_an_agent_reads_and_writes_under_a_permit_and_the_record_names_it_the_person_and_the_permit(scene: Scene) -> None:
    held = ok(_post(scene.agent.http, scene.shared, "count_rows", scene.permit))

    version = ok(_post(scene.agent.http, scene.shared, "insert", scene.permit))["version"]

    assert ok(_post(scene.agent.http, scene.shared, "count_rows", scene.permit)) == held + ROWS.num_rows
    about = f"{CATALOG}/management/v1/table/{scene.shared}"
    history = ok(scene.person.http.get(f"{about}/history", timeout=60))["versions"]
    (written,) = [row for row in history if row["version"] == version]
    provenance = ok(scene.person.http.get(f"{about}/provenance", params={"version": version}, timeout=60))
    named = (scene.agent.principal, scene.person.principal, scene.permit)
    assert [tuple(record.get(field) for field in ("author", "person", "permit")) for record in (written, provenance)] == [named, named]


@pytest.mark.parametrize(
    ("table", "door", "reason"),
    [
        pytest.param("person_only", "insert", "can_write_data required on table:{table}", id="a-table-only-the-person-may-write"),
        pytest.param("account_only", "insert", "can_write_data required on table:{table}", id="a-table-only-the-account-may-write"),
        pytest.param("unnamed", "insert", "can_write_data required on table:{table}", id="a-table-the-permit-does-not-name"),
        pytest.param("shared", "update", "this door takes no request that presents a permit", id="a-door-closed-to-permits"),
    ],
)
def test_an_agent_is_refused_beyond_its_permit(scene: Scene, table: str, door: str, reason: str) -> None:
    name = str(getattr(scene, table))

    assert scene.refused(scene.agent.http, name, door, scene.permit) == reason.format(table=name)


def test_a_permit_counts_for_no_other_machine_account(scene: Scene) -> None:
    token = credential(Credential.SERVICE_TOKEN)
    if not token:
        pytest.skip("the run supplies no service-token credential (another machine account's token)")

    assert scene.refused(doors(token), scene.shared, "insert", scene.permit) == "the permit this request presents does not stand for this account"


def test_nothing_is_answered_under_a_permit_once_its_person_ends_it(scene: Scene) -> None:
    permit = scene.give(scene.agent.principal, scene.shared)
    ok(_post(scene.agent.http, scene.shared, "count_rows", permit))

    scene.end(permit)

    reasons = {door: scene.refused(scene.agent.http, scene.shared, door, permit) for door in ("count_rows", "describe", "insert")}
    assert reasons == dict.fromkeys(reasons, "the permit was ended")


def test_a_credential_vended_under_a_permit_reads_the_tables_files_and_the_store_refuses_it_a_write(scene: Scene) -> None:
    """The permit and both grants reach a write, so only the credential's own policy refuses this one."""
    vended = ok(_post(scene.agent.http, scene.shared, "describe", scene.permit))
    location, options = vended["location"], vended["storage_options"]
    before = scene.standing(scene.shared)

    opened = lance.dataset(location, storage_options=options)

    assert opened.to_table().num_rows == ok(_post(scene.agent.http, scene.shared, "count_rows", scene.permit))
    with pytest.raises(OSError, match=r"AccessDenied|403 Forbidden"):
        lance.write_dataset(ROWS, location, mode="append", storage_options=options)
    assert scene.standing(scene.shared) == before


def test_an_account_declared_to_act_only_under_a_permit_is_refused_without_one_and_admitted_with_one(scene: Scene) -> None:
    token = credential(Credential.PERMIT_ONLY_TOKEN)
    if not (PERMIT_ONLY_ACCOUNT and token):
        pytest.skip("set LANCE_E2E_PERMIT_ONLY_ACCOUNT to an account the release's auth.permitOnly names, and supply its permit-only-token credential")
    account = doors(token)
    scene.access("grant", scene.shared, PERMIT_ONLY_ACCOUNT)

    reason = scene.refused(account, scene.shared, "insert", None)

    assert reason == "this account acts only under a permit, and this request presents none that stands for it"
    ok(_post(account, scene.shared, "insert", scene.give(PERMIT_ONLY_ACCOUNT, scene.shared)))


def test_the_audit_trail_names_the_person_and_the_permit_an_agent_acted_under(scene: Scene) -> None:
    if not GREPTIME:
        pytest.skip("set LANCE_E2E_GREPTIME_URL (the store the audit trail is exported to)")
    permit = scene.give(scene.agent.principal, scene.shared)

    ok(_post(scene.agent.http, scene.shared, "count_rows", permit))

    def field(name: str) -> str:
        return f"json_get_string(log_attributes, '[\"audit.{name}\"]')"

    query = (
        f"SELECT DISTINCT {field('subject')}, {field('person')} FROM lance_audit "
        f"WHERE {RECENT} AND {field('permit')} = '{permit}' AND {field('action')} = 'authz' AND {field('outcome')} = 'allow'"
    )
    assert eventually(lambda: sql(query)) == [[scene.agent.principal, scene.person.principal]]

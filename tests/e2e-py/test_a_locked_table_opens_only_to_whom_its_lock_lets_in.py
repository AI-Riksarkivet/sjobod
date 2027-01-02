"""A lock on a namespace, met by the people and the machine account that hold grants there, and by what leads out of it.

The estate's admin manages the locks, so the scratch project can be deleted whatever a test left. Managing a lock lets
nobody past it.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import correctness
import lance
import lance_namespace as ln
import pytest
from byo_scenario import CATALOG, CONSUMER_USER, LIVE, REQUIRES, Identity, NamedRun, machine_id_token, ok
from chaos import until
from lock_doors import ROWS, Lock, ask, credential_for, make_namespace, tenant_with_locks
from refusals import described, namespace_uuid
from scratch_tenant import Tenant, tuples_on

from lakehouse.governed.fga_ids import namespace_object


#: How long a clearance with an end is given for: long enough to read under it on a busy host.
SHORT_CLEARANCE = timedelta(seconds=10)
#: What each door answers somebody the lock does not let in, whatever they were granted.
SHUT_OUT = {"count_rows": 403, "insert": 403, "describe": 403, "read": 403, "write": 403}

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not (LIVE and correctness.STORE), reason=f"{REQUIRES}, and LANCE_E2E_S3 (its object store)"),
]


@pytest.fixture(scope="module")
def tenant() -> Iterator[Tenant]:
    with tenant_with_locks() as made:
        yield made


def _reach(who: Identity, table: str) -> dict[str, int | str]:
    """What `who` is answered at the doors for the rows of `table` and at those that give a key to its files."""
    answered: dict[str, int | str] = {door: ask(who.http, table, door).status_code for door in ("count_rows", "insert")}
    shown = ask(who.http, table, "describe", vend_credentials=True)
    has_key = "aws_access_key_id" in (shown.json().get("storage_options") or {})
    answered["describe"] = ("a key" if has_key else "no key") if shown.status_code == 200 else shown.status_code
    for tier in ("read", "write"):
        given = credential_for(who.http, table, tier)
        answered[tier] = given.json()["mode"] if given.status_code == 200 else given.status_code
    return answered


def test_a_lock_on_a_namespace_opens_to_whom_it_lets_in_and_gives_all_back_when_it_is_lifted(tenant: Tenant) -> None:
    admin, owner, cleared, upkeep = tenant.admin, tenant.job, Identity.person(CONSUMER_USER), Identity(machine_id_token())
    namespace = f"{tenant.project}$vault"
    orders, neighbour = f"{namespace}$orders", f"{namespace}$neighbour"
    make_namespace(admin.http, namespace, {owner.principal: "owner", cleared.principal: "writer"})
    for table in (orders, neighbour):
        ok(ask(admin.http, table, "create"))
    for rung in ("reader", "maintainer"):
        ok(admin.http.post(f"{CATALOG}/management/v1/table/{orders}/access/grant", json={"user": upkeep.principal, "relation": rung}, timeout=60))
    as_admin = {"authorization": f"Bearer {admin.bearer}"}
    on_namespace = namespace_object(namespace_uuid(CATALOG, namespace, as_admin))
    everybody = {"admin": admin, "owner": owner, "cleared": cleared, "upkeep": upkeep}
    before = {name: _reach(who, orders) for name, who in everybody.items()}, tuples_on(admin, on_namespace)
    assert before[0]["owner"] == {"count_rows": 200, "insert": 200, "describe": "a key", "read": "direct", "write": "direct"}

    lock = Lock(admin.http, tenant.project, "vault")
    for change in (lock.let_in(cleared.principal), lock.name_for_upkeep(upkeep.principal), lock.place(namespace)):
        ok(change)

    under = {name: _reach(who, orders) for name, who in everybody.items()}
    assert under == {
        "admin": SHUT_OUT,
        "owner": SHUT_OUT,
        "cleared": {"count_rows": 200, "insert": 200, "describe": "no key", "read": "server_mediated", "write": "server_mediated"},
        "upkeep": {"count_rows": 403, "insert": 403, "describe": "a key", "read": "direct", "write": 403},
    }
    key = ok(ask(upkeep.http, orders, "describe", vend_credentials=True))
    opened = lance.dataset(key["location"], storage_options=key["storage_options"])
    landed = sum(reached["insert"] == 200 for reached in [*before[0].values(), *under.values()])
    assert opened.to_table().num_rows == ROWS.num_rows * (1 + landed), "a refused insert landed, or the key opened other files"
    with pytest.raises(ValueError, match="<Code>AccessDenied</Code>"):
        lance.dataset(described(CATALOG, neighbour, as_admin)["location"], storage_options=key["storage_options"])

    ends_at = datetime.now(UTC) + SHORT_CLEARANCE
    ok(lock.let_in(owner.principal, ends_at=ends_at))
    assert ask(owner.http, orders, "count_rows").status_code == 200
    until(lambda: ask(owner.http, orders, "count_rows").status_code == 403, "the clearance did not end", within=60, every=0.5)
    assert datetime.now(UTC) >= ends_at

    ok(lock.lift(namespace))
    assert ({name: _reach(who, orders) for name, who in everybody.items()}, tuples_on(admin, on_namespace)) == before


def test_what_leads_out_of_a_lock_is_refused_or_carries_it_on(tenant: Tenant) -> None:
    """Even for somebody it lets in, who owns both sides."""
    admin, owner, cleared = tenant.admin, tenant.job, Identity.person(CONSUMER_USER)
    inside, outside = f"{tenant.project}$inside", f"{tenant.project}$outside"
    held, copy, report = f"{inside}$held", f"{outside}$copy", f"{outside}$report"
    for namespace in (inside, outside):
        make_namespace(admin.http, namespace, {owner.principal: "owner", cleared.principal: "owner"})
    bucket = ok(admin.http.get(f"{CATALOG}/management/v1/warehouses/{tenant.project}", timeout=60))["bucket"]
    # The suites' own store identity may write only under a prefix that ends in `-outside/` (deploy/values-e2e-suites.yaml).
    store = correctness.store_options().in_clear()
    original = lance.write_dataset(ROWS, f"s3://{bucket}/lock-outside/held", storage_options=store, data_storage_version="2.2", enable_stable_row_ids=True)
    for clone in ("copy", "late"):
        original.shallow_clone(f"s3://{bucket}/lock-outside/{clone}", original.version, storage_options=store)
    client = admin.namespace()
    for table in (held, copy):
        client.register_table(ln.RegisterTableRequest(id=table.split("$"), location=f"lock-outside/{table.split('$')[-1]}"))
    ok(ask(admin.http, report, "create"))
    lock = Lock(admin.http, tenant.project, "inside")
    ok(lock.let_in(cleared.principal))
    ok(lock.place(inside))
    derived = NamedRun(job="derive", inputs=[{"table": held.split("$"), "version": 1}])

    with pytest.raises(ln.PermissionDeniedError, match="can_read_data required on s3://.*/lock-outside/held"):
        client.register_table(ln.RegisterTableRequest(id=[*outside.split("$"), "late"], location="lock-outside/late"))

    assert {name: ask(who.http, copy, "count_rows").status_code for name, who in (("owner", owner), ("cleared", cleared))} == {"owner": 403, "cleared": 200}
    labels = ok(admin.http.post(f"{CATALOG}/management/v1/table/{copy}/labels/describe", json={}, timeout=60))
    assert [(found["name"], found["lies"]) for found in labels["locks"]] == [("inside", "source")]

    renamed = ask(cleared.http, held, "rename", new_table_name="moved", new_namespace_id=outside.split("$"))
    assert (renamed.status_code, renamed.json()["detail"]) == (403, f"can_move required on table:{held}")

    inserted = ask(cleared.http, report, "insert", headers=derived.context())
    assert inserted.status_code == 403
    assert inserted.json()["detail"].startswith(f"commit refused: the input '{held}' its run declares lies under a lock, and '{report}' does not")

    def commit(run: NamedRun) -> int:
        """Append to `report` with a stock client, which writes the files itself and stages its commit for the catalog."""
        written = lance.write_dataset(
            ROWS,
            namespace_client=cleared.namespace(),
            table_id=report.split("$"),
            mode="append",
            transaction_properties=run.transaction_properties(author=cleared.principal),
        )
        return written.version

    with pytest.raises((ln.LanceNamespaceError, OSError)):
        commit(derived)
    assert commit(NamedRun(job="derive")) == 2, "a refused write landed, or one that names no locked input was refused"

    ok(ask(cleared.http, held, "insert", headers=derived.context()))

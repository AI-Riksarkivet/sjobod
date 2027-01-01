"""A pipeline outside Kubernetes signs in as a Dex client of its own, and writes as that client.

The catalog calls it `dex-client~<client id>`. A machine never owns what it creates, so its own drop of its table is
refused.
"""

from collections.abc import Iterator

import lance
import lance_namespace
import pyarrow as pa
import pytest
import requests
from byo_scenario import CATALOG, CLOSE_EACH_REQUEST, MACHINE_CLIENT, machine_id_token, ok
from fga_store import tuples_on
from lance_namespace import ErrorCode
from principals import principal_of
from refusals import assert_refused, described, namespace_uuid
from scratch_tenant import Tenant, provisioned

from lakehouse.arrow_ipc import ARROW_STREAM_MEDIA_TYPE, encode_arrow_stream
from lakehouse.governed import fga_ids
from lakehouse.naming import UUID_PROPERTY


@pytest.fixture(scope="module")
def tenant() -> Iterator[Tenant]:
    yield from provisioned("dexclient", grants=())


def test_a_pipeline_signed_in_as_its_own_dex_client_writes_as_that_client_and_does_not_own_what_it_writes(tenant: Tenant) -> None:
    client_bearer = machine_id_token()
    principal = principal_of(CATALOG, client_bearer)
    assert principal == f"dex-client~{MACHINE_CLIENT}", f"the client's bearer proves {principal}"
    ok(tenant.admin.http.post(f"{CATALOG}/management/v1/namespace/{tenant.namespace}/access/grant", json={"user": principal, "relation": "writer"}))
    table = f"{tenant.namespace}$written_by_a_client"
    headers = {"authorization": f"Bearer {client_bearer}", "connection": CLOSE_EACH_REQUEST}
    rows = encode_arrow_stream(pa.table({"id": pa.array([1, 2], pa.int64())}))

    created = requests.post(f"{CATALOG}/v1/table/{table}/create", data=rows, headers={**headers, "content-type": ARROW_STREAM_MEDIA_TYPE}, timeout=60)

    assert created.status_code == 200, created.text[:500]
    stock = lance_namespace.connect("rest", {"uri": CATALOG, "headers.Authorization": f"Bearer {client_bearer}", "headers.Connection": CLOSE_EACH_REQUEST})
    written = lance.dataset(namespace_client=stock, table_id=table.split("$"))
    transaction = written.read_transaction(written.version)
    assert transaction is not None, f"{table} version {written.version} has no transaction to read"
    assert (transaction.transaction_properties or {}).get("sjobod.author") == principal, transaction.transaction_properties
    owner = {"authorization": f"Bearer {tenant.admin.bearer}"}
    standing = described(CATALOG, table, owner)
    table_uuid = str(standing["properties"][UUID_PROPERTY])
    assert_refused(
        lambda: requests.post(f"{CATALOG}/v1/table/{table}/drop", json={}, headers=headers, timeout=60),
        status=403,
        code=ErrorCode.PERMISSION_DENIED,
        unchanged=lambda: (described(CATALOG, table, owner), tuples_on(fga_ids.table_object(table_uuid))),
        foreign={tenant.admin.principal, tenant.job.principal, standing["location"], table_uuid, namespace_uuid(CATALOG, tenant.namespace, owner)},
    )

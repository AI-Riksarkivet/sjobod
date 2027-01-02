"""The transaction endpoints. A transaction is named `<table id>$<transaction>`."""

from typing import Final, cast

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from lance_namespace import (
    AlterTransactionRequest,
    AlterTransactionResponse,
    DescribeTransactionRequest,
    DescribeTransactionResponse,
    UnsupportedOperationError,
)

from catalog.api.authz import decisions
from catalog.api.dependencies import FgaClientDep, ResolverDep, TransactionTableDep
from catalog.api.security import CurrentToken
from catalog.core.identifiers import parse_identifier, reconcile_body_id, transaction_table
from lakehouse.governed import fga_ids
from lakehouse.naming import PLATFORM_PREFIX


spec_router = APIRouter(prefix="/v1/transaction", tags=["transaction"])

#: What Lance itself says of a transaction. No writer's text is among them.
_LANCES_OWN: Final = frozenset({"operation", "version", "uuid", "read_version"})
_HIDDEN: Final = f"{PLATFORM_PREFIX}properties_hidden"


@spec_router.post("/{id}/describe", response_model_exclude_none=True)
async def describe_transaction(
    *,
    id: str,
    door: TransactionTableDep,
    resolver: ResolverDep,
    token: CurrentToken,
    client: FgaClientDep,
    body: DescribeTransactionRequest | None = None,
) -> DescribeTransactionResponse:
    """The status of a table's transaction, named `<table id>$<transaction>`.

    A dropped table's transaction is `<table id>$<table uuid>`. It is `Queued` while the drop can be undone, and
    `Running` once it cannot and the table's bytes wait to be deleted; a drop that destroys the table is `Running` from
    the start. After an undrop, or once the bytes are deleted, the id names nothing.

    A writer's own properties, such as a commit message, can name row values. A caller without `can_read_data` is not
    shown them, and `sjobod.properties_hidden` says how many were left out.
    """
    segments = reconcile_body_id(parse_identifier(id), body.id if body else None)
    if await resolver.trashed_as_transaction(segments):
        admitted = await resolver.admitted_trash("table", transaction_table(segments))
        record = next(r for r in admitted if r.uuid == segments[-1])
        final = record.past_deadline() or record.is_released
        return DescribeTransactionResponse(
            status="Running" if final else "Queued",
            properties={"operation": "drop_table", "dropped_at": record.dropped_at.isoformat(), "expires_at": record.expires_at},
        )
    native = await run_in_threadpool(door.read_natively, "describe_transaction", DescribeTransactionRequest(id=segments))
    answered = cast("DescribeTransactionResponse", native)  # typed by the method's name
    properties = answered.properties or {}
    shown = {key: value for key, value in properties.items() if key in _LANCES_OWN or key.startswith(PLATFORM_PREFIX)}
    if len(shown) < len(properties) and client is not None and token is not None:
        obj = fga_ids.table_object(door.resolved.require_uuid())
        if not await decisions.check_recording_outage(client, user=token.asker, relation="can_read_data", obj=obj):
            answered.properties = shown | {_HIDDEN: str(len(properties) - len(shown))}
    return answered


@spec_router.post("/{id}/alter", response_model_exclude_none=True)
def alter_transaction(id: str, body: AlterTransactionRequest) -> AlterTransactionResponse:
    """Not supported (406): the catalog applies no alteration to a transaction.

    An id that names no table, or a body naming another id than the path, is refused with 400.
    """
    # The `dir` backend must not be asked: pylance 13.0.0 answers SUCCEEDED to an alteration and applies nothing.
    transaction_table(reconcile_body_id(parse_identifier(id), body.id))
    raise UnsupportedOperationError("AlterTransaction is not supported: the backend applies no transaction alteration")

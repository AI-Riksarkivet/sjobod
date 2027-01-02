"""A page of the tables of every warehouse that the caller may see, for the listing of every table and the table search."""

import logging
from collections.abc import Awaitable, Sequence
from typing import Final
from uuid import UUID

from lance_namespace import InternalError, UnsupportedOperationError

from catalog.api import listings
from catalog.api.authz import decisions, objects, permitted, visible_pages
from catalog.api.authz.context import AuthzContext
from catalog.api.dependencies import Resolver
from catalog.core.identifiers import parse_identifier
from catalog.services import table_search
from catalog.services.grant_reconcile import minted_uuid
from catalog.services.table_search import Among, FoundTable, SearchKey, TableSearch
from lakehouse.database import Database
from lakehouse.governed import fga_ids
from lakehouse.process.log_handler import said
from lakehouse.storage.options import StorageOptions
from lakehouse.storage.outage import reads_as_store_outage


log = logging.getLogger(__name__)

#: How Lance words a store's refusal, or an index it cannot read, and how pyarrow words a refusal. A Lance connection being
#: opened raises an `OSError` or a `RuntimeError`, an open one an `InternalError` (measured on pylance 15.0.0). An error of
#: the catalog's own is of the same types and holds none of these.
_STORE_WORDS: Final = ("LanceError(", "Encountered corrupt file", "Internal error: ", "AWS Error ")


async def visible_tables(
    context: AuthzContext,
    database: Database,
    resolver: Resolver,
    *,
    wanted: TableSearch,
    after: SearchKey | None,
    limit: int,
    relation: str = visible_pages.LISTING_RELATION,
    written_in: StorageOptions | None = None,
) -> tuple[list[FoundTable], SearchKey | None]:
    """Up to `limit` tables matching `wanted` that the caller may see, and the key the next page resumes after.

    A table whose create, register or deregister is unfinished is answered only while its name opens it, which its
    warehouse's store tells.

    Args:
        context: The caller.
        database: The catalog's database.
        resolver: The request's resolver.
        wanted: The filters.
        after: The key to resume after.
        limit: The most tables to answer.
        relation: What the caller must hold on a table to be answered it.
        written_in: The options the tables' storage is read with, to leave out those that hold no committed version.
    """
    authz = decisions.authorization(context)
    permit = None if authz is None else authz.asker.permit
    covering = [] if permit is None else await permitted.namespaces_now(resolver, permit)
    if permit is None:
        among = await _seen_by(authz, relation)
    else:
        among = Among(uuids=permitted.tables_named(permit), beneath=frozenset(fga_ids.canonical_object_id(one.segments) for one in covering))

    def above(table: FoundTable) -> list[str]:
        segments = parse_identifier(table.name)
        containing = [one for one in covering if segments[: len(one.segments)] == one.segments]
        return [one.fga_object() for one in sorted(containing, key=lambda one: len(one.segments))]

    async def fetch(cursor: SearchKey | None, size: int) -> list[tuple[SearchKey, FoundTable]]:
        async with database.reading() as session:
            return [(found.key, found) for found in await table_search.search_page(session, wanted, after=cursor, limit=size, among=among)]

    async def judged_on(found: Sequence[FoundTable]) -> list[str | None]:
        return [_object(table) for table in found]

    async def kept(table: FoundTable) -> bool:
        segments = parse_identifier(table.name)
        if not table.settled and not await _told(table, _opens(resolver, table, segments)):
            return False
        return written_in is None or await _told(table, listings.holds_a_version(resolver, written_in, segments))

    return await visible_pages.judged_rows(
        authz,
        relation=relation,
        fetch=fetch,
        objects_of=judged_on,
        above=above if covering else None,
        kept=kept,
        after=after,
        limit=limit,
    )


def _object(table: FoundTable) -> str:
    return fga_ids.table_object(str(table.uuid))


async def _opens(resolver: Resolver, table: FoundTable, segments: list[str]) -> bool:
    """Whether `table`'s name opens it, and not nothing or another table."""
    return await objects.listed_object(resolver, "table", table.name, segments=segments) == _object(table)


def store_can_never_tell(exc: Exception) -> bool:
    """Whether `exc` is a store's lasting refusal or damage in it, and neither an outage nor a fault of the catalog's own."""
    # An `UnsupportedOperationError` is a warehouse recorded at another store than the estate's.
    lasting = isinstance(exc, UnsupportedOperationError) or any(words in str(exc) for words in _STORE_WORDS)
    return lasting and not reads_as_store_outage(exc)


async def _told(table: FoundTable, asked: Awaitable[bool]) -> bool:
    """What a warehouse's store tells of `table`, or, with a log line, whether to list it where the store can never tell.

    A settled table is then listed, since leaving it out would say that it does not exist. An unfinished one is not, since
    nothing says that it does. A store that did not answer fails the page.
    """
    try:
        return await asked
    except (InternalError, OSError, RuntimeError, UnsupportedOperationError) as exc:
        if not store_can_never_tell(exc):
            raise
        log.error(
            "listing_unreadable_table",
            extra={
                "object_name": table.name,
                "object_uuid": str(table.uuid),
                "location": table.location,
                "left_out": not table.settled,
                "error": said(exc),
            },
        )
        return table.settled


async def _seen_by(authz: decisions.Authorization | None, relation: str) -> Among:
    """The tables the caller holds `relation` on, or its warehouses where the tables are too many for OpenFGA to list whole.

    A caller sees a warehouse whenever it sees a table in it, so neither leaves out a table it may see, except that the
    warehouses do while a new namespace's `child` edge, through which it is seen, is still to be written. A grant can be
    written on an id that is no uuid; no table has one, so it is passed over.
    """
    if (tables := await visible_pages.seen_by(authz, "table", relation=relation)) is not None:
        return Among(uuids=frozenset(UUID(found) for obj in tables if (found := minted_uuid(obj)) is not None))
    if (warehouses := await visible_pages.seen_by(authz, "warehouse")) is not None:
        return Among(warehouses=frozenset(fga_ids.warehouse_id(obj) for obj in warehouses))
    return Among()

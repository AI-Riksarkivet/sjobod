"""The search over every warehouse's tables, and the figures of many tables, answering only those the caller may see."""

from typing import Annotated, Final
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from catalog.api import table_figures, table_pages
from catalog.api.authz import decisions
from catalog.api.authz.context import AuthzContextDep
from catalog.api.authz.rungs import MOST_TABLES_IN_A_BATCH
from catalog.api.dependencies import DatabaseDep, ResolverDep, StorageOptionsDep, app_wire
from catalog.api.load_shed import Turns
from catalog.api.pagination import ListingTokensDep, ListLimit
from catalog.api.table_figures import TableFigures
from catalog.core.identifiers import parse_identifier, require_names
from catalog.schemas import RequestBody
from catalog.services import table_search
from catalog.services.table_search import SearchKey, TableSearch


management_router = APIRouter(prefix="/management/v1/tables", tags=["table-search"])

#: What this listing's page tokens are sealed for.
_LISTING: Final = "tables-found"
#: The name on `app.state` of this replica's turns at reading figures.
TURNS_STATE: Final = "table_figures_turns"


class FoundTableAnswer(BaseModel):
    """A table the search found: its full name (`<warehouse>$<namespace>$<table>`), its uuid, and whether it is protected."""

    name: str
    uuid: UUID
    #: Whether deletion protection is set on the table itself. One on its namespace or warehouse is not counted.
    protected: bool


class TableSearchListing(BaseModel):
    """A page of the tables found, in the order of their names; `page_token` is absent on the last page."""

    tables: list[FoundTableAnswer]
    page_token: str | None = None


class TablesNamed(RequestBody):
    """The tables asked about, each by its full name (`<warehouse>$<namespace>$<table>`)."""

    tables: list[str] = Field(min_length=1, max_length=MOST_TABLES_IN_A_BATCH)


class TableFiguresListing(BaseModel):
    """The figures of the tables asked about: one entry for each name, in the order asked."""

    tables: list[TableFigures]


@management_router.post("/figures", response_model_exclude_none=True)
async def read_table_figures(
    body: TablesNamed, *, request: Request, context: AuthzContextDep, database: DatabaseDep, resolver: ResolverDep, so: StorageOptionsDep
) -> TableFiguresListing:
    """The size, the number of rows and the last change of up to 100 tables.

    `size` is what `GET /management/v1/table/{id}/size` answers for the table, and `rows` and `committed_at` are the `rows`
    and `timestamp` of the newest version its history lists. They need `can_get_metadata` on the table. One the caller may
    not see is answered `not_found`, as one that does not exist, and a table that cannot be read is answered `unreadable`:
    neither fails the others. A store, a database or an authorization service that does not answer fails the request with
    503. A replica serves one of these requests at a time while up to nine wait, and refuses one more 429 with
    `Retry-After`.
    """
    named = {name: parse_identifier(name) for name in body.tables}
    for segments in named.values():
        require_names(segments)
    # A caller who is not signed in takes no turn.
    decisions.authorization(context)
    async with app_wire(request, TURNS_STATE, Turns).taken():
        if await request.is_disconnected():
            # Nobody receives this answer: the client left while its request waited, and its tables are not read.
            return TableFiguresListing(tables=[])
        figures = await table_figures.figures_of(context, database, resolver, so=so, named=named)
    return TableFiguresListing(tables=[figures[name] for name in body.tables])


@management_router.get("", response_model_exclude_none=True)
async def search_tables(
    *,
    context: AuthzContextDep,
    database: DatabaseDep,
    resolver: ResolverDep,
    tokens: ListingTokensDep,
    limit: ListLimit,
    q: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=table_search.MAX_QUERY_LENGTH,
            description=(
                "Text a table's name holds, whatever its case (`orders` finds `acme$sales$Orders`), or a table's uuid, "
                f"which finds that table. At most {table_search.MAX_QUERY_LENGTH} characters."
            ),
        ),
    ] = None,
    warehouse: Annotated[str | None, Query(min_length=1, description="Only tables in this warehouse.")] = None,
    namespace: Annotated[str | None, Query(min_length=1, description="Only tables beneath this namespace, named in full (`acme$sales`).")] = None,
    label: Annotated[str | None, Query(min_length=1, description="Only tables carrying a label of this name.")] = None,
    page_token: str | None = None,
) -> TableSearchListing:
    """Search the tables of every warehouse, a page at a time.

    A table is answered when it matches every filter given and the caller holds `can_get_metadata` on it. With no
    filter, every such table is listed. A page may be short, or empty, while more tables follow: read on while the answer
    has a `page_token`. A page token this search did not give is refused with 400.
    """
    after = tokens.read(_LISTING, page_token, SearchKey)
    # No name holds a NUL, and Postgres refuses text that does.
    if any("\x00" in given for given in (q, warehouse, namespace, label) if given is not None):
        return TableSearchListing(tables=[])
    wanted = TableSearch(text=q, warehouse=warehouse, namespace=namespace, label=label)
    page, last = await table_pages.visible_tables(context, database, resolver, wanted=wanted, after=after, limit=limit)
    tables = [FoundTableAnswer(name=table.name, uuid=table.uuid, protected=table.protected) for table in page]
    return TableSearchListing(tables=tables, page_token=tokens.seal(_LISTING, last))

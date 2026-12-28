"""The size, the rows and the last change of many tables, each answered only to a caller who may see it."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from itertools import batched
from typing import Final, Literal
from uuid import UUID

from fastapi.concurrency import run_in_threadpool
from lance_namespace import InternalError, InvalidTableStateError, PermissionDeniedError, TableNotFoundError, UnsupportedOperationError
from pydantic import BaseModel, ConfigDict
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.api import table_pages
from catalog.api.authz import decisions, objects, visible_pages
from catalog.api.authz.context import AuthzContext
from catalog.api.dependencies import Resolver, door_table_named
from catalog.services import commit_rows
from catalog.services.table_claims import DoorTable, TableChangedError
from catalog.services.tables import sizes, versions
from lakehouse.database import Database
from lakehouse.governed.fga_ids import canonical_object_id
from lakehouse.lancekit.absence import reads_as_absent
from lakehouse.process.log_handler import said
from lakehouse.process.supervision import is_panic
from lakehouse.records import table_rows
from lakehouse.storage.options import StorageOptions


log = logging.getLogger(__name__)

#: The most tables one request reads from the store at a time. Every door shares the thread pool that reads them, and
#: `load_shed.figures_turns` holds how many requests are served at once.
MOST_READ_AT_ONCE: Final = 4


class TableFigures(BaseModel):
    """What was read of one table. `size`, `rows` and `committed_at` are present only when `state` is `read`.

    `rows` is absent also where Lance recorded no count. `state` is one of:

    - `read`: the figures are main's latest version's.
    - `declared`: the table holds no version, and the catalog knows of none it ever held.
    - `unreadable`: the table exists and its figures cannot be read: its store refuses the catalog or is gone, its files are
      damaged or gone, its warehouse is deactivated, or it changed during the request.
    - `not_found`: no table has the name, or the caller may not see it. Also where a create, a drop or another change of the
      name was left unfinished and the store that tells whether the name holds a table refuses the catalog or is gone.
    """

    model_config = ConfigDict(frozen=True)

    name: str
    state: Literal["read", "declared", "unreadable", "not_found"]
    size: sizes.TableSize | None = None
    rows: int | None = None
    #: The time main's latest version was committed, ISO 8601 in UTC.
    committed_at: str | None = None


class _Read(BaseModel):
    """What one open of a table gave."""

    model_config = ConfigDict(frozen=True)

    uuid: UUID
    files: sizes.LatestFiles
    latest: versions.OpenedVersion


type _Unread = Literal["declared", "unreadable", "not_found"]


async def figures_of(
    context: AuthzContext, database: Database, resolver: Resolver, *, so: StorageOptions, named: Mapping[str, list[str]]
) -> dict[str, TableFigures]:
    """The figures of each table of `named`, by the name asked, whose value is its segments.

    Raises:
        ServiceUnavailableError: The store, the database or OpenFGA did not answer.
    """
    tables = await _visible(context, resolver, named)
    opened = await _in_waves(tables, lambda name: _opened(name, tables[name], so))
    async with database.reading() as session:
        held = await _still_held(session, tables, opened)
        measured = await sizes.sizes_of(session, {read.uuid: read.files for read in held.values() if isinstance(read, _Read)})
    return {name: _figures(name, held.get(name, "not_found"), measured) for name in named}


def _figures(name: str, read: _Read | _Unread, measured: Mapping[UUID, sizes.TableSize]) -> TableFigures:
    if not isinstance(read, _Read):
        return TableFigures(name=name, state=read)
    return TableFigures(name=name, state="read", size=measured[read.uuid], rows=read.latest.rows, committed_at=read.latest.committed_at.isoformat())


async def _visible(context: AuthzContext, resolver: Resolver, named: Mapping[str, list[str]]) -> dict[str, DoorTable | _Unread]:
    """The tables of `named` the caller may see, each a state where there is nothing to open."""
    authz = decisions.authorization(context)
    absent = await resolver.read_settled_tables(named.values())
    held = [name for name, segments in named.items() if canonical_object_id(segments) not in absent]
    judged_on = await _in_waves(held, lambda name: _object(resolver, name, named[name]))
    shown = await visible_pages.seen_among(authz, visible_pages.LISTING_RELATION, list(judged_on.values()))
    visible_pages.audit_page(authz, relation=visible_pages.LISTING_RELATION, judged=len(named), served=sum(shown))
    return {name: await _door_table(resolver, name, named[name]) for name, seen in zip(judged_on, shown, strict=True) if seen}


async def _object(resolver: Resolver, name: str, segments: list[str]) -> str | None:
    """The OpenFGA object of the table `name`, or `None` for no table, or for a store that can never tell."""
    try:
        return await objects.listed_object(resolver, "table", name, segments=segments)
    except (InternalError, OSError, RuntimeError, UnsupportedOperationError) as exc:
        if not table_pages.store_can_never_tell(exc):
            raise
        log.error("table_figures_unresolved", extra={"object_name": name, "error": said(exc)})
        return None


async def _door_table(resolver: Resolver, name: str, segments: list[str]) -> DoorTable | _Unread:
    """The table. `unreadable` where its warehouse is deactivated or its store can never answer, `not_found` where it is gone."""
    try:
        table = await door_table_named(resolver, segments)
    except PermissionDeniedError:
        return "unreadable"
    except (InternalError, OSError, RuntimeError, UnsupportedOperationError) as exc:
        if not table_pages.store_can_never_tell(exc):
            raise
        log.error("table_figures_unconnected", extra={"object_name": name, "error": said(exc)})
        return "unreadable"
    # The caller was authorized before this, and the warehouse can be deleted in between.
    return "not_found" if table.resolved.location is None else table


async def _opened(name: str, table: DoorTable | _Unread, so: StorageOptions) -> _Read | _Unread:
    return await run_in_threadpool(_read, name, table, so) if isinstance(table, DoorTable) else table


def _read(name: str, table: DoorTable, so: StorageOptions) -> _Read | _Unread:
    """Read main's latest version of `table`, or say why it has none to read. Blocking.

    An outage, and a fault of the catalog's own, is raised.
    """
    try:
        opened = table.open_before_held(so)
        return _Read(uuid=UUID(table.resolved.require_uuid()), files=sizes.files_of(opened), latest=versions.opened_version(opened))
    except TableNotFoundError as exc:
        if exc.__cause__ is not None and reads_as_absent(exc.__cause__):
            return "declared"
        error: BaseException = exc
    except InvalidTableStateError as exc:
        error = exc
    except (InternalError, OSError, RuntimeError, ValueError, UnsupportedOperationError) as exc:
        if not table_pages.store_can_never_tell(exc):
            raise
        error = exc
    except BaseException as exc:  # Lance panics on some damaged manifests
        if not is_panic(exc):
            raise
        error = exc
    _log_unreadable(name, table, str(error.__cause__ or error))
    return "unreadable"


def _log_unreadable(name: str, table: DoorTable, error: str) -> None:
    log.error(
        "table_figures_unreadable",
        extra={"object_name": name, "object_uuid": table.resolved.uuid, "location": table.location, "error": error[:200]},
    )


async def _still_held(session: AsyncSession, tables: Mapping[str, DoorTable | _Unread], opened: Mapping[str, _Read | _Unread]) -> dict[str, _Read | _Unread]:
    """`opened`, without what was read of a table that changed since the caller was authorized for it.

    A table that holds no version though the catalog knows of one is `unreadable`.
    """
    doors = {name: table for name, table in tables.items() if isinstance(table, DoorTable)}
    paths = {name: table.resolved.require_row().path for name, table in doors.items()}
    now = await table_rows.at_keys(session, list(paths.values()))
    held = dict(opened)
    for name, table in doors.items():
        try:
            table.require_held_as(now.get(paths[name]))
        except TableNotFoundError:
            held[name] = "not_found"
        except TableChangedError:
            held[name] = "unreadable"
    empty = {name: UUID(doors[name].resolved.require_uuid()) for name, read in held.items() if read == "declared"}
    written = await commit_rows.known_to_hold_versions(session, empty.values()) if empty else set()
    for name, table_uuid in empty.items():
        if table_uuid in written:
            _log_unreadable(name, doors[name], "the table holds no version, and the catalog knows of one")
            held[name] = "unreadable"
    return held


async def _in_waves[T](names: Iterable[str], act: Callable[[str], Awaitable[T]]) -> dict[str, T]:
    """What `act` answers for each name, at most `MOST_READ_AT_ONCE` of them at a time.

    A failure is raised once the others of its wave have ended: a thread cannot be stopped, and the request would give up its
    turn over reads that still run. Only a cancelled request leaves them running, as when the server shuts down.
    """
    answers: dict[str, T] = {}
    for wave in batched(names, MOST_READ_AT_ONCE, strict=False):
        for name, answer in zip(wave, await asyncio.gather(*map(act, wave), return_exceptions=True), strict=True):
            if isinstance(answer, BaseException):
                raise answer
            answers[name] = answer
    return answers

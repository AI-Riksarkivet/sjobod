"""Reads which table holds a location, from the tables' rows in the catalog's database.

A table's row is its claim on its location, and on each data directory it has elsewhere (`sjobod.data_directories`). No
claimed path may equal, contain or lie beneath another. The rows are needed because Lance's `dir` namespace lets two
tables be registered at one location. A dropped table keeps its row, and so its claim, until its bytes are deleted.
"""

import uuid as uuids
from collections.abc import Collection
from typing import Any, Final

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Column, ColumnElement, ForeignKey, Index, Text, Uuid, and_, any_, func, literal, or_
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import Field, SQLModel, col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from lakehouse.database import SCHEMA
from lakehouse.lancekit.base_refs import decoded_path
from lakehouse.naming import CATALOG_DELIMITER
from lakehouse.records.governed_objects import GovernedObjectRow, OwedStep


__all__ = [
    "ADMITTED",
    "ENTERED",
    "REVOKING",
    "DataDirectoryRow",
    "TableRow",
    "at_keys",
    "at_path",
    "beneath",
    "claimed_path",
    "directory_holder",
    "every_table",
    "of_uuids",
    "overlapping",
    "prefixes",
    "table_row",
]


#: The key a registration records on its row once its dataset is admitted. Without it, the catalog undoes the registration.
ADMITTED: Final = "admitted"
#: The key a rename records the object under that the table inherits from after it, where that is another one than before.
ENTERED: Final = "entered"
#: The key the catalog records on a row before it deletes the table's relations. It stays until they are gone, also on a trashed
#: table whose step was given up half way, and then without a step.
REVOKING: Final = "revoking"

#: Rows that one statement of `every_table` returns.
TABLES_A_PAGE = 1000


class DataDirectoryRow(SQLModel, table=True):
    """A data directory that a table holds outside its own location."""

    __tablename__ = "data_directories"
    __table_args__ = (Index("data_directories_by_table", "object_uuid"), {"schema": SCHEMA})

    #: Decoded, with no trailing slash.
    path: str = Field(sa_column=Column(Text(collation="C"), primary_key=True))
    object_uuid: uuids.UUID = Field(sa_column=Column(Uuid, ForeignKey(f"{SCHEMA}.governed_objects.object_uuid", ondelete="CASCADE"), nullable=False))


class TableRow(BaseModel):
    """A table as its row holds it."""

    model_config = ConfigDict(frozen=True)

    uuid: str
    #: The table's canonical id. For a dropped table, the last one it had.
    name: str
    #: The decoded path of its location, with no trailing slash.
    path: str
    #: True where the catalog chose the directory, false where the table was registered at one.
    catalog_laid_out: bool
    #: Grows with every drop, restore and change of name. The same number on two reads means that none came between them.
    revision: int
    dropped: bool
    #: True where the drop was final, and only the purge of the bytes is left.
    residue: bool
    owed_step: OwedStep | None
    owed_by: str | None
    #: False while the table's own registration has not recorded that its dataset was admitted. It may still be undone.
    admitted: bool
    #: True while the table moves to another namespace. Undone, the move takes it out from under the locks it has come under.
    moving: bool

    @property
    def segments(self) -> list[str]:
        """The segments of the name."""
        return self.name.split(CATALOG_DELIMITER)


def claimed_path(location: str) -> str:
    """The path that a claim on `location` is stored under."""
    return decoded_path(location)


def prefixes(path: str) -> list[str]:
    """Each path that `path` lies at or beneath, itself last: `a`, `a/b` and `a/b/c` for `a/b/c`."""
    segments = path.split("/")
    return ["/".join(segments[: end + 1]) for end in range(len(segments))]


def beneath(column: Any, path: str) -> ColumnElement[bool]:  # noqa: ANN401 — a C-collated text column
    """`column` lies beneath `path`, and is not `path` itself."""
    # A path beneath `p` sorts in `[p/, p0)`, since the column compares by byte and `0` is the byte after `/`. `LIKE` would
    # read a `%` or a backslash in a path as a pattern.
    return and_(column >= path + "/", column < path + "0")


def overlapping(column: Any, path: str) -> ColumnElement[bool]:  # noqa: ANN401 — a C-collated text column
    """`column` equals `path`, contains it, or lies beneath it."""
    return or_(column == func.any(literal(prefixes(path), ARRAY(Text))), beneath(column, path))


def table_row(row: GovernedObjectRow) -> TableRow:
    """The table a row holds.

    Raises:
        TypeError: The row is a namespace's.
    """
    if row.claimed_path is None or row.name is None or row.catalog_laid_out is None:
        raise TypeError(f"the row of {row.kind} {row.object_uuid} holds no location claim")
    return TableRow(
        uuid=str(row.object_uuid),
        name=row.name,
        path=row.claimed_path,
        catalog_laid_out=row.catalog_laid_out,
        revision=row.revision,
        dropped=row.dropped_at is not None,
        residue=row.residue,
        owed_step=row.owed_step,
        owed_by=row.owed_by,
        admitted=row.owed_step != "register" or ADMITTED in (row.owed_detail or {}),
        moving=row.owed_step == "rename" and (row.owed_detail or {}).get(ENTERED) is not None,
    )


async def at_path(session: AsyncSession, location: str) -> TableRow | None:
    """The table at exactly `location`, dropped or not, or `None`."""
    return (await at_keys(session, [claimed_path(location)])).get(claimed_path(location))


async def at_keys(session: AsyncSession, paths: Collection[str]) -> dict[str, TableRow]:
    """The tables at `paths`, by path. Pass decoded paths: a `%` in one is taken as a character of the name."""
    if not paths:
        return {}
    # One array, since a statement carries at most 65,535 parameters.
    found = await session.exec(select(GovernedObjectRow).where(col(GovernedObjectRow.claimed_path) == any_(literal(list(paths), ARRAY(Text)))))
    return {row.path: row for row in map(table_row, found.all())}


async def of_uuids(session: AsyncSession, table_uuids: Collection[str]) -> dict[str, TableRow]:
    """The tables with these uuids, by uuid. A uuid that no table has, or a string that is not a uuid, is left out."""
    keys = {uuids.UUID(each) for each in table_uuids if _is_uuid(each)}
    if not keys:
        return {}
    found = await session.exec(
        select(GovernedObjectRow).where(col(GovernedObjectRow.object_uuid) == any_(literal(sorted(keys), ARRAY(Uuid))), col(GovernedObjectRow.kind) == "table")
    )
    return {str(row.object_uuid): table_row(row) for row in found.all()}


def _is_uuid(value: str) -> bool:
    try:
        uuids.UUID(value)
    except ValueError:
        return False
    return True


async def every_table(session: AsyncSession) -> list[TableRow]:
    """Every table by uuid, dropped ones included.

    They are read a page at a time, so a table created or ended meanwhile may be in the answer or not.
    """
    first = select(GovernedObjectRow).where(col(GovernedObjectRow.kind) == "table").order_by(col(GovernedObjectRow.object_uuid)).limit(TABLES_A_PAGE)
    tables = [table_row(row) for row in (await session.exec(first)).all()]
    read = len(tables)
    while read == TABLES_A_PAGE:
        page = await session.exec(first.where(col(GovernedObjectRow.object_uuid) > uuids.UUID(tables[-1].uuid)))
        following = [table_row(row) for row in page.all()]
        tables.extend(following)
        read = len(following)
    return tables


async def directory_holder(session: AsyncSession, directory: str) -> str | None:
    """The uuid of the table that holds a data directory, or `None`."""
    found = await session.exec(select(DataDirectoryRow.object_uuid).where(col(DataDirectoryRow.path) == claimed_path(directory)))
    held = found.first()
    return str(held) if held is not None else None

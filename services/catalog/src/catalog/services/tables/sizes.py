"""How many bytes a table's latest version takes, off its manifest and the files the catalog recorded at each commit.

Lance's own statistics leave blob bytes out, and the manifest names no blob file. The catalog recorded the size of every
file a commit added (`sjobod.committed_files`), so the store is never listed.
"""

import json
from collections.abc import Mapping
from typing import Any, Final
from uuid import UUID

import lance
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Row, text
from sqlmodel.ext.asyncio.session import AsyncSession

from catalog.core.blobs import schema_has_blob
from catalog.services.table_claims import DoorTable
from lakehouse.storage.options import StorageOptions


__all__ = ["LatestFiles", "TableSize", "files_of", "latest_files", "size_of", "sizes_of"]


class LatestFiles(BaseModel):
    """The data files main's latest version names, each with the size its manifest gives, or `None` where it gives none."""

    model_config = ConfigDict(frozen=True)

    version: int
    #: Whether the version has a blob column, whose bytes may lie in files the manifest does not name.
    has_blobs: bool
    #: A JSON object of the sizes by path relative to the table's root. As one text, the paths of many tables can wait in
    #: memory for the one statement that reads their recorded sizes.
    own: str
    #: The sizes of the data files that lie on another base, which the catalog records nothing about.
    elsewhere: list[int | None]


class TableSize(BaseModel):
    """What the latest version takes.

    `complete` is false when `bytes` may be too low: the catalog has no record of a data file, and the version has a blob
    column or its manifest gives no size for the file.
    """

    model_config = ConfigDict(frozen=True)

    version: int
    bytes: int
    blob_bytes: int
    complete: bool


def latest_files(table: DoorTable, so: StorageOptions) -> LatestFiles:
    """The data files of main's latest version. Blocking.

    Raises:
        TableNotFoundError: The name names no table.
        TableChangedError: The table changed since it was resolved.
        InvalidTableStateError: The table declares a base the catalog did not allow.
    """
    return files_of(table.open(so))


def files_of(opened: lance.LanceDataset) -> LatestFiles:
    """The data files of the version `opened` is on, which must be main's latest."""
    files = [data_file for fragment in opened.get_fragments() for data_file in fragment.data_files()]
    return LatestFiles(
        version=opened.version,
        has_blobs=schema_has_blob(opened.schema),
        own=json.dumps({f"data/{file.path}": file.file_size_bytes for file in files if file.base_id is None}),
        elsewhere=[file.file_size_bytes for file in files if file.base_id is not None],
    )


#: A blob file `data/<name>/<id>.blob` belongs to the data file `data/<name>.lance`. Two commits may have recorded one path,
#: as a restore does, and the first one's record is the file as it was committed.
#: The lateral join plans each table by itself. One sort of every table's files took twice as long.
_RECORDED: Final = text(
    "SELECT asked.table_uuid, sized.* FROM unnest(CAST(:tables AS uuid[]), CAST(:files AS text[])) AS asked (table_uuid, files)"
    " CROSS JOIN LATERAL ("
    'WITH named AS (SELECT key COLLATE "C" AS path, CAST(value AS bigint) AS size FROM json_each_text(CAST(asked.files AS json))),'
    " kept AS (SELECT DISTINCT ON (f.path) f.path, f.size, n.path AS data_file FROM sjobod.committed_files f"
    " JOIN named n ON n.path = CASE WHEN f.path LIKE 'data/%.blob' THEN 'data/' || split_part(f.path, '/', 2) || '.lance' ELSE f.path END"
    " WHERE f.table_uuid = asked.table_uuid ORDER BY f.path, f.recorded_at)"
    " SELECT * FROM (SELECT CAST(coalesce(sum(size) FILTER (WHERE path = data_file), 0) AS bigint) AS data_bytes,"
    " CAST(coalesce(sum(size) FILTER (WHERE path <> data_file), 0) AS bigint) AS blob_bytes FROM kept) AS recorded,"
    " (SELECT count(*) AS unrecorded_files, count(*) - count(size) AS unsized_files,"
    " CAST(coalesce(sum(size), 0) AS bigint) AS unrecorded_bytes"
    " FROM named WHERE path NOT IN (SELECT path FROM kept)) AS unrecorded) AS sized"
)


async def size_of(session: AsyncSession, table_uuid: UUID, latest: LatestFiles) -> TableSize:
    """The size of the version `latest` was read from.

    A data file with no record counts at its manifest's size, and what blob files it has are not counted.
    """
    return (await sizes_of(session, {table_uuid: latest}))[table_uuid]


async def sizes_of(session: AsyncSession, latest: Mapping[UUID, LatestFiles]) -> dict[UUID, TableSize]:
    """`size_of` for many tables, by uuid, in one statement."""
    asked = {"tables": list(latest), "files": [files.own for files in latest.values()]}
    return {row.table_uuid: _size(latest[row.table_uuid], row) for row in await (await session.connection()).execute(_RECORDED, asked)}


def _size(latest: LatestFiles, recorded: Row[Any]) -> TableSize:
    """The size of a version from its row of `_RECORDED`."""
    unrecorded = recorded.unrecorded_files + len(latest.elsewhere)
    unsized = recorded.unsized_files + latest.elsewhere.count(None)
    return TableSize(
        version=latest.version,
        bytes=recorded.data_bytes + recorded.blob_bytes + recorded.unrecorded_bytes + sum(size or 0 for size in latest.elsewhere),
        blob_bytes=recorded.blob_bytes,
        complete=unsized == 0 and not (latest.has_blobs and unrecorded),
    )

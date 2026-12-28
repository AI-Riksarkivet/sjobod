"""Finds an erased subject in columns of data files that a version of the table no longer reads, or reads as another column.

A column that is retyped, or dropped and added again, is written to a new file. Its old values stay in the old file for as
long as a version reads another column there, and no scan returns them (pylance 15.0.0). A rename changes a name in the
schema alone, so a file can also hold the values under the name the column had when it was written.

What a query of a version returns is the requester's to name in the predicate, a field that the newest version has lost among
it, and what no query returns is found here. The predicate's columns are the ones the newest version of a ref has. In every
version of that ref, a column of a data file is asked in the place of such a column P when

- it has P's field id, or the version calls it P, or it was written as P or inside P, or
- the newest version has no column with its id, name and type, at any depth, nothing shows that it was another column all
  along, and Lance can compare its type with P's, or can have made P's type of it if an update in place blanked its ids, in
  which case it counts as holding.

It was another one all along when P's own column stands in the same fragment, written as P, in the same file, or in an
earlier file with a smaller id: Lance gives ids in rising order. A value is cast to the type P has now, as a retype casts it.
Where a version does not have P, P counts as null, so `consent IS NOT TRUE` finds every row from before `consent` was added.
Whatever cannot be read or asked counts as holding the subject, and so does a fragment with too many such columns to try. A list,
struct or map with other fields than P's cannot be cast. A predicate finds a field of one by its name, and only its id tells which
one it is, so it cannot be asked either if the version or the newest one calls a field otherwise than the file does. A scan of the
version settles it if P has only gained fields since and the version takes the predicate. If P lost a field, or one was retyped or
renamed, or its values were updated in place, or the predicate needs a gained one, it counts as holding. So does a number that
was rounded when P became a float32 or a decimal, if the predicate would miss it (`catalog.core.expression_meaning.misses_cast_values`).

What this does not find:

- a column that had P's name at another time than when its file was written, if the newest version has it as this one does, or
  if P's own column stands beside it as above, and a field of a list, struct or map that both versions call the same, under
  the name it had when its file was written. A compaction writes files anew with the names of that day;
- a column that no name or id ties to P, and whose type Lance cannot compare with P's, but for a blanked one as above;
- a value that the cast to P's type cannot give: it becomes null, and matches only what null does;
- a row that matched while P was null, in a fragment whose files have a value for P in that row now;
- a row from before P was added, if the predicate asks P for a value: `name = 'x' AND city = 'y'` where there is no `city`;
- in the versions before an overwrite, a column that the overwrite moved: Lance numbers the columns anew, so an id proves
  nothing across it;
- a value in a packed struct that lost a field: every read of it returns another field's values (pylance 15.0.0).

`OldValues.unasked` names the columns of the first two kinds that the newest version does not have with that id, name and
type. `OldValues.absent` names the P of the fifth.
"""

import functools
import itertools
import logging
import math
from array import array
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Final

import lance
import numpy
import pyarrow as pa
from lance.file import LanceFileReader
from lance.fragment import DataFile, FragmentMetadata
from lance.schema import LanceSchema
from lance_namespace import InvalidInputError
from pydantic import BaseModel, ConfigDict, InstanceOf

from catalog.core.arrow_fields import storage_type
from catalog.core.blobs import LEGACY_MARK, is_blob_field, nested_fields
from catalog.core.encoding import packs, packs_at_2_0
from catalog.core.expression_bounds import refuse_unbounded_expressions, with_columns
from catalog.core.expression_meaning import misses_cast_values
from catalog.core.expression_reads import matching_rows
from lakehouse.lancekit import branch_layout
from lakehouse.process.supervision import is_fault
from lakehouse.storage.options import StorageOptions
from lakehouse.storage.outage import reads_as_store_outage


if TYPE_CHECKING:
    # Only pylance's stubs have this module.
    from lance.lance.schema import LanceField

__all__ = ["ColumnMissingError", "OldColumns", "OldValues"]

log = logging.getLogger(__name__)

#: How many footers are read at once. Those of 1,500 files took a median of 2.4 s at 8, and 2.5 to 3.3 s at 16, 32 and 64, from
#: an S3 server on the same host.
_FOOTERS_AT_ONCE: Final = 8

#: The most stored bytes of old columns that one verification reads. From such a server 251 MiB of text took 3.7 s, which
#: makes a minute for these, of the 300 s that a request has.
_MOST_STORED_BYTES: Final = 4 << 30

#: The most ways to put old columns in the place of the predicate's that one fragment is asked, and how many of them one scan
#: asks. For 1,023 of them a million rows took 6.0 s at 16 a scan and 10.2 s at 1.
_MOST_CHOICES: Final = 1024
_CHOICES_AT_ONCE: Final = 16

#: The most fragments that one in-memory table names.
_FRAGMENTS_AT_ONCE: Final = 1000

#: What tells the types apart that Lance retypes only among themselves.
_FAMILIES: Final[tuple[Callable[[pa.DataType], bool], ...]] = (
    pa.types.is_integer,
    pa.types.is_floating,
    pa.types.is_temporal,
    lambda type_: pa.types.is_string(type_) or pa.types.is_large_string(type_),
    lambda type_: pa.types.is_binary(type_) or pa.types.is_large_binary(type_),
    pa.types.is_decimal,
)

#: The name of a struct's one field in the in-memory table.
_FIELD: Final = "f"

type _Path = tuple[str, ...]


class ColumnMissingError(Exception):
    """The newest version of a ref lacks a column of the predicate, so nobody can tell whether the subject's rows were deleted."""


class OldValues(BaseModel):
    """What the files of a version hold that a scan of it does not return."""

    model_config = ConfigDict(frozen=True)

    #: The ids of the fragments that hold the subject in an old column, or that could not be judged.
    fragments: frozenset[int] = frozenset()
    #: Whether one of the files is gone from the store.
    lost: bool = False
    #: The columns, named as in their files, that were not asked and that the newest version does not have as they are.
    unasked: frozenset[str] = frozenset()
    #: The predicate's columns that the version does not have, and that nothing in some fragment is tied to by an id or a name.
    absent: frozenset[str] = frozenset()


class _Field(BaseModel):
    """A field of a version's schema, at any depth."""

    model_config = ConfigDict(frozen=True)

    id: int
    path: _Path
    type: InstanceOf[pa.DataType] | None


class _Column(BaseModel):
    """A column of a table or a data file, or a field that is reached from one through structs that are not packed."""

    model_config = ConfigDict(frozen=True)

    path: _Path
    field: InstanceOf[pa.Field]
    #: Whether it is a blob. Two Arrow fields are equal whatever their metadata says of that.
    blob: bool
    #: Whether it is such a struct, whose fields are columns too.
    opened: bool
    #: The ids of the parts it is stored in.
    parts: tuple[int, ...]
    #: Whether each struct around it is nullable, from the outside in, and the ids of those structs' own parts.
    around: tuple[bool, ...] = ()
    parts_around: tuple[int, ...] = ()


class _Schema(BaseModel):
    """The columns of one version, and every field by its id, those beneath lists and in packed structs included."""

    model_config = ConfigDict(frozen=True)

    columns: tuple[_Column, ...]
    fields: dict[int, _Field]


class _Layout(BaseModel):
    """The columns of a data file, which the files that were written alike share."""

    model_config = ConfigDict(frozen=True)

    columns: tuple[_Column, ...]
    #: By the ids of the footer, which are not those of the table.
    fields: dict[int, _Field]
    #: Where each part stands in the manifest's lists of the file's fields and columns.
    places: dict[int, int]


class _File(BaseModel):
    """What the footer of a data file says."""

    model_config = ConfigDict(frozen=True)

    layout: _Layout
    rows: int
    #: The stored size of each of the file's own columns.
    sizes: InstanceOf[array[int]]


class _Option(BaseModel):
    """A column of a data file that may stand in the place of one of the predicate's columns."""

    model_config = ConfigDict(frozen=True)

    column: _Column
    file_version: tuple[int, int]
    #: The file's own columns it is read from, those of the structs around it first.
    indices: tuple[int, ...]
    #: Whether the version reads all of it as the predicate's column, or as a part of that one, by the names that count.
    current: bool
    #: Whether the version or the newest one calls a field beneath it otherwise than the file does, or may do so: an update in
    #: place blanks the ids of the values it replaced with a negative number, which ties them to no name (pylance 15.0.0).
    names_unproved: bool


class _NamesBeneath(BaseModel):
    """What the newest version calls the fields beneath one of the predicate's columns: the path of each from there, by id."""

    model_config = ConfigDict(frozen=True)

    now: dict[int, _Path]
    #: The same for a column that the version reads as that one. Empty if the version has a column with another id there: the
    #: predicate's was dropped and added again, or an overwrite numbered the fields anew, and their ids say nothing.
    now_if_read: dict[int, _Path]
    #: Whether the version calls one of them otherwise.
    changed: bool


#: For each of the predicate's columns, what may stand in its place in one fragment. `None` stands for nulls.
type _Options = tuple[tuple[_Option | None, ...], ...]


class _Judged(BaseModel):
    """What to ask the fragments whose files were written alike."""

    model_config = ConfigDict(frozen=True)

    options: _Options = ()
    #: Which of a fragment's files each option is in, in the order of `_numbered`.
    positions: tuple[int, ...] = ()
    #: As in `OldValues`.
    unasked: frozenset[str] = frozenset()
    absent: frozenset[str] = frozenset()


class _Old(BaseModel):
    """What one fragment is asked."""

    model_config = ConfigDict(frozen=True)

    #: The type that each of the predicate's columns has in the newest version, to which old values are cast, and whether it is a blob.
    #: Spelled out, since Lance's type of a blob cannot be hashed (pylance 15.0.0).
    types: tuple[tuple[str, bool], ...]
    options: _Options
    #: The location of each option's file, in the order of `_numbered`.
    files: tuple[str, ...]
    rows: int


class _Question(BaseModel):
    """What the fragments of one version are judged by."""

    model_config = ConfigDict(frozen=True)

    #: The predicate's columns. `None` for one inside a packed struct, which cannot be read from an old file by itself.
    asked: tuple[_Column | None, ...]
    #: What the version has under the names of these columns.
    there: tuple[_Column | None, ...]
    fields: dict[int, _Field]
    #: The fields of the newest version.
    now: dict[int, _Field]
    #: The ids that are the same field in the newest version.
    kept: frozenset[int]
    #: Whether a scan has read the predicate's columns in this version, and they are the same ones as in the newest.
    settled: bool


class _UnjudgedError(Exception):
    """A fragment cannot be asked, so it counts as holding the subject."""


class OldColumns:
    """Asks one predicate of old columns, for many versions: each footer is read once, and so is each fragment."""

    def __init__(self, sql: str, paths: Iterable[str], storage_options: StorageOptions) -> None:
        """Prepare for a predicate that Lance can plan on main, and the paths of the columns of main that it names."""
        self._sql, self._paths = sql, tuple(paths)
        self._storage = storage_options.in_clear() or None
        self._layouts: dict[tuple[bytes, tuple[int, int]], _Layout] = {}
        self._files: dict[str, _File | None] = {}
        self._schemas: dict[tuple[str | None, int], _Schema] = {}
        self._holds: dict[tuple[_Old, bool], bool] = {}
        self._bytes_read = 0

    def reads_the_same(self, version: lance.LanceDataset, head: lance.LanceDataset, *, ref: str | None) -> bool:
        """Whether a version of `ref` has every column that the predicate names in the ref's newest version, with its type.

        Raises:
            ColumnMissingError: The newest version lacks one.
        """
        fields = self._schema(version, ref).fields.values()
        return all((there := _at(fields, asked.path)) is not None and there.type == asked.type for asked in self._asked(head, ref).values())

    def lacks_only_later_fields(self, version: lance.LanceDataset, head: lance.LanceDataset, *, ref: str | None) -> bool:
        """Whether a version of `ref` has every column that the predicate names, but for fields that a list, struct or map gained since.

        A predicate that such a field could make a difference to is refused by the version (pylance 15.0.0), except one that
        compares two columns which both gained the field: it is taken, and the field counts as null in both. A predicate that a
        dropped field makes a difference to is not refused.

        Raises:
            ColumnMissingError: The newest version lacks one.
        """
        fields = self._schema(version, ref).fields.values()
        return all((there := _at(fields, asked.path)) is not None and _gained_at_most(there.type, asked.type) for asked in self._asked(head, ref).values())

    def judge(self, version: lance.LanceDataset, head: lance.LanceDataset, *, ref: str | None, scanned: bool, gone: Callable[[str], bool]) -> OldValues:
        """Look for the subject in the old columns of a version's files, deleted rows included.

        Args:
            version: The version.
            head: The newest version of the same ref.
            ref: The branch of both, or `None` for main.
            scanned: Whether a scan has found no row of the subject in the columns that the version reads, and says enough of them:
                see `reads_the_same` and `lacks_only_later_fields`. If not, they are asked here as well.
            gone: Whether the data file at a location is certainly gone from the store. It is left out then.

        Raises:
            ColumnMissingError: The newest version lacks a column of the predicate.
            OSError: The store did not answer. Lance has other types for it too: see `reads_as_store_outage`.
        """
        if not self._paths:
            return OldValues()  # a predicate that names no column, such as `false`, says the same of every value
        asked, then, now = self._asked(head, ref), self._schema(version, ref), self._schema(head, ref)
        columns = {path: _at(now.columns, field.path) for path, field in asked.items()}
        # The name counts too: after a restore, Lance gives an id again that a later version had used (pylance 15.0.0).
        kept = frozenset(id_ for id_, field in then.fields.items() if now.fields.get(id_) == field)
        moved = any((there := _at(then.fields.values(), field.path)) is None or (there.id, there.type) != (field.id, field.type) for field in asked.values())
        question = _Question(
            asked=tuple(columns.values()),
            there=tuple(_at(then.columns, field.path) for field in asked.values()),
            fields=then.fields,
            now=now.fields,
            kept=kept,
            settled=scanned and not moved,
        )
        locate = _locations(version, ref)
        # In any other fragment every value is a live row's, in a column that the newest version has too.
        fragments = {
            int(fragment.fragment_id): [(file, locate(file)) for file in files]
            for fragment in version.get_fragments()
            if (files := fragment.data_files())
            and (moved or fragment.metadata.deletion_file is not None or any(not kept.issuperset(file.fields) for file in files))
        }
        named = {location: (file.file_major_version, file.file_minor_version) for files in fragments.values() for file, location in files}
        lost = {location for location in named if gone(location)}
        self._read_footers({location: file_version for location, file_version in named.items() if location not in lost})

        found, judged = self._found(
            {number: [(file, location) for file, location in files if location not in lost] for number, files in fragments.items()}, question
        )
        self._answer(
            {old for old in found.values() if old is not None and _choices(old.options, scanned=scanned)},
            {path: column for path, column in columns.items() if column is not None},
            scanned=scanned,
        )
        holding = {number for number, old in found.items() if old is None or self._holds.get((old, scanned), False)}
        return OldValues(
            fragments=frozenset(holding),
            lost=bool(lost),
            unasked=frozenset().union(*(each.unasked for each in judged)),
            absent=frozenset().union(*(each.absent for each in judged)),
        )

    def _schema(self, version: lance.LanceDataset, ref: str | None) -> _Schema:
        key = (ref, int(version.version))
        if key not in self._schemas:
            self._schemas[key] = _schema_of(version)
        return self._schemas[key]

    def _asked(self, head: lance.LanceDataset, ref: str | None) -> dict[str, _Field]:
        """The predicate's columns in the newest version, by the path that the predicate names them by."""
        fields, tree = self._schema(head, ref).fields, head.lance_schema
        found = {path: tree.field_case_insensitive(path) for path in self._paths}
        if missing := sorted(path for path, field in found.items() if field is None):
            raise ColumnMissingError(f"has no column {', '.join(map(repr, missing))}")
        return {path: fields[field.id()] for path, field in found.items() if field is not None}

    def _read_footers(self, versions: Mapping[str, tuple[int, int]]) -> None:
        """Read the footers of the files at these locations, each given with its file version."""
        if unread := sorted(versions.keys() - self._files.keys()):
            with ThreadPoolExecutor(max_workers=min(_FOOTERS_AT_ONCE, len(unread))) as pool:
                self._files.update(zip(unread, pool.map(lambda location: self._footer(location, versions[location]), unread), strict=True))

    def _footer(self, location: str, file_version: tuple[int, int]) -> _File | None:
        try:
            reader = LanceFileReader(location, storage_options=self._storage)
            footer = reader.metadata()
            written = (footer.schema.serialize().to_pybytes(), file_version)
            if (layout := self._layouts.get(written)) is None:
                layout = self._layouts[written] = _layout_of(footer.schema, _stored_by(file_version))
            return _File(layout=layout, rows=footer.num_rows, sizes=array("q", (column.size_bytes for column in reader.file_statistics().columns)))
        except BaseException as exc:
            if not _tells_of_damage(exc):
                raise
            log.warning("erasure_footer_unread", extra={"error_type": type(exc).__name__})
            return None

    def _found(self, fragments: Mapping[int, Sequence[tuple[DataFile, str]]], question: _Question) -> tuple[dict[int, _Old | None], list[_Judged]]:
        """What to ask each fragment, or `None` for one that counts as holding the subject, and what that was taken from."""
        found: dict[int, _Old | None] = {}
        types = tuple((str(column.field.type), column.blob) for column in question.asked if column is not None)
        #: By how a fragment's files were written.
        judged: dict[tuple[object, ...], _Judged | None] = {}
        for number, files in fragments.items():
            read = [(file, footer) for file, location in files if (footer := self._files[location]) is not None]
            if len(read) < len(files) or len({footer.rows for _, footer in read}) > 1:
                found[number] = None
                continue
            alike = tuple(
                (id(footer.layout), tuple(file.fields), tuple(file.column_indices), file.file_major_version, file.file_minor_version) for file, footer in read
            )
            if alike not in judged:
                try:
                    judged[alike] = _options([(file, footer.layout) for file, footer in read], question)
                except _UnjudgedError as exc:
                    log.info("erasure_old_column_unjudged", extra={"fragment": number, "reason": str(exc)})
                    judged[alike] = None
            if (old := judged[alike]) is None:
                found[number] = None
            else:
                located = tuple(files[position][1] for position in old.positions)
                found[number] = _Old(types=types, options=old.options, files=located, rows=read[0][1].rows if read else 0)
        return found, [old for old in judged.values() if old is not None]

    def _answer(self, pending: Collection[_Old], asked: Mapping[str, _Column], *, scanned: bool) -> None:
        """Ask the fragments that no version has asked before, those whose files were written alike in one table."""
        alike: dict[_Options, list[_Old]] = {}
        for old in pending:
            if (old, scanned) not in self._holds:
                alike.setdefault(old.options, []).append(old)
        for group in itertools.chain.from_iterable(itertools.batched(olds, _FRAGMENTS_AT_ONCE, strict=False) for olds in alike.values()):
            try:
                holding = self._ask(group, asked, scanned=scanned)
            except BaseException as exc:
                if not _tells_of_damage(exc):
                    raise
                log.info("erasure_old_columns_unjudged", extra={"error_type": type(exc).__name__})
                holding = set(range(len(group)))
            self._holds |= {(old, scanned): at in holding for at, old in enumerate(group)}

    def _ask(self, group: Sequence[_Old], asked: Mapping[str, _Column], *, scanned: bool) -> set[int]:
        """Return the positions in `group` of the fragments with a matching row."""
        options = group[0].options
        table = _in_memory(group, list(asked.values()), self._storage)
        spelled = _spelled(options, list(asked.values()), self._sql)
        stored = self._stored_bytes(group)
        holding: set[int] = set()
        for choices in itertools.batched(_choices(options, scanned=scanned), _CHOICES_AT_ONCE, strict=False):
            self._bytes_read += (reading := sum(stored.get(taken, 0) for taken in {taken for choice in choices for taken in enumerate(choice)}))
            if self._bytes_read > _MOST_STORED_BYTES:
                self._bytes_read -= reading
                raise _UnjudgedError("the old columns are too large to read")
            wheres = [with_columns(self._sql, {path: spelled[taken] for path, taken in zip(asked, enumerate(choice), strict=True)}) for choice in choices]
            holding |= _matching(table, wheres)
        return holding

    def _stored_bytes(self, group: Sequence[_Old]) -> dict[tuple[int, int], int]:
        """The stored size of each option in all fragments of a group."""
        totals: dict[tuple[int, int], int] = {}
        for number, (taken, option) in enumerate(_numbered(group[0].options)):
            files = (self._files[old.files[number]] for old in group)
            totals[taken] = sum(file.sizes[index] for file in files if file is not None for index in option.indices)
        return totals


def _tells_of_damage(exc: BaseException) -> bool:
    """Whether an error is about the data of a file, where Lance can also panic, and not a store that did not answer."""
    return is_fault(exc) and not reads_as_store_outage(exc)


def _options(files: Sequence[tuple[DataFile, _Layout]], question: _Question) -> _Judged:
    """What may stand in the place of each of the predicate's columns in a fragment.

    Raises:
        _UnjudgedError: The fragment counts as holding the subject, for the reason in the message.
    """
    if any(len(layout.places) != len(file.fields) for file, layout in files):
        raise _UnjudgedError("the footer of a data file does not fit the manifest")
    asked = [column for column in question.asked if column is not None]
    if len(asked) < len(question.asked):
        if not question.settled or any(_is_old(file, layout, question) for file, layout in files):
            raise _UnjudgedError("a column of the predicate lies in a packed struct")
        return _Judged()
    found, unasked, absent = zip(
        *(_options_for(column, there, files, question=question) for column, there in zip(asked, question.there, strict=True)), strict=True
    )
    options: list[tuple[_Option | None, ...]] = []
    for each in found:
        standing = tuple(option for _, option in each)
        options.append(standing if any(option.current for option in standing) else (*standing, None))
    if math.prod(len(each) for each in options) > _MOST_CHOICES:
        raise _UnjudgedError("too many old columns may have been the predicate's")
    return _Judged(
        options=tuple(options),
        positions=tuple(position for each in found for position, _ in each),
        unasked=frozenset().union(*unasked),
        absent=frozenset().union(*absent),
    )


def _is_old(file: DataFile, layout: _Layout, question: _Question) -> bool:
    """Whether a data file has a column that the newest version lacks, or that the version has under another name."""
    if not question.kept.issuperset(file.fields):
        return True
    return any(question.fields[file.fields[layout.places[part]]].path[: len(column.path)] != column.path for column in layout.columns for part in column.parts)


def _options_for(
    asked: _Column, there: _Column | None, files: Sequence[tuple[DataFile, _Layout]], *, question: _Question
) -> tuple[list[tuple[int, _Option]], frozenset[str], frozenset[str]]:
    """What may stand in the place of one column, each with its file's position, and what it adds to `OldValues.unasked` and `absent`."""
    nested = _is_nested(asked)
    read = frozenset(there.parts) if there is not None else frozenset()
    names = _names_beneath(asked, there, question)
    found: list[tuple[int, _Option]] = []
    #: The columns that no name or id ties to it, each with its file's position and its ids.
    others: list[tuple[int, frozenset[int], _Option]] = []
    #: Where the column's own parts stand under its own name: the file's position and the largest id.
    own: list[tuple[int, int]] = []
    for position, (file, layout) in enumerate(files):
        for column in layout.columns:
            written = {file.fields[layout.places[part]]: layout.fields[part].path[len(column.path) :] for part in column.parts}
            ids = frozenset(written)
            is_own = not ids.isdisjoint(asked.parts)
            is_read = not ids.isdisjoint(read)
            deeper = len(column.path) - len(asked.path)
            if column.opened and not nested:
                continue  # each of its fields is a column of its own here
            if nested and deeper != 0 and (is_own or is_read):
                continue  # the column it lies in, or that lies in it, is asked whole
            named = _folded(column.path)[: len(asked.path)] == _folded(asked.path)
            if not (is_own or is_read or named) and question.kept.issuperset(ids):
                continue
            then = {id_: question.fields[id_].path[len(column.path) :] for id_ in ids if id_ in question.fields}
            now = names.now_if_read if is_read else names.now
            option = _Option(
                column=column,
                file_version=(file.file_major_version, file.file_minor_version),
                indices=tuple(file.column_indices[layout.places[part]] for part in (*column.parts_around, *column.parts)),
                current=is_read and deeper == 0 and ids <= read and not names.changed and all(id_ in now or then[id_] == path for id_, path in written.items()),
                names_unproved=any(id_ < 0 for id_, path in written.items() if path)
                or _renamed(written, then)
                or _renamed(written, now)
                or _packed_otherwise(column, file, layout, fields=question.fields),
            )
            if is_own and named:
                own.append((position, max(ids)))
            if is_own or is_read or named:
                found.append((position, option))
            else:
                others.append((position, ids, option))
    taken, unasked = _sorted_out(others, own, asked)
    absent = [asked] if there is None and files and not found else []
    return [*found, *taken], _names(unasked), _names(absent)


def _names_beneath(asked: _Column, there: _Column | None, question: _Question) -> _NamesBeneath:
    now = _inside(question.now, asked.path)
    then = _inside(question.fields, there.path) if there is not None else {}
    is_the_same = any(path == () == now.get(id_) for id_, path in then.items())
    now_if_read = now if is_the_same else {}
    return _NamesBeneath(now=now, now_if_read=now_if_read, changed=_renamed(then, now_if_read))


def _packed_otherwise(column: _Column, file: DataFile, layout: _Layout, *, fields: Mapping[int, _Field]) -> bool:
    """Whether the version has other fields in a packed struct of a column than the file, whose manifest entry names none of them."""
    if column.blob:
        return False  # its footer gives it another type than the schema does
    types = {file.fields[layout.places[part]]: layout.fields[part].type for part in column.parts}
    packed = {id_: type_ for id_, type_ in types.items() if type_ is not None and pa.types.is_struct(storage_type(type_))}
    return any(id_ in fields and fields[id_].type != type_ for id_, type_ in packed.items())


def _names(columns: Iterable[_Column]) -> frozenset[str]:
    return frozenset(".".join(column.path) for column in columns)


def _sorted_out(
    others: Iterable[tuple[int, frozenset[int], _Option]], own: Collection[tuple[int, int]], asked: _Column
) -> tuple[list[tuple[int, _Option]], list[_Column]]:
    """Of the columns that no name or id ties to the predicate's, return those that may stand in its place, and the rest."""
    taken: list[tuple[int, _Option]] = []
    left_out: list[_Column] = []
    for position, ids, option in others:
        column = option.column
        blanked = any(id_ < 0 for id_ in ids) and not column.blob
        may_be_it = _comparable(column, asked) or (blanked and _may_have_become(column.field.type, asked.field.type))
        if may_be_it and not _was_another(position, ids, own):
            taken.append((position, option))
        else:
            left_out.append(option.column)
    return taken, left_out


def _may_have_become(old: pa.DataType, new: pa.DataType) -> bool:
    """Whether Lance can have made one type of the other: a retype as its `is_upcast_downcast_impl` allows (v15.0.0), a struct any."""
    old, new = storage_type(old), storage_type(new)
    match old, new:
        case (pa.DictionaryType(), _):
            return _may_have_become(old.value_type, new)
        case (_, pa.DictionaryType()):
            return _may_have_become(old, new.value_type)
        case (pa.StructType(), pa.StructType()):
            return True
        case (pa.MapType(), pa.MapType()):
            return _may_have_become(old.key_type, new.key_type) and _may_have_become(old.item_type, new.item_type)
        case (pa.ListType() | pa.LargeListType() | pa.FixedSizeListType(), pa.ListType() | pa.LargeListType() | pa.FixedSizeListType()):
            return _may_have_become(old.value_type, new.value_type)
        case _:
            return bool(old == new) or any(holds(old) and holds(new) for holds in _FAMILIES)


def _was_another(position: int, ids: Iterable[int], own: Iterable[tuple[int, int]]) -> bool:
    """Whether a column was another one all along, given where the predicate's own parts stand and their largest ids.

    The position of the file matters: a file that rewrote the column after a rename shows the new name beside the old id.
    """
    least = min((id_ for id_ in ids if id_ >= 0), default=-1)
    return any(at == position or (at < position and top < least) for at, top in own)


def _choices(options: _Options, *, scanned: bool) -> list[tuple[int, ...]]:
    """Every way to take one option for each column, by position, but for what a scan of the version has read already."""
    said = [[scanned and (option is None or option.current) for option in found] for found in options]
    return [
        choice
        for choice in itertools.product(*(range(len(found)) for found in options))
        if not all(told[position] for told, position in zip(said, choice, strict=True))
    ]


def _numbered(options: _Options) -> list[tuple[tuple[int, int], _Option]]:
    """The options but for nulls, each with its column and its position there."""
    return [((at, position), option) for at, found in enumerate(options) for position, option in enumerate(found) if option is not None]


def _in_memory(group: Sequence[_Old], asked: Sequence[_Column], storage: dict[str, str] | None) -> lance.LanceDataset:
    """A table in memory with one fragment for each member of `group`, which names the columns of the data files themselves.

    Option `n` for column `m` is `c<m>_<n>`, inside a struct for each one it lies in. `p<m>` has the type of column `m` and
    no values. No row counts as deleted, and nothing is written to the store.
    """
    numbered = _numbered(group[0].options)
    schema = pa.schema(
        [
            *(_wrapped(f"c{at}_{position}", option.column) for (at, position), option in numbered),
            *(pa.field(f"p{at}", column.field.type, metadata=column.field.metadata) for at, column in enumerate(asked)),
        ]
    )
    tree = LanceSchema.from_pyarrow(schema).fields()
    ids = [
        tuple(_wrapped_parts(node, field, depth=len(option.column.around), stored=_stored_by(option.file_version)))
        for node, field, (_, option) in zip(tree, schema, numbered, strict=False)
    ]
    bases: dict[str, int] = {}
    fragments: list[FragmentMetadata] = []
    for number, old in enumerate(group):
        files = [
            DataFile(
                path=location.rpartition("/")[2],
                fields=list(own),
                column_indices=list(option.indices),
                file_major_version=option.file_version[0],
                file_minor_version=option.file_version[1],
                base_id=bases.setdefault(location.rpartition("/")[0], len(bases) + 1),
            )
            for (_, option), location, own in zip(numbered, old.files, ids, strict=True)
        ]
        fragments.append(FragmentMetadata(number, files, old.rows))
    places = [lance.DatasetBasePath(directory, f"b{number}", is_dataset_root=False, id=number) for directory, number in bases.items()]
    operation = lance.LanceOperation.Overwrite(schema, fragments, initial_bases=places)
    # Each commit to this address makes a table of its own (pylance 15.0.0).
    return lance.LanceDataset.commit("memory://old-columns", operation, storage_options=storage)


def _wrapped(name: str, column: _Column) -> pa.Field:
    """The column as the file stores it, in structs like those around it: a file records for each value which of them are null."""
    if not column.around:
        return column.field.with_name(name)
    field = column.field.with_name(_FIELD)
    for nullable in reversed(column.around[1:]):
        field = pa.field(_FIELD, pa.struct([field]), nullable=nullable)
    return pa.field(name, pa.struct([field]), nullable=column.around[0])


def _wrapped_parts(node: LanceField, field: pa.Field, *, depth: int, stored: _Stored) -> Iterator[int]:
    """Yield the ids that the parts of a wrapped column have in the in-memory table, those of the structs around it first."""
    for _ in range(depth):
        if stored.every_field:
            yield node.id()
        [node], [field] = node.children(), nested_fields(field)
    yield from _parts(node, field, stored)


def _spelled(options: _Options, asked: Sequence[_Column], predicate: str) -> dict[tuple[int, int], str]:
    """The SQL for each option, by column and position, cast to the type the predicate's column has now.

    Raises:
        _UnjudgedError: One cannot be cast, the predicate can miss a value that is cast, or nothing proves that a field
            beneath it has one name throughout.
    """
    spelled = {(at, position): f"p{at}" for at, found in enumerate(options) for position, option in enumerate(found) if option is None}
    for (at, position), option in _numbered(options):
        if option.names_unproved:
            raise _UnjudgedError("a field beneath an old column was renamed after its file was written, or lost its id to an update in place")
        if not _comparable(option.column, asked[at]):
            raise _UnjudgedError("an old value of the column cannot be cast to its type")
        sql = ".".join([f"c{at}_{position}", *(_FIELD for _ in option.column.around)])
        if _alike(option.column, asked[at]) or _only_gained_digits(option.column.field.type, asked[at].field.type):
            spelled[at, position] = sql
            continue
        if misses_cast_values(predicate, option.column.field.type, asked[at].field.type):
            raise _UnjudgedError("the predicate can miss an old value of the column that is cast to its type")
        spelled[at, position] = f"try_cast_to_type({sql}, p{at})"
    return spelled


def _only_gained_digits(old: pa.DataType, new: pa.DataType) -> bool:
    """Whether every value of one decimal type is the same in the other."""
    if not (pa.types.is_decimal(old) and pa.types.is_decimal(new)):
        return False
    return bool(new.scale >= old.scale and new.precision - new.scale >= old.precision - old.scale)


def _gained_at_most(old: pa.DataType | None, new: pa.DataType | None) -> bool:
    """Whether two types are equal but for fields that only the new one has. Lance finds a field by its name in exact case."""
    match old, new:
        case (pa.StructType(), pa.StructType()):
            return all((at := new.get_field_index(field.name)) >= 0 and _gained_at_most(field.type, new.field(at).type) for field in old)
        case (pa.ListType(), pa.ListType()) | (pa.LargeListType(), pa.LargeListType()):
            return _gained_at_most(old.value_type, new.value_type)
        case (pa.MapType(), pa.MapType()):
            return _gained_at_most(old.key_type, new.key_type) and _gained_at_most(old.item_type, new.item_type)
        case _:
            return bool(old == new)


def _alike(column: _Column, asked: _Column) -> bool:
    """Whether two columns have one type. The footer gives a blob another type than the schema of the table does."""
    return column.blob == asked.blob and (column.blob or bool(column.field.type == asked.field.type))


def _comparable(column: _Column, asked: _Column) -> bool:
    """Whether the values of a column have the type of another one, or Lance can cast them to it."""
    if _alike(column, asked):
        return True
    # Lance casts a list to a text such as `[a]`, which no predicate on the text matches, and reads a blob as a struct (pylance 15.0.0).
    if any(_is_nested(each) or each.blob for each in (column, asked)):
        return False
    return _casts(column.field.type, asked.field.type)


def _is_nested(column: _Column) -> bool:
    """Whether a column has fields of its own beneath it, which a blob's descriptor is not."""
    return not column.blob and bool(pa.types.is_nested(storage_type(column.field.type)))


@functools.lru_cache(maxsize=1024)
def _casts(old: pa.DataType, new: pa.DataType) -> bool:
    """Whether Lance can plan a cast from one type to another, which reads nothing."""
    schema = pa.schema([pa.field("c", old), pa.field("p", new)])
    table = lance.LanceDataset.commit("memory://casts", lance.LanceOperation.Overwrite(schema, []))
    try:
        return table.scanner(columns={"cast": "try_cast_to_type(c, p)"}).projected_schema is not None
    except ValueError:
        return False


def _matching(table: lance.LanceDataset, wheres: Sequence[str]) -> set[int]:
    """The ids of the fragments of an in-memory table with a row that matches one of the filters."""
    sql = " OR ".join(f"({where})" for where in wheres)
    try:
        [built] = refuse_unbounded_expressions([("predicate", sql)])
        batches = matching_rows(table, sql, built, with_row_address=True)
        # The upper half of a row's address is its fragment's id.
        return {int(fragment_id) for batch in batches for fragment_id in numpy.unique(batch.column("_rowaddr").to_numpy() >> 32)}
    except InvalidInputError:  # together they may pass a bound that each keeps
        if len(wheres) == 1:
            raise
        return {*_matching(table, wheres[::2]), *_matching(table, wheres[1::2])}


def _locations(version: lance.LanceDataset, ref: str | None) -> Callable[[DataFile], str]:
    """Return what tells where a data file of the version is, spelled as Lance lists the files of the table."""
    bases = {int(base_id): base for base_id, base in version.base_paths().items()}
    own = f"{branch_layout.ref_root(str(version.uri), ref)}/data"

    def locate(file: DataFile) -> str:
        if file.base_id is None:
            return f"{own}/{file.path}"
        base = bases[file.base_id]
        directory = str(base.path).rstrip("/")
        return f"{directory}/data/{file.path}" if base.is_dataset_root else f"{directory}/{file.path}"

    return locate


def _folded(path: _Path) -> _Path:
    return tuple(part.casefold() for part in path)


def _at[Found: (_Column, _Field)](among: Iterable[Found], path: _Path) -> Found | None:
    """The column or field at a path, spelled exactly or else in any case, as Lance finds a name."""
    folded = _folded(path)
    spelled_alike = [found for found in among if _folded(found.path) == folded]
    return next((found for found in spelled_alike if found.path == path), spelled_alike[0] if spelled_alike else None)


def _inside(fields: Mapping[int, _Field], above: _Path) -> dict[int, _Path]:
    """The paths beneath the field at a path, by id. That field itself has the empty one."""
    depth = len(above)
    return {id_: field.path[depth:] for id_, field in fields.items() if field.path[:depth] == above}


def _renamed(then: Mapping[int, _Path], now: Mapping[int, _Path]) -> bool:
    """Whether an id that is beneath a column in both has another path there. Lance finds such a field by its name in exact case."""
    return any(now.get(id_, path) != path for id_, path in then.items())


def _schema_of(version: lance.LanceDataset) -> _Schema:
    tree, schema = version.lance_schema.fields(), list(version.schema)
    fields = {found.id: found for node, field in zip(tree, schema, strict=True) for found in _fields(node, field, ())}
    packed = packs_at_2_0 if version.data_storage_version == "2.0" else packs
    return _Schema(columns=tuple(_columns(tree, schema, _Stored(every_field=True, packed=packed))), fields=fields)


def _fields(node: LanceField, field: pa.Field | None, above: _Path) -> Iterator[_Field]:
    """Yield a field and every field beneath it."""
    path = (*above, node.name())
    yield _Field(id=node.id(), path=path, type=None if field is None else field.type)
    for child, inner in _beneath(node, field):
        yield from _fields(child, inner, path)


def _beneath(node: LanceField, field: pa.Field | None) -> list[tuple[LanceField, pa.Field | None]]:
    """The fields beneath one, each with its Arrow field, or without one where Lance nests them otherwise than Arrow."""
    children = node.children()
    inner = nested_fields(field) if field is not None else []
    return list(zip(children, inner, strict=True)) if len(inner) == len(children) else [(child, None) for child in children]


class _Stored(BaseModel):
    """Which fields have a part of their own. A blob and a packed struct have one, and nothing beneath them has (pylance 15.0.0)."""

    model_config = ConfigDict(frozen=True)

    #: Whether fields with others beneath them have one too, as at file version 2.0.
    every_field: bool
    packed: Callable[[pa.Field], bool]

    def packs(self, field: pa.Field) -> bool:
        return bool(pa.types.is_struct(storage_type(field.type))) and not _is_blob(field) and self.packed(field)


def _stored_by(file_version: tuple[int, int]) -> _Stored:
    at_2_0 = file_version == (2, 0)
    return _Stored(every_field=at_2_0, packed=packs_at_2_0 if at_2_0 else packs)


def _is_blob(field: pa.Field) -> bool:
    return is_blob_field(field) or bool((field.metadata or {}).get(LEGACY_MARK.encode()) == b"true")


def _parts(node: LanceField, field: pa.Field | None, stored: _Stored) -> Iterator[int]:
    """Yield the ids of the parts that a field is stored in."""
    children = _beneath(node, field)
    if not children or (field is not None and (_is_blob(field) or stored.packs(field))):
        yield node.id()
        return
    if stored.every_field:
        yield node.id()
    for child, inner in children:
        yield from _parts(child, inner, stored)


def _layout_of(schema: pa.Schema, stored: _Stored) -> _Layout:
    tree = LanceSchema.from_pyarrow(schema).fields()
    parts = itertools.chain.from_iterable(_parts(node, field, stored) for node, field in zip(tree, schema, strict=True))
    return _Layout(
        columns=tuple(_columns(tree, list(schema), stored)),
        fields={found.id: found for node, field in zip(tree, schema, strict=True) for found in _fields(node, field, ())},
        places={part: place for place, part in enumerate(parts)},
    )


def _columns(tree: Sequence[LanceField], schema: Sequence[pa.Field], stored: _Stored, *, outer: _Column | None = None) -> Iterator[_Column]:
    """Yield each column and each field that is reached from one through structs that are not packed."""
    for node, field in zip(tree, schema, strict=True):
        column = _Column(
            path=(*outer.path, field.name) if outer is not None else (field.name,),
            field=field,
            blob=_is_blob(field),
            opened=bool(pa.types.is_struct(storage_type(field.type))) and not _is_blob(field) and not stored.packs(field),
            parts=tuple(_parts(node, field, stored)),
            around=(*outer.around, outer.field.nullable) if outer is not None else (),
            parts_around=(*outer.parts_around, *outer.parts[: int(stored.every_field)]) if outer is not None else (),
        )
        yield column
        if column.opened:
            yield from _columns(node.children(), nested_fields(field), stored, outer=column)

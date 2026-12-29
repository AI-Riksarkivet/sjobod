"""The `lance-encoding:*` knobs of a table: judged before a commit, and stamped on the fields each one acts on.

Lance reads these knobs from field metadata on every later write and does not check them at commit. A bad compression
scheme makes every later append fail, a bad `dict-size-ratio` panics, and other bad values are ignored (pylance 13). So a
value Lance cannot honour is refused 400 before anything is written. The knobs and the types they act on follow
`lance_docs/lance/format/file/encoding.md`, and measurement where pylance 13 acts on more types than it lists.
"""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Final

import pyarrow as pa
from lance_namespace import InvalidInputError
from pydantic import BaseModel, ConfigDict

from catalog.core import blobs
from catalog.core.arrow_fields import fields_within


if TYPE_CHECKING:
    import lance
    from lance.lance.schema import LanceField


PREFIX = "lance-encoding:"
_PACKED = PREFIX + "packed"
#: The keys that make Lance pack a struct. It still obeys the older one, which has no prefix (pylance 15.0.0).
PACKED_KEYS = (_PACKED, "packed")
#: The keys refused whatever their value, each with the reason.
_REFUSED: Final[frozendict[str, str]] = frozendict(
    {
        PREFIX + "structural-encoding": "a forced layout overrides Lance's own choice on every later write to the table",
        **dict.fromkeys(PACKED_KEYS, "Lance can answer a read of one field of a packed struct with another field's values, so no field may have the key"),
    }
)
#: The levels zstd takes; no other scheme takes one.
_ZSTD_LEVELS = range(23)
#: The numbers Rust's `str::parse` reads. Python's `int` and `float` accept more, such as `1_0` and `inf`. An integer holds
#: the digits of an i64 at most, since Python's `int` raises past 4,300 digits.
_INTEGER = re.compile(r"[+-]?[0-9]{1,19}")
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_EXTENSION_NAME = "ARROW:extension:name"
#: The values of `PACKED_KEYS` that Lance reads as true, in any case.
_PACKING = frozenset({"true", "1", "yes", "on"})
#: A blob column's placement thresholds, each a non-negative integer that fits 64 bits. Lance answers a bad one on write
#: with an `OSError`, which would be a 500.
_BLOB_THRESHOLDS = frozenset({PREFIX + "blob-inline-size-threshold", PREFIX + "blob-dedicated-size-threshold"})
_UNSIGNED = re.compile(r"[0-9]{1,20}")
_USIZE_MAX = 2**64 - 1
_I64_MAX = 2**63 - 1


class Knob(BaseModel):
    """One `lance-encoding:*` knob."""

    model_config = ConfigDict(frozen=True)

    accepts: Callable[[str], bool]
    #: The accepted values in words, for a refusal.
    expected: str
    #: Whether the knob has an effect on a field of this type.
    acts_on: Callable[[pa.DataType], bool]
    #: For a compression level, the scheme knob that must be zstd beside it.
    level_of: str | None = None


def _is_leaf(dtype: pa.DataType) -> bool:
    return not pa.types.is_nested(dtype)


def _is_dictionary_leaf(dtype: pa.DataType) -> bool:
    return _is_leaf(dtype) and not pa.types.is_boolean(dtype)


def _is_split_leaf(dtype: pa.DataType) -> bool:
    return any(is_numeric(dtype) for is_numeric in (pa.types.is_integer, pa.types.is_floating, pa.types.is_temporal)) and dtype.bit_width in (32, 64)


def _is_varying_leaf(dtype: pa.DataType) -> bool:
    """Whether the values of `dtype` vary in length: text and bytes.

    `encoding.md` lists fixed-width values for the chunk size too, but pylance 15.0.0 writes those the same with any size.
    """
    predicates = (pa.types.is_string, pa.types.is_large_string, pa.types.is_string_view)
    return any(is_varying(dtype) for is_varying in (*predicates, pa.types.is_binary, pa.types.is_large_binary, pa.types.is_binary_view))


def _choice(values: Iterable[str], acts_on: Callable[[pa.DataType], bool]) -> Knob:
    allowed = frozenset(values)
    return Knob(accepts=allowed.__contains__, expected=f"one of {sorted(allowed)}", acts_on=acts_on)


def _is_integer(value: str) -> bool:
    return _INTEGER.fullmatch(value) is not None


def _is_divisor(value: str) -> bool:
    return _is_integer(value) and int(value) > 1


def _is_chunk_size(value: str) -> bool:
    # Lance reads 0 and a negative number as the smallest chunk, and skips a value past an i64 (pylance 15.0.0).
    return _is_integer(value) and 1 <= int(value) <= _I64_MAX


def _decimal(value: str) -> float | None:
    return float(value) if _DECIMAL.fullmatch(value) else None


def _is_ratio_from_zero(value: str) -> bool:
    ratio = _decimal(value)
    return ratio is not None and 0.0 <= ratio <= 1.0


def _is_ratio_above_zero(value: str) -> bool:
    ratio = _decimal(value)
    return ratio is not None and 0.0 < ratio <= 1.0


#: Every knob a create may set. The schemes are the ones Lance's encoder knows, spelled in lower case only.
_KNOBS: Final[frozendict[str, Knob]] = frozendict(
    {
        "compression": _choice(("none", "fsst", "lz4", "zstd"), _is_leaf),
        "compression-level": Knob(accepts=_is_integer, expected="an integer of at most 19 digits", acts_on=_is_leaf, level_of="compression"),
        "general": _choice(("off", "on"), _is_leaf),
        "rle-threshold": Knob(accepts=_is_ratio_from_zero, expected="a decimal from 0 to 1", acts_on=_is_dictionary_leaf),
        "dict-divisor": Knob(accepts=_is_divisor, expected="an integer greater than 1", acts_on=_is_dictionary_leaf),
        "dict-size-ratio": Knob(accepts=_is_ratio_above_zero, expected="a decimal above 0 and at most 1", acts_on=_is_dictionary_leaf),
        "dict-values-compression": _choice(("none", "lz4", "zstd"), _is_dictionary_leaf),
        "dict-values-compression-level": Knob(
            accepts=_is_integer, expected="an integer of at most 19 digits", acts_on=_is_dictionary_leaf, level_of="dict-values-compression"
        ),
        "bss": _choice(("off", "on", "auto"), _is_split_leaf),
        "minichunk-size": Knob(accepts=_is_chunk_size, expected=f"a number of bytes from 1 to {_I64_MAX}", acts_on=_is_varying_leaf),
    }
)


def packs(field: pa.Field) -> bool:
    """Whether a 2.1 or 2.2 file holds the struct `field` as one packed column."""
    metadata = field.metadata or {}
    return any(metadata.get(key.encode(), b"").decode(errors="replace").lower() in _PACKING for key in PACKED_KEYS)


def packs_at_2_0(field: pa.Field) -> bool:
    """Whether a 2.0 file holds the struct `field` as one packed column: any value of the prefixed key does it, `false` included."""
    return _PACKED.encode() in (field.metadata or {}) or packs(field)


def _judge(key: str, value: str, encoding: Mapping[str, str]) -> None:
    """Refuse a knob whose value Lance cannot honour; `encoding` holds the knobs set beside it.

    Raises:
        InvalidInputError: The key or its value is not accepted.
    """
    if (reason := _REFUSED.get(key)) is not None:
        raise InvalidInputError(f"{key} is not accepted: {reason}")
    if key in _BLOB_THRESHOLDS:
        if _UNSIGNED.fullmatch(value) is None or int(value) > _USIZE_MAX:
            raise InvalidInputError(f"{key}={value!r} is not accepted: Lance takes a non-negative integer")
        return
    knob = _KNOBS[key.removeprefix(PREFIX)]
    if not knob.accepts(value):
        raise InvalidInputError(f"{key}={value!r} is not accepted: Lance takes {knob.expected}")
    if knob.level_of is not None:
        scheme = PREFIX + knob.level_of
        if encoding.get(scheme) != "zstd":
            raise InvalidInputError(f"{key} is accepted only beside {scheme}=zstd: no other scheme takes a level")
        if int(value) not in _ZSTD_LEVELS:
            raise InvalidInputError(f"{key}={value!r} is not accepted: zstd takes a level from 0 to 22")


def _is_judged(key: str) -> bool:
    return key in _REFUSED or key in _BLOB_THRESHOLDS or (key.startswith(PREFIX) and key.removeprefix(PREFIX) in _KNOBS)


def require_valid_encoding(properties: Mapping[str, str] | None) -> dict[str, str]:
    """The `lance-encoding:*` knobs among a create's `properties`.

    Raises:
        InvalidInputError: A knob is unknown or has a value Lance cannot honour. Unknown knobs are refused because Lance
            reads a misspelt one as absent. A blob threshold is refused here too: it belongs on its own field.
    """
    if properties is None:
        return {}
    encoding = {key: value for key, value in properties.items() if key.startswith(PREFIX)}
    for key, value in encoding.items():
        if key not in _REFUSED and key.removeprefix(PREFIX) not in _KNOBS:
            raise InvalidInputError(f"{key} is not an encoding knob Lance defines; the knobs are {sorted(PREFIX + name for name in _KNOBS)}")
        _judge(key, value, encoding)
    return encoding


def _judged_keys(metadata: Mapping[str, str]) -> dict[str, str]:
    return {key: value for key, value in metadata.items() if _is_judged(key)}


def require_valid_field_encoding(schema: pa.Schema) -> None:
    """Refuse a payload field, at any depth, holding a knob or blob threshold Lance cannot honour.

    Any other `lance-encoding:` key on a field is left to Lance, the blob-v1 marker `lance-encoding:blob` among them.

    Raises:
        InvalidInputError: A field holds such a value.
    """
    for field in fields_within(schema):
        encoding = _judged_keys({key.decode(errors="replace"): value.decode(errors="replace") for key, value in (field.metadata or {}).items()})
        for key, value in encoding.items():
            _judge(key, value, encoding)


class _HeldField(BaseModel):
    """A field of a version, at any depth, with the metadata Lance holds for it."""

    #: A rename keeps it and a re-type replaces it.
    id: int
    path: str
    metadata: dict[str, str]
    #: The ids of the fields directly beneath it.
    children: frozenset[int]

    @property
    def packing_key(self) -> str | None:
        """The one of `PACKED_KEYS` the field holds, whatever its value."""
        return next((key for key in PACKED_KEYS if key in self.metadata), None)


def _held_fields(dataset: lance.LanceDataset) -> Iterator[_HeldField]:
    """Every field of the version. The Arrow schema is not read: one with a wrong extension name cannot be."""

    def visit(field: LanceField, parent: str) -> Iterator[_HeldField]:
        path = f"{parent}{field.name()}"
        # pylance's stub does not declare `LanceField.metadata`.
        held = getattr(field, "metadata", None)
        if not isinstance(held, dict):
            raise TypeError(f"pylance answered the metadata of field {path!r} as {type(held).__name__}, not a dict")
        beneath = field.children()
        metadata = {str(key): str(value) for key, value in held.items()}
        yield _HeldField(id=field.id(), path=path, metadata=metadata, children=frozenset(child.id() for child in beneath))
        for child in beneath:
            yield from visit(child, f"{path}.")

    for field in dataset.lance_schema.fields():
        yield from visit(field, "")


def packed_fields(dataset: lance.LanceDataset) -> list[str]:
    """The paths of the fields that hold one of `PACKED_KEYS`, whatever its value. A Blob v2 column holds it in its data files alone."""
    return [field.path for field in _held_fields(dataset) if field.packing_key is not None]


#: The metadata keys by which Lance reads what a file holds, not only by which it writes the next one. After a change of
#: one the rows already written read as null, or fail to read (pylance 15.0.0, files at 2.0, 2.1 and 2.2). `PACKED_KEYS`
#: change a read too, and are not here because no field may be given one at all: only taking one away is judged beside these.
_LAYOUT_KEYS = frozenset({blobs.LEGACY_MARK, _EXTENSION_NAME})
#: The extension types Lance stores in a form of its own. Any other name is a label to it.
_STORED_EXTENSIONS = frozenset({blobs.BLOB_V2_EXTENSION_NAME, "lance.json", "arrow.json"})


def _layout(field: _HeldField) -> dict[str, str]:
    """The metadata by which Lance reads the field's values."""
    layout = {key: value for key, value in field.metadata.items() if key in _LAYOUT_KEYS}
    if layout.get(_EXTENSION_NAME) not in _STORED_EXTENSIONS:
        layout.pop(_EXTENSION_NAME, None)
    return layout


def _data_files(dataset: lance.LanceDataset) -> dict[str, frozenset[int]]:
    """The field ids each data file lists, by the file's path."""
    return {file.path: frozenset(file.fields) for fragment in dataset.get_fragments() for file in fragment.data_files()}


def _refuse_a_layout_the_files_do_not_have(before: lance.LanceDataset, after: lance.LanceDataset) -> None:
    """Refuse a layout key that is added or given another value, and a packing taken away from a struct whose files have it.

    Taking a key away repairs a table whose files never had that layout. Lance refuses it itself over packed files at 2.1
    and later, and commits it over packed 2.0 files, which it cannot read without the key (pylance 15.0.0).
    """
    held = {field.id: field for field in _held_fields(before)}
    changed: dict[str, str] = {}
    unpacked: dict[str, _HeldField] = {}
    for field in _held_fields(after):
        if (was := held.get(field.id)) is None:
            continue
        if keys := _layout(field).items() - _layout(was).items():
            changed[field.path] = min(key for key, _ in keys)
        elif was.packing_key is not None and field.packing_key is None:
            unpacked[field.path] = was
    if not changed and not unpacked:
        return
    # A commit that replaces every file has written the rows anew.
    earlier = _data_files(before)
    kept = [fields for path, fields in _data_files(after).items() if path in earlier]
    for path, was in unpacked.items():
        # A file lists a struct it packs without the struct's fields, whatever the key's value and the file version.
        if any(was.id in fields and was.children and was.children.isdisjoint(fields) for fields in kept):
            raise InvalidInputError(
                f"{was.packing_key} cannot be taken away from column {path!r} while the table holds rows packed under it: Lance reads none of them "
                "without the key; copy what it still reads to a new table, then drop the column"
            )
    if changed and kept:
        path, key = next(iter(changed.items()))
        raise InvalidInputError(
            f"{key} cannot change on column {path!r} once the table holds rows: Lance would no longer read the rows "
            "already written; create a table with it and copy the rows there"
        )


def require_no_new_invalid_encoding(before: lance.LanceDataset | None, after: lance.LanceDataset) -> None:
    """Refuse the uncommitted version `after` when it adds or changes a knob to a value Lance cannot honour.

    A knob a field already held in `before` is not judged again, so a table with a bad one still takes other commits. One of
    `PACKED_KEYS` is, so a version passes only when no field has it.

    Raises:
        InvalidInputError: A knob or blob threshold the commit adds or changes is not accepted, a field of `after` has one of
            `PACKED_KEYS`, or the commit changes how Lance reads a field whose rows it keeps.
    """
    if before is not None:
        _refuse_a_layout_the_files_do_not_have(before, after)
    held = {field.id: field.metadata for field in _held_fields(before)} if before is not None else {}
    for field in _held_fields(after):
        encoding = _judged_keys(field.metadata)
        was = held.get(field.id, {})
        for key, value in encoding.items():
            # A delete or an update on a packed struct finds its rows by another field's values, so it changes the wrong ones.
            if key in PACKED_KEYS or was.get(key) != value:
                _judge(key, value, encoding)


def _stamped(field: pa.Field, encoding: Mapping[str, str]) -> pa.Field:
    # Lance reads a knob from the leaf's own metadata, never its parent's, and none within a fixed-size list. Maps are left
    # alone: what Lance does with a knob there is unknown.
    dtype = field.type
    if pa.types.is_struct(dtype):
        dtype = pa.struct([_stamped(child, encoding) for child in dtype])
    elif pa.types.is_list(dtype):
        dtype = pa.list_(_stamped(dtype.value_field, encoding))
    elif pa.types.is_large_list(dtype):
        dtype = pa.large_list(_stamped(dtype.value_field, encoding))
    knobs = {key: value for key, value in encoding.items() if _KNOBS[key.removeprefix(PREFIX)].acts_on(dtype)}
    stamped = field.with_type(dtype)
    return stamped.with_metadata({**(field.metadata or {}), **knobs}) if knobs else stamped


def stamp_encoding(table: pa.Table, properties: Mapping[str, str] | None) -> pa.Table:
    """`table` with each `lance-encoding:*` property stamped on the fields it acts on.

    Raises:
        InvalidInputError: A property is not accepted (`require_valid_encoding`).
    """
    encoding = require_valid_encoding(properties)
    if not encoding:
        return table
    schema = pa.schema([_stamped(field, encoding) for field in table.schema], metadata=table.schema.metadata)
    return pa.Table.from_arrays(table.columns, schema=schema)

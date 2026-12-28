"""Refuses a merge that Lance commits without an error but matches or stores wrongly, before Lance runs it."""

from collections.abc import Iterable

import pyarrow as pa
from lance_namespace import InvalidInputError

from catalog.core.arrow_fields import fields_within
from catalog.core.expression_bounds import unquoted_path
from catalog.core.scan_bounds import columns_at


__all__ = ["nulled_beneath_null_structs", "refuse_a_misread_key", "refuse_partial_values"]


def refuse_a_misread_key(table: pa.Schema, sent: pa.Schema, on: Iterable[str]) -> None:
    """Refuse a merge on a key that Lance would match by other values, or never.

    Raises:
        InvalidInputError: A column of the key is one of these.
    """
    for key in on:
        path = unquoted_path(key)
        last = path.rpartition(".")[2]
        # Lance finds the field in any case and then compares the columns that have its last name (pylance 15.0.0, fixed in
        # v16.0.0-rc.3).
        if path != last and path not in table.names and (compared := columns_at(table, [last])) and columns_at(sent, [last]):
            raise InvalidInputError(
                f"merge_insert cannot match on {path!r} while the table has a column {compared[0]!r}, whose values Lance would compare instead: "
                "match on columns that are not fields of a struct"
            )
        # Lance compares the text sent with the bytes stored, so no row matches (pylance 15.0.0, fixed in v17.0.0-beta.6).
        if any(isinstance(field.type, pa.JsonType) for field in fields_within(table.field(name) for name in columns_at(table, [path]))):
            raise InvalidInputError(f"merge_insert cannot match on {path!r}, which holds JSON, and Lance would find no row equal: match on another column")


def refuse_partial_values(table: pa.Schema, rows: pa.Table) -> None:
    """Refuse rows with only some fields of a struct, where Lance could store them wrongly.

    Which stored rows they meet is not asked, so some rows that Lance would store right are refused too.

    Raises:
        InvalidInputError: Such a struct is null in a row, lacks a required field, or lies in a map.
    """
    for name in rows.column_names:
        if name in table.names:
            _refuse_partial(rows.column(name), table.field(name).type, name)


def _refuse_partial(values: pa.ChunkedArray, held: pa.DataType, path: str) -> None:
    """Judge the values at `path`, which are null too where a struct around them is. Lance itself refuses a partial list."""
    if pa.types.is_map(values.type) and pa.types.is_map(held):
        # No read of the column works after that (pylance 15.0.0, fixed in v17.0.0-beta.6).
        if _leaves_out_a_field(values.type, held):
            raise InvalidInputError(
                f"merge_insert cannot store {path!r} from maps that leave out some fields of a struct in them: send every field of the struct"
            )
        return
    if not (pa.types.is_struct(values.type) and pa.types.is_struct(held)):
        return
    given = {field.name for field in values.type}
    left_out = [field for field in held if field.name not in given]
    # Over a null struct the field has no value, and no read of the column works (pylance 15.0.0, fixed in v17.0.0-beta.6).
    if required := [field.name for field in left_out if not field.nullable]:
        raise InvalidInputError(
            f"merge_insert cannot store {path!r} from rows that leave out its required field {required[0]!r}: send every field of the struct"
        )
    # Lance keeps the fields left out, and with them the struct (pylance 15.0.0, fixed in v17.0.0-beta.6).
    if left_out and values.null_count:
        raise InvalidInputError(
            f"merge_insert cannot store {path!r} from rows that leave out some of its fields while one of them has it null: send every field of the struct"
        )
    for field, child in zip(values.type, values.flatten(), strict=True):
        if (index := held.get_field_index(field.name)) >= 0:
            _refuse_partial(child, held.field(index).type, f"{path}.{field.name}")


def _leaves_out_a_field(sent: pa.DataType, held: pa.DataType) -> bool:
    if pa.types.is_map(sent) and pa.types.is_map(held):
        return _leaves_out_a_field(sent.key_type, held.key_type) or _leaves_out_a_field(sent.item_type, held.item_type)
    if not (pa.types.is_struct(sent) and pa.types.is_struct(held)):
        return False
    given = {field.name: field.type for field in sent}
    return any(field.name not in given or _leaves_out_a_field(given[field.name], field.type) for field in held)


def nulled_beneath_null_structs(rows: pa.Table) -> pa.Table:
    """Make the fields of every null struct null too.

    A filter of a merge reads what lies beneath a null struct (pylance 15.0.0, fixed in v17.0.0-beta.6).
    """
    for position, field in enumerate(rows.schema):
        if pa.types.is_struct(field.type):
            chunks = [_nulled_beneath(chunk) for chunk in rows.column(position).chunks]
            rows = rows.set_column(position, field, pa.chunked_array(chunks, type=field.type))
    return rows


def _nulled_beneath(array: pa.Array) -> pa.Array:
    if not isinstance(array, pa.StructArray) or not array.type.num_fields:
        return array
    return pa.StructArray.from_arrays([_nulled_beneath(child) for child in array.flatten()], fields=list(array.type), mask=array.is_null())

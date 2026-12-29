"""The fields beneath an Arrow field, those that an extension type hides among them.

Lance stores an extension type as its storage type and gives every field in it an id, so what is judged of a struct's
fields is judged of these too.
"""

from collections.abc import Iterable, Iterator

import pyarrow as pa


__all__ = ["children", "field_at", "fields_within", "storage_array", "storage_type"]


def storage_type(data_type: pa.DataType) -> pa.DataType:
    """The type `data_type` is stored as: itself, unless it is an extension type."""
    while isinstance(data_type, pa.BaseExtensionType):
        data_type = data_type.storage_type
    return data_type


def storage_array(array: pa.Array) -> pa.Array:
    """The values of `array` as they are stored: itself, unless it is of an extension type."""
    while isinstance(array, pa.ExtensionArray):
        array = array.storage
    return array


def children(data_type: pa.DataType) -> list[pa.Field]:
    """The fields directly beneath `data_type`: of a struct, a list or a map, also as the storage of an extension type."""
    stored = storage_type(data_type)
    return [stored.field(index) for index in range(stored.num_fields)]


def fields_within(fields: Iterable[pa.Field]) -> Iterator[pa.Field]:
    """Each of `fields`, followed by every field beneath it at any depth."""
    for field in fields:
        yield field
        yield from fields_within(children(field.type))


def field_at(schema: pa.Schema, path: str) -> pa.Field | None:
    """The field at the dotted `path`, through structs alone, or `None` where the schema has none."""
    head, *rest = path.split(".")
    if head not in schema.names:
        return None
    field = schema.field(head)
    for name in rest:
        stored = storage_type(field.type)
        if not pa.types.is_struct(stored) or stored.get_field_index(name) < 0:
            return None
        field = stored.field(name)
    return field

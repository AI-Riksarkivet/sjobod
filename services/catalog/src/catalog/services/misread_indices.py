"""Refuses the indexes that Lance builds without an error and then answers queries from wrongly, or can no longer update."""

import lance
from lance_namespace import InvalidInputError

from catalog.services.client_fragments import FieldShape, field_shapes


__all__ = ["refuse_new_misread_indices"]


def refuse_new_misread_indices(before: lance.LanceDataset | None, after: lance.LanceDataset, *, door: str) -> None:
    """Refuse a version with an index that Lance misreads, unless the version before it, `None` for none, had it already.

    Raises:
        InvalidInputError: There is such an index.
    """
    if not (misread := _misread(after)):
        return
    held = {} if before is None else _misread(before)
    for name, why in misread.items():
        if name not in held:
            raise InvalidInputError(f"{door} leaves the index {name!r} on {why}")


def _misread(table: lance.LanceDataset) -> dict[str, str]:
    """By the name of each misread index, the field it is on, what is wrong with it and what to do."""
    found: dict[str, str] = {}
    shapes: dict[int, FieldShape] | None = None
    for index in table.describe_indices():
        shapes = field_shapes(table) if shapes is None else shapes
        for field in index.fields:
            if (shape := shapes.get(field)) is not None and (why := _why_misread(index.index_type, shape)) is not None:
                found[index.name] = f"{shape.path!r}, {why}"
    return found


def _why_misread(index_type: str, field: FieldShape) -> str | None:
    if index_type == "Fm" and field.nullable:
        # Such an index answers `NOT contains(...)` with the rows that hold null too (pylance 15.0.0, fixed in v17.0.0-beta.6).
        return "which may hold null, and a query through it would answer the null rows too: index a column that is not nullable"
    if field.type == "null":
        # Such an index answers `IS NULL` with no row (pylance 15.0.0, fixed in v16.0.0-rc.3).
        return "whose type is null, and a query for null through it would find no row: give the column a type first"
    if field.parent is not None and field.path.casefold().startswith("null."):
        # Lance reads the unquoted `null.x`, in any case, as SQL's null when it builds or updates the index, which then
        # answers `IS NULL` with every row (pylance 15.0.0, fixed in v17.0.0-beta.6).
        return "which lies in a column named null, and a query through it would take every value for null: give that column another name"
    return None

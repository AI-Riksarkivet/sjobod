"""Whether a text column holds the text a caller searches for, in any case."""

from sqlalchemy import SQLColumnExpression, Text, bindparam, func
from sqlalchemy.sql.elements import ColumnElement


def holds_text(field: SQLColumnExpression[str | None], searched: str) -> ColumnElement[bool]:
    """Whether `field` holds `searched`, in any case. NULL where the field is.

    Both are folded in the database's collation: under a column's own `COLLATE "C"`, `lower` folds ASCII only.
    """
    wanted = func.lower(bindparam("searched", searched, type_=Text, unique=True))
    return func.strpos(func.lower(field.collate("default")), wanted) > 0

"""Whether a text column holds the text a caller searches for, in any case."""

from typing import Final

from sqlalchemy import SQLColumnExpression, Text, bindparam, func
from sqlalchemy.sql.elements import ColumnElement


#: Folds every letter Unicode pairs, and is built into the server (Postgres 17 and later). The locale the database was
#: created with is not relied on: under `C`, `lower` folds ASCII only.
_FOLDED_BY: Final = "pg_c_utf8"


def holds_text(field: SQLColumnExpression[str | None], searched: str) -> ColumnElement[bool]:
    """Whether `field` holds `searched`, in any case. NULL where the field is."""
    wanted = func.lower(bindparam("searched", searched, type_=Text, unique=True).collate(_FOLDED_BY))
    return func.strpos(func.lower(field.collate(_FOLDED_BY)), wanted) > 0

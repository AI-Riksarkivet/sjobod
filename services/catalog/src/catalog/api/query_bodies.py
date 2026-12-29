"""The bodies of the doors that query a table, refused when they hold two options of which Lance would read one.

Lance drops the other, so a caller would be answered 200 for another question than the one sent (pylance 15.0.0).
"""

from typing import Annotated, Final

from lance_namespace import AnalyzeTableQueryPlanRequest, ExplainTableQueryPlanRequest, InvalidInputError, QueryTableRequest
from pydantic import AfterValidator, BaseModel

from catalog.core.query_bounds import DEFAULT_VECTOR_COLUMN
from catalog.core.text_query_bounds import text_queries


__all__ = ["AnalyzeBody", "ExplainBody", "QueryBody", "columns_named"]


#: The kinds of text query, of which one query holds exactly one.
_TEXT_QUERY_KINDS: Final = ("match", "phrase", "boost", "multi_match", "boolean")


def _require_one_of(options: BaseModel | None, names: tuple[str, ...], *, within: str) -> None:
    given = [name for name in names if getattr(options, name, None) is not None]
    if len(given) > 1:
        raise InvalidInputError(f"{within} holds {' and '.join(map(repr, given))}, and a query reads only one of them; send one")


def columns_named(query: QueryTableRequest | AnalyzeTableQueryPlanRequest) -> list[str]:
    """The paths of the columns `query` names outside its expressions: to answer, to search by vector and to search as text."""
    named: list[str] = list((query.columns.column_names if query.columns else None) or [])
    if query.vector.single_vector or query.vector.multi_vector:
        named.append(query.vector_column or DEFAULT_VECTOR_COLUMN)
    text = query.full_text_query
    if text is not None and text.string_query is not None:
        named += text.string_query.columns or []
    if text is not None and text.structured_query is not None:
        for nested in text_queries(text.structured_query.query):
            named += [part.column for part in (nested.match, nested.phrase) if part is not None and part.column]
            named += [match.column for match in (nested.multi_match.match_queries if nested.multi_match else ()) if match.column]
    return named


def _refuse_rival_options[Query: QueryTableRequest | AnalyzeTableQueryPlanRequest](query: Query) -> Query:
    """Refuse a query that holds two options of which Lance would read one."""
    _require_one_of(query.columns, ("column_names", "column_aliases"), within="columns")
    text = query.full_text_query
    _require_one_of(text, ("string_query", "structured_query"), within="full_text_query")
    if text is not None and text.structured_query is not None:
        for nested in text_queries(text.structured_query.query):
            _require_one_of(nested, _TEXT_QUERY_KINDS, within="a text query")
    return query


def _refuse_rival_options_inside(body: ExplainTableQueryPlanRequest) -> ExplainTableQueryPlanRequest:
    _refuse_rival_options(body.query)
    return body


QueryBody = Annotated[QueryTableRequest, AfterValidator(_refuse_rival_options)]
AnalyzeBody = Annotated[AnalyzeTableQueryPlanRequest, AfterValidator(_refuse_rival_options)]
ExplainBody = Annotated[ExplainTableQueryPlanRequest, AfterValidator(_refuse_rival_options_inside)]

"""Refuses a text query that could exhaust the process, before Lance runs it."""

from collections.abc import Iterator
from typing import Final

from lance_namespace import InvalidInputError
from lance_namespace_urllib3_client.models import FtsQuery, MatchQuery, QueryTableRequestFullTextQuery

from catalog.core.scan_bounds import request_budget_bytes


__all__ = ["refuse_an_unbounded_text_query", "text_queries"]


#: The most texts one query searches for, each counted once for every column. Lance reads the column again for each.
_MAX_TEXTS: Final = 32


#: What Lance holds for one character of a text it searches a column without an index for, by the letters a word may differ
#: in (pylance 15.0.0). A word takes about 200 KB for the rows it reads at once, and can be one character long. A word that
#: may differ takes a table of every spelling besides: 23 MB for 30 letters of which two may differ.
_CHARACTER_BYTES: Final = {0: 128 << 10, 1: 256 << 10, 2: 1 << 20}
_CHARACTER_BYTES_PAST_TWO: Final = 8 << 20


def text_queries(query: FtsQuery) -> Iterator[FtsQuery]:
    """`query` and every text query inside it, with no recursion, since the caller chooses how deep they nest."""
    waiting = [query]
    while waiting:
        found = waiting.pop()
        yield found
        if found.boost is not None:
            waiting += [found.boost.positive, found.boost.negative]
        if found.boolean is not None:
            waiting += [*found.boolean.must, *found.boolean.should, *found.boolean.must_not]


def _nested_in(text: QueryTableRequestFullTextQuery) -> Iterator[FtsQuery]:
    return text_queries(text.structured_query.query) if text.structured_query is not None else iter(())


def _searches_for_text(text: QueryTableRequestFullTextQuery) -> list[MatchQuery]:
    """Each search of one column that `text` holds, a phrase as the search for its words."""
    if text.string_query is not None:
        return [MatchQuery(terms=text.string_query.query, column=column) for column in text.string_query.columns or [None]]
    searches: list[MatchQuery] = []
    for query in _nested_in(text):
        searches += [query.match] if query.match is not None else []
        searches += [MatchQuery(terms=query.phrase.terms, column=query.phrase.column)] if query.phrase is not None else []
        searches += query.multi_match.match_queries if query.multi_match is not None else []
    return searches


def refuse_an_unbounded_text_query(text: QueryTableRequestFullTextQuery | None) -> None:
    """Refuse a text query that could take more memory than one request may, before Lance runs it.

    What its words take is judged as if no index covered the column. Lance reads the rows written since the index was built
    without it, and one such row is enough.

    Raises:
        InvalidInputError: It searches for more than 32 texts, or for more characters than fit.
    """
    if text is None:
        return
    searches = _searches_for_text(text)
    if len(searches) > _MAX_TEXTS:
        raise InvalidInputError(f"full_text_query searches for {len(searches):,} texts, counted once for every column; one query may search for {_MAX_TEXTS}")
    budget = request_budget_bytes()
    for_words = sum(len(search.terms) * _CHARACTER_BYTES.get(search.fuzziness or 0, _CHARACTER_BYTES_PAST_TWO) for search in searches)
    if for_words > budget:
        raise InvalidInputError(
            f"full_text_query searches for {sum(len(search.terms) for search in searches):,} characters, which could take {for_words >> 20:,} MB where one "
            f"request may take {budget >> 20:,} MB; send fewer words, or a lower `fuzziness`"
        )

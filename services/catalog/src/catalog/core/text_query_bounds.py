"""What a text query holds."""

from collections.abc import Iterator

from lance_namespace_urllib3_client.models import FtsQuery


__all__ = ["text_queries"]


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

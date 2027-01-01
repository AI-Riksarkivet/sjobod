"""The headers of one connection, and the refusal of a request that names any other header as one.

A header that `Connection` names ends at the next hop: every intermediary drops it (RFC 9110 § 7.6.1), and a catalog that
passes a request on to the rows pods is one. A request that so named its permit, its run or its `Idempotency-Key` would be
judged as if it had never sent it, and a request without its permit is judged by all that its account holds. So every header
that belongs to no connection is refused there, and no list has to follow the headers the catalog reads.

A proxy in front of the catalog drops such a header together with the `Connection` that named it, which nothing here can see.
"""

from typing import Final

from lance_namespace import InvalidInputError
from starlette.types import ASGIApp, Receive, Scope, Send

from lakehouse.problems.ns_errors import error_response


__all__ = ["CONNECTION_HEADERS", "LostHeaderRefusal", "RawHeaders", "named_by_connection", "refuse_a_lost_header"]

type RawHeaders = list[tuple[bytes, bytes]]

#: RFC 9110 § 7.6.1 names them, but for `http2-settings`: a client that offers HTTP/2 on a plain connection sends it and must
#: name it in `Connection` (RFC 7540 § 3.2.1).
CONNECTION_HEADERS: Final = frozenset(
    {b"connection", b"http2-settings", b"keep-alive", b"proxy-connection", b"te", b"trailer", b"transfer-encoding", b"upgrade"}
)


def named_by_connection(headers: RawHeaders) -> set[bytes]:
    """The names in every `Connection` header, in lower case; some are options as `close` is, and no headers."""
    return {option.strip().lower() for name, value in headers if name.lower() == b"connection" for option in value.split(b",")}


def refuse_a_lost_header(headers: RawHeaders) -> None:
    """Refuse a request that carries a header its `Connection` names, unless it is one of the connection's own.

    Raises:
        InvalidInputError: There is such a header; the message names it.
    """
    lost = {name.lower() for name, _ in headers} & named_by_connection(headers) - CONNECTION_HEADERS
    if lost:
        named = ", ".join(sorted(name.decode("latin-1") for name in lost))
        raise InvalidInputError(f"Connection names {named}, so a proxy drops it on the way: name only headers of the connection itself there")


class LostHeaderRefusal:
    """Refuse a request as `refuse_a_lost_header` does, before its caller is judged."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            try:
                refuse_a_lost_header(scope["headers"])
            except InvalidInputError as exc:
                await error_response(exc)(scope, receive, send)
                return
        await self._app(scope, receive, send)

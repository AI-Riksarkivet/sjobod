"""The limits on the bulk writes, the pages of the commit feed and the requests for many tables' figures one replica serves at once.

Past a limit the next request is answered 429 with `Retry-After`. A bulk write holds all its rows in memory, so too many
at once would kill the pod: they are limited by their number and by the bytes those rows take. A page of the feed checks
signatures and permissions for hundreds of events, so a few followers would slow every other request. So would a few
requests for figures, which read a manifest a table. Those wait for each other, since a person who opens a list of tables
is better served by a short wait than by a refusal, and only one past the queue is refused.
"""

import asyncio
import re
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from typing import Final

from lance_namespace import ThrottlingError
from opentelemetry import metrics
from opentelemetry.metrics import Counter, UpDownCounter
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from catalog.api.route_path import route_path
from catalog.core.write_load import AT_CAPACITY, WriteHold, WriteLoad, holding
from lakehouse.problems.ns_errors import error_response
from lakehouse.service_app.read_refusal import ReadRefusal


#: The routes that take rows in their body. An id is one path segment, so `tags/create` and `version/create` do not match.
_BULK_WRITE = re.compile(r"/v1/table/[^/]+/(?:create|insert|merge_insert)")


def is_bulk_write(scope: Scope) -> bool:
    """Whether the request sends rows. Its `Content-Type` does not tell: pylance 13's REST client sends an insert without one."""
    return bool(scope.get("method") == "POST") and _BULK_WRITE.fullmatch(route_path(scope)) is not None


_meter = metrics.get_meter("lance.catalog")


class WriteConcurrencyLimitMiddleware:
    """Answers a bulk write 429 when `max_concurrent` others are in flight, or when its rows would take them all past `max_bytes`.

    A `max_concurrent` of 0 sets no limit on their number. A body counts for its declared length, or as it arrives where it
    declares none. The services count what its rows take once unpacked and cast (`catalog.core.write_load.rows_take`).

    A write counts from the first read of its body, before any of it is in memory. Counted on arrival, a slow upload with
    no valid token would keep out those of signed-in callers.
    """

    def __init__(self, app: ASGIApp, *, max_concurrent: int, max_bytes: int) -> None:
        self._app = app
        self._load = WriteLoad(max_writes=max_concurrent, max_bytes=max_bytes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_bulk_write(scope):
            await self._app(scope, receive, send)
            return

        async def shed(send: Send) -> None:
            await error_response(ThrottlingError(AT_CAPACITY))(scope, receive, send)

        # `ReadRefusal` keeps the 429 whatever the reader of the body does with the refusal.
        refusal = ReadRefusal(send, shed)
        length = Headers(scope=scope).get("content-length", "")
        declared = int(length) if length.isdecimal() else None
        hold = WriteHold(self._load)
        arrived = 0

        async def counted_receive() -> Message:
            nonlocal arrived
            try:
                if not hold.begun:
                    hold.begin(declared or 0)
                message = await receive()
                if declared is None:
                    arrived += len(message.get("body", b""))
                    hold.reach(arrived)
            except ThrottlingError:
                await refusal.refuse()
            return message

        with holding(hold):
            await refusal.run(self._app, scope, counted_receive)


class Seats:
    """At most `limit` requests of one kind at once; the next is refused. Use it on the event loop only: it has no lock."""

    def __init__(self, limit: int, *, shed: Counter, in_flight: UpDownCounter, refusal: str) -> None:
        self._limit = limit
        self._taken = 0
        self._shed = shed
        self._in_flight = in_flight
        self._refusal = refusal
        # Exported at 0 from the start, or a rate would miss the first refusal.
        shed.add(0)
        in_flight.add(0)

    @contextmanager
    def seated(self) -> Generator[None]:
        """Hold a seat for the block.

        Raises:
            ThrottlingError: Every seat is taken, answered 429 with `Retry-After`.
        """
        if self._taken >= self._limit:
            self._shed.add(1)
            raise ThrottlingError(self._refusal)
        self._taken += 1
        self._in_flight.add(1)
        try:
            yield
        finally:
            self._taken -= 1
            self._in_flight.add(-1)


_pages_shed = _meter.create_counter(
    "catalog.commit_feed.shed",
    unit="{request}",
    description="Pages of the commit feed answered 429 because the replica was serving as many pages as its seats allow.",
)
_pages_in_flight = _meter.create_up_down_counter(
    "catalog.commit_feed.in_flight",
    unit="{request}",
    description="Pages of the commit feed one replica is serving now: at its seats, the next is answered 429.",
)


def commit_feed_seats(limit: int) -> Seats:
    """The commit feed's seats on one replica: `limit` pages at once."""
    return Seats(
        limit,
        shed=_pages_shed,
        in_flight=_pages_in_flight,
        refusal="the catalog is serving as many pages of the commit feed as it allows at once; retry after Retry-After",
    )


class Turns:
    """At most `at_once` requests of one kind at once, in the order they came. The rest of those `seats` holds wait."""

    def __init__(self, at_once: int, *, seats: Seats) -> None:
        self._turn = asyncio.Semaphore(at_once)
        self._seats = seats

    @asynccontextmanager
    async def taken(self) -> AsyncGenerator[None]:
        """Wait for a turn and hold it for the block. Take it while holding no database connection.

        Raises:
            ThrottlingError: Every seat is taken, answered 429 with `Retry-After`.
        """
        with self._seats.seated():
            async with self._turn:
                yield


#: Reading manifests is mostly the interpreter's work, which one request fills. Measured with ten requests for 100 tables of
#: 2,000 files each: two at once finished no sooner than one, and another table's size took five times as long meanwhile.
_FIGURES_AT_ONCE: Final = 1
_FIGURES_WAITING: Final = 9

_figures_shed = _meter.create_counter(
    "catalog.table_figures.shed",
    unit="{request}",
    description="Requests for the figures of many tables answered 429 because as many as the replica allows were waiting.",
)
_figures_in_flight = _meter.create_up_down_counter(
    "catalog.table_figures.in_flight",
    unit="{request}",
    description="Requests for the figures of many tables one replica is serving now or has waiting.",
)


def figures_turns() -> Turns:
    """The turns of the requests for the figures of many tables on one replica."""
    seats = Seats(
        _FIGURES_AT_ONCE + _FIGURES_WAITING,
        shed=_figures_shed,
        in_flight=_figures_in_flight,
        refusal="as many requests for the figures of tables are waiting as the catalog allows; retry after Retry-After",
    )
    return Turns(_FIGURES_AT_ONCE, seats=seats)

"""What a request's body is refused for: its size (413), before it is buffered; two lengths (400); and going silent (408).

A door reads its whole body into memory, so without a limit one large request ends the process. A bulk write also counts
against the writes served at once while its body arrives, so a few that never end would keep out every other.
"""

import asyncio
from collections.abc import Callable
from typing import Final

from lance_namespace import ErrorCode
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from lakehouse.problems.envelope import send_problem
from lakehouse.service_app.read_refusal import ReadRefusal


class BulkBodies(BaseModel):
    """The routes of a service whose bodies are bulk, and the limit they are held to in place of the app's.

    Name only routes that do not parse JSON: a JSON body is parsed on the event loop, whatever its size.
    """

    model_config = ConfigDict(frozen=True)

    max_bytes: int = Field(ge=1)
    #: Whether the request `scope` is for one of those routes.
    matches: Callable[[Scope], bool]


#: The most seconds between two pieces of a body. A client on a poor network may pause for some of them and still get through.
_SILENT_SECONDS: Final = 60.0


class BodySizeLimitMiddleware:
    """Refuse a request whose body exceeds its route's limit: `max_bytes`, or `bulk`'s for a route it matches.

    A request with both Content-Length and Transfer-Encoding is refused too, and so is one whose body sends nothing for
    `silent_seconds`. Both have their connection closed.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int, bulk: BulkBodies | None = None, silent_seconds: float = _SILENT_SECONDS) -> None:
        self._app = app
        self._max_bytes = max_bytes
        self._bulk = bulk
        self._silent_seconds = silent_seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        if "content-length" in headers and "transfer-encoding" in headers:
            await self._reject_two_lengths(send)
            return

        cap = self._bulk.max_bytes if self._bulk is not None and self._bulk.matches(scope) else self._max_bytes

        async def too_large(send: Send) -> None:
            await self._reject(send, cap)

        # A declared length over the limit is refused before a byte is read.
        declared = headers.get("content-length", "")
        if declared.isdecimal() and int(declared) > cap:
            await too_large(send)
            return

        # A chunked body, or one longer than it declared, is refused in the read that passes the limit.
        refusal = ReadRefusal(send)
        received = 0
        # Once the body is whole, a door reads on only to hear that its caller has left, which may take as long as the door.
        whole = False

        async def limited_receive() -> Message:
            nonlocal received, whole
            try:
                async with asyncio.timeout(None if whole else self._silent_seconds):
                    message = await receive()
            except TimeoutError:
                await refusal.refuse(self._reject_silence)
            if message["type"] == "http.request":
                whole = not message.get("more_body", False)
                received += len(message.get("body", b""))
                if received > cap:
                    await refusal.refuse(too_large)
            return message

        await refusal.run(self._app, scope, limited_receive)

    @staticmethod
    async def _reject_two_lengths(send: Send) -> None:
        # A server in front may have ended the request at the other length, so what follows on the connection is not read
        # as a request: RFC 9112 § 6.1 requires the close.
        await send_problem(
            send,
            ErrorCode.INVALID_INPUT,
            status=400,
            title="Bad Request",
            slug="bad-request",
            detail="the request gives its body two lengths, Content-Length and Transfer-Encoding; send one of them",
            headers=[(b"connection", b"close")],
        )

    async def _reject_silence(self, send: Send) -> None:
        await send_problem(
            send,
            ErrorCode.INVALID_INPUT,
            status=408,
            title="Request Timeout",
            slug="request-timeout",
            detail=f"nothing of the request's body arrived for {self._silent_seconds:.0f} s, and nothing was done; send the request again",
            headers=[(b"connection", b"close")],
        )

    @staticmethod
    async def _reject(send: Send, cap: int) -> None:
        await send_problem(
            send,
            ErrorCode.INVALID_INPUT,
            status=413,
            title="Payload Too Large",
            slug="payload-too-large",
            detail=(
                f"request body exceeds the {cap}-byte limit of this route; write large payloads "
                "directly to object storage with vended credentials instead of through the catalog"
            ),
        )


__all__ = ["BodySizeLimitMiddleware", "BulkBodies"]

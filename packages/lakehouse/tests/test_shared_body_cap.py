"""A body over the cap is refused before a handler buffers it, and one that stops arriving is not waited for.

Both are answered with the spec's problem body. The middleware answers before the problem handlers can, so it builds the
body itself.
"""

import asyncio
import contextlib
import socket
from collections.abc import Iterator
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi import Body, FastAPI, Request
from fastapi.testclient import TestClient
from lance_namespace import ErrorCode

from lakehouse.process.correlation import FRAMEWORK_TELEMETRY_OFF
from lakehouse.service_app.body_limit import BodySizeLimitMiddleware
from tests.live_server import serve


CAP = 1000
SILENT_SECONDS = 0.5


def _capped_app() -> FastAPI:
    app = FastAPI(telemetry=FRAMEWORK_TELEMETRY_OFF)

    @app.post("/echo")
    async def _echo(request: Request) -> dict[str, int]:
        return {"len": len(await request.body())}

    @app.post("/parsed")
    async def _parsed(body: Annotated[dict[str, Any], Body()]) -> dict[str, int]:
        return {"len": len(body)}

    @app.post("/slow")
    async def _slow(request: Request) -> dict[str, bool]:
        """Read the body, then work for longer than a body may be silent, watching for its caller to leave."""
        await request.body()
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(SILENT_SECONDS * 3):
                await request.receive()
        return {"left": False}

    app.add_middleware(BodySizeLimitMiddleware, max_bytes=CAP, silent_seconds=SILENT_SECONDS)
    return app


def test_a_body_over_the_cap_is_refused_with_the_specs_problem_body() -> None:
    with TestClient(_capped_app()) as client:
        resp = client.post("/echo", content=b"x" * (CAP + 1))

    body = resp.json()
    assert (resp.status_code, resp.headers["content-type"]) == (413, "application/problem+json")
    assert (body["status"], body["code"], set(body)) == (413, int(ErrorCode.INVALID_INPUT), {"type", "title", "status", "detail", "code", "error"})


def test_a_body_at_the_cap_is_served() -> None:
    with TestClient(_capped_app()) as client:
        resp = client.post("/echo", content=b"x" * CAP)

    assert (resp.status_code, resp.json()) == (200, {"len": CAP})


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("/echo", id="read-by-the-handler"),
        pytest.param("/parsed", id="read-by-fastapi-for-a-declared-body"),
    ],
)
def test_a_chunked_body_over_the_cap_is_refused_while_it_streams(path: str) -> None:
    """No Content-Length tells the size, so the bytes are counted as they arrive. When FastAPI reads the body for the route,
    it would answer a failed read with a 400 of its own."""

    def stream() -> Iterator[bytes]:
        for _ in range(4):
            yield b"x" * 500

    with TestClient(_capped_app()) as client:
        resp = client.post(path, content=stream())

    assert (resp.status_code, resp.json()["code"]) == (413, int(ErrorCode.INVALID_INPUT))


def test_a_body_that_stops_arriving_is_refused_and_a_whole_one_is_not_hurried() -> None:
    with serve(_capped_app()) as url:
        at = urlsplit(url)
        with socket.create_connection((at.hostname or "", at.port or 0), timeout=10) as stalled:
            stalled.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\nhalf")
            answer = b"".join(iter(lambda: stalled.recv(65536), b""))
        slow = httpx.post(f"{url}/slow", content=b"whole", timeout=10)

    assert (answer.split(b"\r\n")[0], b"connection: close" in answer.lower()) == (b"HTTP/1.1 408 Request Timeout", True)
    assert (slow.status_code, slow.json()) == (200, {"left": False})

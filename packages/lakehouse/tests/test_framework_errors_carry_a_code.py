"""An `HTTPException` must still carry the spec's `code`.

Lance's clients require `code` in an error body, and report an internal error of the server when it is missing.
"""

import pytest
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient
from lance_namespace import ErrorCode

from lakehouse.problems.ns_errors import install_problem_handlers


@pytest.fixture
def app() -> FastAPI:
    import logging

    application = FastAPI()
    router = APIRouter()

    @router.get("/v1/boom/{status}")
    def boom(status: int) -> None:
        raise HTTPException(status_code=status, detail="already there")

    application.include_router(router)
    install_problem_handlers(application, logging.getLogger("test"))
    return application


@pytest.mark.parametrize(
    ("status", "code"),
    [
        pytest.param(401, ErrorCode.UNAUTHENTICATED, id="unauthenticated"),
        pytest.param(429, ErrorCode.THROTTLING, id="throttled"),
        pytest.param(503, ErrorCode.SERVICE_UNAVAILABLE, id="unavailable"),
        pytest.param(409, ErrorCode.UNSUPPORTED, id="a-status-several-codes-share"),
    ],
)
def test_an_explicit_http_exception_is_coded_by_its_status(app: FastAPI, status: int, code: ErrorCode) -> None:
    """Its status and its detail stay as raised."""
    with TestClient(app) as client:
        resp = client.get(f"/v1/boom/{status}")
    assert resp.status_code == status
    body = resp.json()
    assert (body["code"], body["detail"]) == (code, "already there")

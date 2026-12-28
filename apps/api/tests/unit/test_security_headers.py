"""T-412, §16.7: the API's own security headers (app/core/security_headers.py).

The web image's headers are checked in apps/web (security-headers.test.ts, the CSP
run of `npm run check:layout`, and CI's web-image job).
"""

from collections.abc import Mapping

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from app.core.security_headers import (
    API_CACHE,
    API_RESPONSES,
    EVERY_RESPONSE,
    SecurityHeadersMiddleware,
)

API = {**EVERY_RESPONSE, **API_RESPONSES, "Cache-Control": API_CACHE}


def has(headers: Mapping[str, str], expected: dict[str, str]) -> bool:
    return all(headers.get(name) == value for name, value in expected.items())


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", "/api/v1/health", 200),
        ("GET", "/api/v1/no-such-route", 404),
        ("GET", "/api/v1/trips", 401),
        ("POST", "/api/v1/auth/refresh", 403),  # no CSRF header
    ],
)
def test_api_answers_carry_every_header(app: FastAPI, method: str, path: str, status: int) -> None:
    response = TestClient(app).request(method, path)
    assert response.status_code == status
    assert has(response.headers, API)


def test_an_unexpected_error_carries_them_too(app: FastAPI) -> None:
    response = TestClient(app, raise_server_exceptions=False).get("/_test/boom")
    assert response.status_code == 500
    assert has(response.headers, EVERY_RESPONSE)


def test_a_cors_preflight_carries_them(app: FastAPI) -> None:
    response = TestClient(app).options(
        "/api/v1/trips",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 200
    assert has(response.headers, API)


def test_the_docs_page_keeps_its_cdn_scripts(app: FastAPI) -> None:
    """/docs loads Swagger UI from a CDN, so it gets no API content policy."""
    response = TestClient(app).get("/docs")
    assert response.status_code == 200
    assert has(response.headers, EVERY_RESPONSE)
    assert "content-security-policy" not in response.headers


def test_a_route_that_chose_its_own_caching_keeps_it() -> None:
    """The event stream says `no-cache` (a stream is never stored anyway)."""

    async def stream(request: Request) -> PlainTextResponse:
        return PlainTextResponse("data: 1\n\n", headers={"Cache-Control": "no-cache"})

    inner = Starlette(routes=[Route("/api/v1/jobs/j1/events", stream)])
    wrapped = Starlette()
    wrapped.mount("/", SecurityHeadersMiddleware(inner, api_prefix="/api/v1"))
    response = TestClient(wrapped).get("/api/v1/jobs/j1/events")
    assert response.headers["cache-control"] == "no-cache"
    assert has(response.headers, {**EVERY_RESPONSE, **API_RESPONSES})

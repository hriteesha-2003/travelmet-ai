"""CORS allows the configured web origins only (§16.7, T-135).

Browsers enforce CORS: a site whose origin isn't allowed gets no
Access-Control-Allow-Origin header, so its page can't read the response, and its
preflight is refused, so it can't send an authorised or JSON request at all. The
cookie-bearing auth endpoints also check Origin themselves (CSRF, test_sessions.py).
"""

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.db import get_db
from app.main import create_app
from tests.conftest import FakeDb

WEB = "https://app.travelmet.example"
SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("j" * 64), web_origins=[WEB])
UNKNOWN = ["https://evil.example", "http://app.travelmet.example", f"{WEB}.evil.example", "null"]


@pytest.fixture
def client() -> TestClient:
    app = create_app(SETTINGS)
    app.dependency_overrides[get_db] = lambda: FakeDb()
    return TestClient(app)


def preflight(client: TestClient, origin: str, method: str = "POST") -> object:
    return client.options(
        "/api/v1/trips",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )


def test_the_web_origin_may_call_with_credentials(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"Origin": WEB})
    assert response.headers["access-control-allow-origin"] == WEB
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "origin" in response.headers["vary"].lower()
    assert response.headers["access-control-expose-headers"] == "X-Request-ID"


def test_the_web_origins_preflight_is_allowed(client: TestClient) -> None:
    response = preflight(client, WEB)
    assert response.status_code == 200  # type: ignore[attr-defined]
    headers = response.headers  # type: ignore[attr-defined]
    assert headers["access-control-allow-origin"] == WEB
    assert "POST" in headers["access-control-allow-methods"]
    assert {"authorization", "content-type"} <= {
        h.strip().lower() for h in headers["access-control-allow-headers"].split(",")
    }


@pytest.mark.parametrize("origin", UNKNOWN)
def test_an_unknown_origin_gets_no_cors_headers(client: TestClient, origin: str) -> None:
    response = client.get("/api/v1/health", headers={"Origin": origin})
    # The browser's CORS check needs Access-Control-Allow-Origin to name the page's
    # origin. Without it the read fails, whatever else is sent (Starlette always adds
    # Allow-Credentials, which grants nothing on its own).
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("origin", UNKNOWN)
def test_an_unknown_origins_preflight_is_refused(client: TestClient, origin: str) -> None:
    response = preflight(client, origin)
    assert response.status_code == 400  # type: ignore[attr-defined]
    assert "access-control-allow-origin" not in response.headers  # type: ignore[attr-defined]


def test_a_method_the_api_doesnt_use_is_refused(client: TestClient) -> None:
    assert preflight(client, WEB, method="DELETE").status_code == 400  # type: ignore[attr-defined]


def test_errors_carry_cors_headers_for_the_web_origin_only(client: TestClient) -> None:
    """A 401 must be readable by the web app (it refreshes), and by nobody else."""
    mine = client.get("/api/v1/trips", headers={"Origin": WEB})
    theirs = client.get("/api/v1/trips", headers={"Origin": "https://evil.example"})
    assert mine.status_code == theirs.status_code == 401
    assert mine.headers["access-control-allow-origin"] == WEB
    assert "access-control-allow-origin" not in theirs.headers


@pytest.mark.parametrize(
    "origins",
    [["*"], [f"{WEB}/"], [f"{WEB}/app"], ["app.travelmet.example"], [WEB, " https://x.example"]],
)
def test_web_origins_must_be_exact_origins(origins: list[str]) -> None:
    """No wildcard (§16.7), and nothing that would never equal a browser's Origin."""
    with pytest.raises(ValidationError, match="not an exact origin"):
        Settings(app_env="test", web_origins=origins)


def test_the_default_origins_are_the_local_web_app() -> None:
    assert Settings(app_env="test").web_origins == [
        "http://localhost:5173",
        "http://localhost:8080",
    ]


PRODUCTION = {"app_env": "production", "jwt_secret": "p" * 48}


@pytest.mark.parametrize(
    "origins",
    [["http://localhost:8080"], ["https://travelmet.example", "http://travelmet.example"]],
)
def test_production_refuses_plain_http_web_origins(origins: list[str]) -> None:
    """T-412: the local defaults must not reach a deployment's CORS and CSRF checks."""
    with pytest.raises(ValidationError, match="WEB_ORIGINS must be https in production"):
        Settings.model_validate({**PRODUCTION, "web_origins": origins})


def test_production_refuses_an_insecure_cookie() -> None:
    with pytest.raises(ValidationError, match="COOKIE_SECURE must be true"):
        Settings.model_validate(
            {**PRODUCTION, "web_origins": ["https://travelmet.example"], "cookie_secure": False}
        )


def test_production_starts_with_https_origins() -> None:
    settings = Settings.model_validate({**PRODUCTION, "web_origins": ["https://travelmet.example"]})
    assert settings.web_origins == ["https://travelmet.example"] and settings.cookie_secure

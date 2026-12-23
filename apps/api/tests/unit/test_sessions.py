"""T-102 check: expiry, rotation, reuse revokes the family, logout (AUTH-02/03/09).
T-131: the one-click demo sign-in (DISC-04).

In-memory fakes stand in for the two collections; the integration test repeats the
key paths against real MongoDB.
"""

import asyncio
import logging
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response  # Starlette's TestClient uses httpx2 when it is installed
from pydantic import SecretStr

from app.core.config import Settings, get_app_settings
from app.core.errors import AppError
from app.modules.auth import sessions
from app.modules.auth.passwords import hash_password
from app.modules.auth.permissions import DEMO_EMAIL, DEMO_NAME
from app.modules.auth.repository import UserRecord, get_user_repository
from app.modules.auth.sessions_repository import RefreshTokenRecord, get_refresh_token_repository
from app.modules.auth.tokens import decode_access_token, hash_refresh_token

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("s" * 64))
PASSWORD = "correct horse battery"
ORIGIN = "http://localhost:5173"
CSRF = {"X-Travelmet-CSRF": "1", "Origin": ORIGIN}
COOKIE = "tm_refresh"


@dataclass
class FakeUsers:
    users: list[UserRecord] = field(default_factory=list)

    async def get_by_email(self, email: str) -> UserRecord | None:
        return next((u for u in self.users if u.email == email), None)

    async def get_by_id(self, user_id: str) -> UserRecord | None:
        return next((u for u in self.users if u.id == user_id), None)


@dataclass
class FakeTokens:
    """Same rules as RefreshTokenRepository, kept in a dict keyed by token hash."""

    rows: dict[str, RefreshTokenRecord] = field(default_factory=dict)

    async def create(
        self, *, user_id: str, family_id: str, token_hash: str, now: datetime, expires_at: datetime
    ) -> None:
        self.rows[token_hash] = RefreshTokenRecord(
            id=str(len(self.rows)),
            user_id=user_id,
            family_id=family_id,
            expires_at=expires_at,
            rotated_at=None,
            revoked=False,
        )

    async def find_by_hash(self, token_hash: str) -> RefreshTokenRecord | None:
        return self.rows.get(token_hash)

    async def mark_rotated(self, token_hash: str, now: datetime) -> bool:
        row = self.rows.get(token_hash)
        if row is None or row.rotated_at is not None or row.revoked:
            return False
        self.rows[token_hash] = replace(row, rotated_at=now)
        return True

    async def revoke_family(self, *, user_id: str, family_id: str) -> int:
        hits = [
            h
            for h, r in self.rows.items()
            if r.user_id == user_id and r.family_id == family_id and not r.revoked
        ]
        for h in hits:
            self.rows[h] = replace(self.rows[h], revoked=True)
        return len(hits)


@pytest.fixture(scope="module")
def password_hash() -> str:
    return hash_password(PASSWORD)  # once per module: argon2 is slow on purpose


@pytest.fixture
def users(password_hash: str) -> FakeUsers:
    return FakeUsers(
        [
            UserRecord(
                id="u1",
                name="Asha",
                email="asha@example.com",
                password_hash=password_hash,
                created_at=datetime(2026, 12, 1, tzinfo=UTC),
            )
        ]
    )


@pytest.fixture
def tokens() -> FakeTokens:
    return FakeTokens()


@pytest.fixture
def client(app: FastAPI, users: FakeUsers, tokens: FakeTokens) -> TestClient:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_refresh_token_repository] = lambda: tokens
    # https: the refresh cookie is Secure, so a client only keeps/sends it over https.
    return TestClient(app, base_url="https://testserver")


def login(client: TestClient, **overrides: Any) -> Response:
    body = {"email": "asha@example.com", "password": PASSWORD, **overrides}
    response: Response = client.post("/api/v1/auth/login", json=body)
    return response


def call_with(client: TestClient, path: str, refresh_token: str | None, **headers: str) -> Response:
    """POST with exactly this cookie (or none), ignoring the client's cookie jar."""
    client.cookies.clear()
    cookie = {"Cookie": f"{COOKIE}={refresh_token}"} if refresh_token else {}
    response: Response = client.post(path, headers={**CSRF, **cookie, **headers})
    return response


def refresh(client: TestClient, refresh_token: str | None) -> Response:
    return call_with(client, "/api/v1/auth/refresh", refresh_token)


def cookie_value(response: Response) -> str:
    value: str | None = response.cookies.get(COOKIE)
    assert value, f"no {COOKIE} cookie set"
    return value


def set_cookie_header(response: Response) -> str:
    header: str = response.headers.get("set-cookie", "")
    assert header.startswith(f"{COOKIE}="), header
    return header


# --- login (AUTH-02) ---------------------------------------------------------------------


def test_login_returns_access_token_and_sets_a_locked_down_refresh_cookie(
    client: TestClient,
) -> None:
    response = login(client)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in", "user"}
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["user"]["email"] == "asha@example.com"
    claims = decode_access_token(body["access_token"], SETTINGS)
    assert (claims.user_id, claims.role) == ("u1", "user")

    header = set_cookie_header(response).lower()
    for flag in (
        "httponly",
        "secure",
        "samesite=strict",
        "path=/api/v1/auth",
        f"max-age={7 * 24 * 3600}",
    ):
        assert flag in header
    assert cookie_value(response) not in response.text  # never in the body


def test_login_stores_only_the_hash_of_the_refresh_token(
    client: TestClient, tokens: FakeTokens
) -> None:
    raw = cookie_value(login(client))

    assert list(tokens.rows) == [hash_refresh_token(raw)]


def test_login_email_is_case_insensitive(client: TestClient) -> None:
    assert login(client, email="ASHA@Example.com").status_code == 200


@pytest.mark.parametrize(
    "overrides",
    [{"password": "wrong password!"}, {"email": "nobody@example.com"}],
    ids=["wrong-password", "unknown-email"],
)
def test_bad_credentials_get_one_identical_401(
    client: TestClient, overrides: dict[str, str]
) -> None:
    response = login(client, **overrides)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"
    assert response.json()["error"]["message"] == "Email or password is incorrect."
    assert "set-cookie" not in response.headers


# --- refresh: rotation (AUTH-02) -----------------------------------------------------------


def test_refresh_rotates_the_cookie_and_issues_a_new_access_token(
    client: TestClient, tokens: FakeTokens
) -> None:
    first = login(client)
    old = cookie_value(first)

    response = refresh(client, old)

    assert response.status_code == 200
    new = cookie_value(response)
    assert new != old
    assert response.json()["access_token"] != first.json()["access_token"]
    assert tokens.rows[hash_refresh_token(old)].rotated_at is not None
    assert tokens.rows[hash_refresh_token(new)].rotated_at is None
    # Same sign-in: the new token joins the old one's family.
    assert (
        tokens.rows[hash_refresh_token(new)].family_id
        == tokens.rows[hash_refresh_token(old)].family_id
    )


def test_a_chain_of_refreshes_keeps_working(client: TestClient) -> None:
    token = cookie_value(login(client))
    for _ in range(3):
        response = refresh(client, token)
        assert response.status_code == 200
        token = cookie_value(response)


# --- refresh: reuse detection (AUTH-09) ----------------------------------------------------


def test_reusing_a_rotated_token_revokes_the_whole_family(
    client: TestClient, tokens: FakeTokens, caplog: pytest.LogCaptureFixture
) -> None:
    stolen = cookie_value(login(client))
    current = cookie_value(refresh(client, stolen))  # the real user moves on

    with caplog.at_level(logging.INFO):
        replay = refresh(client, stolen)  # the copy comes back

    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "auth_required"
    assert all(row.revoked for row in tokens.rows.values())
    assert any(r.message == "refresh_token_reuse" for r in caplog.records)
    # The legitimate user's newest token died with the family: both must log in again.
    assert refresh(client, current).status_code == 401


def test_reuse_in_one_family_does_not_touch_another_sign_in(
    client: TestClient, tokens: FakeTokens
) -> None:
    laptop = cookie_value(login(client))
    phone = cookie_value(login(client))  # second, separate sign-in
    refresh(client, laptop)

    refresh(client, laptop)  # reuse on the laptop family

    assert refresh(client, phone).status_code == 200


# --- refresh: other rejections ----------------------------------------------------------------


def test_expired_refresh_token_is_rejected(client: TestClient, tokens: FakeTokens) -> None:
    raw = cookie_value(login(client))
    h = hash_refresh_token(raw)
    tokens.rows[h] = replace(tokens.rows[h], expires_at=datetime.now(UTC) - timedelta(seconds=1))

    response = refresh(client, raw)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth_required"


@pytest.mark.parametrize("token", [None, "made-up-token"], ids=["no-cookie", "unknown"])
def test_missing_or_unknown_refresh_token_is_401(client: TestClient, token: str | None) -> None:
    response = refresh(client, token)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth_required"


def test_failed_refresh_clears_the_cookie(client: TestClient) -> None:
    response = refresh(client, "made-up-token")

    header = set_cookie_header(response).lower()
    assert "max-age=0" in header
    assert "path=/api/v1/auth" in header


# --- logout (AUTH-03) ---------------------------------------------------------------------


def test_logout_revokes_the_family_and_clears_the_cookie(
    client: TestClient, tokens: FakeTokens
) -> None:
    first = cookie_value(login(client))
    current = cookie_value(refresh(client, first))

    response = call_with(client, "/api/v1/auth/logout", current)

    assert response.status_code == 204
    assert "max-age=0" in set_cookie_header(response).lower()
    assert all(row.revoked for row in tokens.rows.values())
    assert refresh(client, current).status_code == 401


@pytest.mark.parametrize("token", [None, "made-up-token"], ids=["no-cookie", "unknown"])
def test_logout_is_idempotent(client: TestClient, token: str | None) -> None:
    assert call_with(client, "/api/v1/auth/logout", token).status_code == 204


# --- CSRF (§16.1) -------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/v1/auth/refresh", "/api/v1/auth/logout"])
@pytest.mark.parametrize(
    "headers",
    [
        {"X-Travelmet-CSRF": "", "Origin": ORIGIN},
        {"X-Travelmet-CSRF": "1", "Origin": "https://evil.example"},
        {"X-Travelmet-CSRF": "1", "Origin": ""},
    ],
    ids=["no-header", "foreign-origin", "no-origin"],
)
def test_cookie_routes_reject_requests_failing_the_csrf_check(
    client: TestClient, tokens: FakeTokens, path: str, headers: dict[str, str]
) -> None:
    raw = cookie_value(login(client))
    client.cookies.clear()

    response = client.post(path, headers={"Cookie": f"{COOKIE}={raw}", **headers})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_rejected"
    assert not any(row.revoked or row.rotated_at for row in tokens.rows.values())


# --- privacy (§16.8) ----------------------------------------------------------------------


def test_logs_never_contain_tokens_emails_or_passwords(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        first = login(client)
        raw = cookie_value(first)
        second = refresh(client, raw)
        refresh(client, raw)  # reuse
        login(client, password="wrong password!")

    logged = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    for secret in (
        raw,
        cookie_value(second),
        first.json()["access_token"],
        "asha@example.com",
        PASSWORD,
    ):
        assert secret not in logged


# --- The demo account (T-131, DISC-04) -------------------------------------------------


def demo_user(password_hash: str, role: Any = "demo") -> UserRecord:
    return UserRecord(
        id="d1",
        name=DEMO_NAME,
        email=DEMO_EMAIL,
        password_hash=password_hash,
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
        role=role,
    )


def test_the_demo_opens_in_one_click_as_a_read_only_session(
    client: TestClient, users: FakeUsers, tokens: FakeTokens, password_hash: str
) -> None:
    users.users.append(demo_user(password_hash))

    response = client.post("/api/v1/auth/demo")

    assert response.status_code == 200
    body = response.json()
    assert body["user"] == {
        "id": "d1",
        "name": DEMO_NAME,
        "email": DEMO_EMAIL,
        "created_at": "2026-12-01T00:00:00Z",
        "role": "demo",
    }
    claims = decode_access_token(body["access_token"], SETTINGS)
    assert (claims.user_id, claims.role) == ("d1", "demo")
    # A session like any other, so a page reload refreshes it.
    assert "httponly" in set_cookie_header(response).lower()
    assert [r.user_id for r in tokens.rows.values()] == ["d1"]


def test_the_demo_is_unavailable_until_it_is_seeded(client: TestClient) -> None:
    response = client.post("/api/v1/auth/demo")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "demo_unavailable"


def test_an_ordinary_account_at_the_demo_address_is_not_the_demo(
    client: TestClient, users: FakeUsers, password_hash: str
) -> None:
    users.users.append(demo_user(password_hash, role="user"))

    assert client.post("/api/v1/auth/demo").json()["error"]["code"] == "demo_unavailable"


def test_the_demo_account_has_no_password_sign_in(
    users: FakeUsers, tokens: FakeTokens, password_hash: str
) -> None:
    users.users.append(demo_user(password_hash))

    with pytest.raises(AppError) as refused:
        asyncio.run(
            sessions.login(users, tokens, SETTINGS, email=DEMO_EMAIL, password=PASSWORD)  # type: ignore[arg-type]
        )
    assert refused.value.code == "invalid_credentials"
    assert tokens.rows == {}


def test_the_demo_address_cannot_be_registered_or_typed_in(client: TestClient) -> None:
    body = {"name": "Mallory", "email": DEMO_EMAIL, "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=body).status_code == 422
    assert login(client, email=DEMO_EMAIL).status_code == 422

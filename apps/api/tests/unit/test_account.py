"""T-309: change password (AUTH-05), reset by link (AUTH-06), the profile's name
(PREF-05) and deleting the account (AUTH-07).

In-memory fakes stand in for the users, refresh tokens and reset links; deleting every
collection's data is checked in test_account_deletion.py, and against MongoDB in
tests/integration/test_account_deletion_mongodb.py.
"""

import logging
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr

from app.core.clock import get_clock
from app.core.config import Settings, get_app_settings
from app.core.rate_limit import MemoryRateLimiter, get_rate_limiter
from app.modules.auth.passwords import hash_password, verify_password
from app.modules.auth.repository import UserRecord, get_user_repository
from app.modules.auth.resets_repository import ResetRecord, get_reset_repository
from app.modules.auth.sessions_repository import RefreshTokenRecord, get_refresh_token_repository
from app.modules.auth.tokens import Role, create_access_token, hash_refresh_token
from app.modules.users.account_repository import get_account_repository

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("k" * 64))
NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
ASHA = "a" * 24
OLD, NEW = "an old passphrase", "a brand new passphrase"
OLD_HASH = hash_password(OLD)
API = "/api/v1"


class FakeUsers:
    def __init__(self) -> None:
        self.by_id: dict[str, UserRecord] = {
            ASHA: UserRecord(ASHA, "Asha", "asha@example.com", OLD_HASH, NOW),
        }

    async def get_by_id(self, user_id: str) -> UserRecord | None:
        return self.by_id.get(user_id)

    async def get_by_email(self, email: str) -> UserRecord | None:
        return next((u for u in self.by_id.values() if u.email == email), None)

    async def set_name(self, user_id: str, name: str) -> UserRecord | None:
        if user_id not in self.by_id:
            return None
        self.by_id[user_id] = replace(self.by_id[user_id], name=name)
        return self.by_id[user_id]

    async def set_password_hash(self, user_id: str, password_hash: str) -> bool:
        if user_id not in self.by_id:
            return False
        self.by_id[user_id] = replace(self.by_id[user_id], password_hash=password_hash)
        return True


class FakeTokens:
    """Three sign-ins of Asha's: this browser's ("here") and two others."""

    def __init__(self) -> None:
        self.records = {
            hash_refresh_token(f"cookie-{family}"): RefreshTokenRecord(
                id=family, user_id=ASHA, family_id=family, expires_at=NOW, rotated_at=None,
                revoked=False,
            )
            for family in ("here", "phone", "laptop")
        }  # fmt: skip

    async def find_by_hash(self, token_hash: str) -> RefreshTokenRecord | None:
        return self.records.get(token_hash)

    async def revoke_all(self, *, user_id: str, keep_family: str | None = None) -> int:
        count = 0
        for key, record in self.records.items():
            if record.user_id == user_id and record.family_id != keep_family:
                count += not record.revoked
                self.records[key] = replace(record, revoked=True)
        return count

    def live(self) -> set[str]:
        return {r.family_id for r in self.records.values() if not r.revoked}


class FakeResets:
    def __init__(self) -> None:
        self.links: dict[str, dict[str, object]] = {}

    async def create(
        self, *, user_id: str, token_hash: str, now: datetime, expires_at: datetime
    ) -> None:
        self.links = {h: link for h, link in self.links.items() if link["user_id"] != user_id}
        self.links[token_hash] = {"user_id": user_id, "expires_at": expires_at, "used": False}

    async def use(self, token_hash: str, now: datetime) -> ResetRecord | None:
        link = self.links.get(token_hash)
        if link is None or link["used"] or link["expires_at"] <= now:  # type: ignore[operator]
            return None
        link["used"] = True
        return ResetRecord(user_id=str(link["user_id"]))

    async def delete_all(self, *, user_id: str) -> None:
        self.links = {h: link for h, link in self.links.items() if link["user_id"] != user_id}


class FakeAccounts:
    def __init__(self) -> None:
        self.active_job = False
        self.deleted: list[str] = []

    async def has_active_job(self, *, user_id: str) -> bool:
        return self.active_job

    async def delete_all(self, *, user_id: str) -> dict[str, int]:
        self.deleted.append(user_id)
        return {"users": 1}


class Fakes:
    def __init__(self) -> None:
        self.users = FakeUsers()
        self.tokens = FakeTokens()
        self.resets = FakeResets()
        self.accounts = FakeAccounts()
        self.limiter = MemoryRateLimiter()
        self.now = NOW
        self.settings = SETTINGS


@pytest.fixture
def fakes() -> Fakes:
    return Fakes()


@pytest.fixture
def client(app: FastAPI, fakes: Fakes) -> TestClient:
    app.dependency_overrides[get_app_settings] = lambda: fakes.settings
    app.dependency_overrides[get_user_repository] = lambda: fakes.users
    app.dependency_overrides[get_refresh_token_repository] = lambda: fakes.tokens
    app.dependency_overrides[get_reset_repository] = lambda: fakes.resets
    app.dependency_overrides[get_account_repository] = lambda: fakes.accounts
    app.dependency_overrides[get_rate_limiter] = lambda: fakes.limiter
    app.dependency_overrides[get_clock] = lambda: lambda: fakes.now
    return TestClient(app)


def auth(role: Role = "user") -> dict[str, str]:
    token = create_access_token(user_id=ASHA, role=role, settings=SETTINGS, now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def change(client: TestClient, current: str = OLD, new: str = NEW) -> Response:
    body = {"current_password": current, "new_password": new}
    return client.post(f"{API}/auth/password/change", json=body, headers=auth())


def password_is(fakes: Fakes, password: str) -> bool:
    return verify_password(fakes.users.by_id[ASHA].password_hash, password)


# --- Change password (AUTH-05) --------------------------------------------------------


def test_changing_the_password_ends_the_other_sign_ins_but_not_this_one(
    client: TestClient, fakes: Fakes
) -> None:
    client.cookies.set("tm_refresh", "cookie-here", path="/api/v1/auth")
    response = change(client)

    assert response.status_code == 204
    assert password_is(fakes, NEW) and not password_is(fakes, OLD)
    assert fakes.tokens.live() == {"here"}


def test_without_this_browsers_cookie_every_sign_in_ends(client: TestClient, fakes: Fakes) -> None:
    assert change(client).status_code == 204
    assert fakes.tokens.live() == set()


def test_a_wrong_current_password_changes_nothing(client: TestClient, fakes: Fakes) -> None:
    response = change(client, current="not my password")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "wrong_password"
    assert password_is(fakes, OLD)
    assert fakes.tokens.live() == {"here", "phone", "laptop"}


@pytest.mark.parametrize(
    ("new", "message"),
    [("short", "Use at least 8 characters."), ("password123", "This password is too common.")],
)
def test_the_new_password_follows_the_sign_up_rules(
    client: TestClient, fakes: Fakes, new: str, message: str
) -> None:
    response = change(client, new=new)

    assert response.status_code == 422
    [field] = response.json()["error"]["details"]["fields"]
    assert field["loc"] == ["body", "new_password"] and message in field["msg"]
    assert password_is(fakes, OLD)


def test_password_guesses_are_limited(client: TestClient, fakes: Fakes) -> None:
    for _ in range(5):
        assert change(client, current="guess").status_code == 400
    response = change(client)  # even the right one, until the window passes

    assert response.status_code == 429
    assert response.json()["error"]["message"] == "Too many attempts. Try again in 15 minutes."
    assert response.headers["Retry-After"] == "900"
    assert password_is(fakes, OLD)


def test_the_demo_cannot_change_its_password(client: TestClient, fakes: Fakes) -> None:
    body = {"current_password": OLD, "new_password": NEW}
    response = client.post(f"{API}/auth/password/change", json=body, headers=auth("demo"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_read_only"
    assert password_is(fakes, OLD)


def test_changing_needs_a_sign_in(client: TestClient) -> None:
    body = {"current_password": OLD, "new_password": NEW}
    assert client.post(f"{API}/auth/password/change", json=body).status_code == 401


# --- Reset by link (AUTH-06) ----------------------------------------------------------


def request_reset(client: TestClient, email: str = "asha@example.com") -> Response:
    return client.post(f"{API}/auth/password/reset-request", json={"email": email})


def logged_link(caplog: pytest.LogCaptureFixture) -> str | None:
    links = [getattr(r, "reset_link", None) for r in caplog.records]
    return next((link for link in links if link), None)


def token_from(link: str) -> str:
    match = re.fullmatch(r"http://localhost:5173/reset-password\?token=([\w-]+)", link)
    assert match, link
    return match.group(1)


def reset(client: TestClient, token: str, new: str = NEW) -> Response:
    return client.post(f"{API}/auth/password/reset", json={"token": token, "new_password": new})


def test_a_reset_link_sets_a_new_password_once_and_ends_every_sign_in(
    client: TestClient, fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        assert request_reset(client, "  Asha@Example.com ").status_code == 202
    link = logged_link(caplog)
    assert link is not None and "asha" not in link.lower()  # the link names no one
    token = token_from(link)

    assert reset(client, token).status_code == 204
    assert password_is(fakes, NEW)
    assert fakes.tokens.live() == set()

    again = reset(client, token, "yet another passphrase")
    assert again.status_code == 400
    assert again.json()["error"]["code"] == "reset_invalid"
    assert password_is(fakes, NEW)


def test_an_unknown_email_gets_the_same_answer_and_no_link(
    client: TestClient, fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        response = request_reset(client, "nobody@example.com")

    assert (response.status_code, response.content) == (202, b"")
    assert logged_link(caplog) is None and fakes.resets.links == {}
    known = request_reset(client)  # the same answer for an email with an account
    assert (known.status_code, known.content) == (202, b"")


def test_the_demo_account_gets_no_link(
    client: TestClient, fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    fakes.users.by_id[ASHA] = replace(fakes.users.by_id[ASHA], role="demo")
    with caplog.at_level(logging.INFO):
        assert request_reset(client).status_code == 202
    assert logged_link(caplog) is None and fakes.resets.links == {}


def test_a_link_expires_after_30_minutes(
    client: TestClient, fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        request_reset(client)
    token = token_from(logged_link(caplog) or "")
    fakes.now = NOW + timedelta(minutes=30)

    assert reset(client, token).json()["error"]["code"] == "reset_invalid"
    assert password_is(fakes, OLD)


def test_only_the_latest_link_works(
    client: TestClient, fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        request_reset(client)
        first = token_from(logged_link(caplog) or "")
        caplog.clear()
        request_reset(client)
        second = token_from(logged_link(caplog) or "")

    assert reset(client, first).status_code == 400
    assert reset(client, second).status_code == 204


def test_a_made_up_token_is_refused(client: TestClient, fakes: Fakes) -> None:
    assert reset(client, "x" * 43).json()["error"]["code"] == "reset_invalid"
    assert password_is(fakes, OLD)


def test_reset_requests_are_limited_per_email(client: TestClient) -> None:
    for _ in range(3):
        assert request_reset(client).status_code == 202
    assert request_reset(client).status_code == 429
    assert request_reset(client, "someone@example.com").status_code == 202


def test_production_has_no_mailer_so_it_says_so_and_logs_no_link(
    client: TestClient, fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    fakes.settings = Settings.model_validate(
        {
            "app_env": "production",
            "jwt_secret": "k" * 64,
            "web_origins": ["https://travelmet.example"],
            "cookie_secure": True,
        }
    )
    with caplog.at_level(logging.INFO):
        response = request_reset(client)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "reset_unavailable"
    assert logged_link(caplog) is None and fakes.resets.links == {}


# --- Profile (PREF-05) ----------------------------------------------------------------


def test_the_profile_shows_the_account_and_renames_it(client: TestClient, fakes: Fakes) -> None:
    profile = client.get(f"{API}/users/me/profile", headers=auth()).json()
    assert (profile["name"], profile["email"]) == ("Asha", "asha@example.com")

    renamed = client.put(f"{API}/users/me/profile", json={"name": "  Asha R  "}, headers=auth())
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Asha R"
    assert fakes.users.by_id[ASHA].name == "Asha R"


@pytest.mark.parametrize("body", [{"name": ""}, {"name": "x" * 101}, {"email": "new@example.com"}])
def test_a_bad_name_or_an_email_change_is_refused(
    client: TestClient, fakes: Fakes, body: dict[str, str]
) -> None:
    assert client.put(f"{API}/users/me/profile", json=body, headers=auth()).status_code == 422
    assert fakes.users.by_id[ASHA].name == "Asha"


def test_the_demo_cannot_rename_itself(client: TestClient, fakes: Fakes) -> None:
    response = client.put(f"{API}/users/me/profile", json={"name": "Mine"}, headers=auth("demo"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_read_only"
    assert fakes.users.by_id[ASHA].name == "Asha"


# --- Delete the account (AUTH-07) -----------------------------------------------------


def delete(client: TestClient, password: str = OLD, role: Role = "user") -> Response:
    return client.request(
        "DELETE", f"{API}/users/me", json={"password": password}, headers=auth(role)
    )


def test_deleting_needs_the_password_then_deletes_and_clears_the_cookie(
    client: TestClient, fakes: Fakes
) -> None:
    response = delete(client)

    assert response.status_code == 204
    assert fakes.accounts.deleted == [ASHA]
    cookie = response.headers["set-cookie"]
    assert cookie.startswith('tm_refresh=""') and "Max-Age=0" in cookie
    assert "Path=/api/v1/auth" in cookie


def test_a_wrong_password_deletes_nothing(client: TestClient, fakes: Fakes) -> None:
    response = delete(client, "not my password")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "wrong_password"
    assert fakes.accounts.deleted == []


def test_an_account_is_not_deleted_while_a_plan_is_being_made(
    client: TestClient, fakes: Fakes
) -> None:
    fakes.accounts.active_job = True
    response = delete(client)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "job_running"
    assert fakes.accounts.deleted == []


def test_the_demo_cannot_be_deleted(client: TestClient, fakes: Fakes) -> None:
    response = delete(client, role="demo")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_read_only"
    assert fakes.accounts.deleted == []

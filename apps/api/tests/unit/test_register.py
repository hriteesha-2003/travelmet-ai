"""POST /auth/register (T-101, AUTH-01). Check: duplicate email -> 409; hash never returned."""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.auth.repository import EmailTakenError, UserRecord, get_user_repository

VALID = {"name": "Asha Rao", "email": "asha@example.com", "password": "correct horse battery"}


@dataclass
class FakeUserRepository:
    """In-memory users collection with the same unique-email rule as the real index."""

    users: dict[str, UserRecord] = field(default_factory=dict)

    async def create(self, *, name: str, email: str, password_hash: str) -> UserRecord:
        if email in self.users:
            raise EmailTakenError
        user = UserRecord(
            id=f"u{len(self.users) + 1}",
            name=name,
            email=email,
            password_hash=password_hash,
            created_at=datetime(2026, 12, 13, tzinfo=UTC),
        )
        self.users[email] = user
        return user


@pytest.fixture
def repo() -> FakeUserRepository:
    return FakeUserRepository()


@pytest.fixture
def client(app: FastAPI, repo: FakeUserRepository) -> TestClient:
    app.dependency_overrides[get_user_repository] = lambda: repo
    return TestClient(app)


def register(client: TestClient, **overrides: Any) -> Any:
    return client.post("/api/v1/auth/register", json={**VALID, **overrides})


def test_register_returns_201_with_the_public_user(client: TestClient) -> None:
    response = register(client)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"id", "name", "email", "created_at", "role"}
    assert body["role"] == "user"
    assert body["name"] == "Asha Rao"
    assert body["email"] == "asha@example.com"


def test_response_never_contains_the_password_or_its_hash(
    client: TestClient, repo: FakeUserRepository
) -> None:
    response = register(client)

    stored_hash = repo.users["asha@example.com"].password_hash
    assert stored_hash.startswith("$argon2id$")
    assert stored_hash not in response.text
    assert VALID["password"] not in response.text
    assert "hash" not in response.text


def test_email_is_stored_lowercased_and_name_trimmed(
    client: TestClient, repo: FakeUserRepository
) -> None:
    response = register(client, email="  Asha.Rao@Example.COM ", name="  Asha  ")

    assert response.status_code == 201
    assert response.json()["email"] == "asha.rao@example.com"
    assert response.json()["name"] == "Asha"
    assert "asha.rao@example.com" in repo.users


def test_duplicate_email_returns_409_even_with_different_case(client: TestClient) -> None:
    assert register(client).status_code == 201

    response = register(client, email="ASHA@Example.com", name="Someone Else")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "email_taken"
    assert error["message"] == "An account with this email already exists."


@pytest.mark.parametrize(
    ("overrides", "field", "message"),
    [
        ({"password": "short"}, "password", "Use at least 8 characters."),
        ({"password": "x" * 129}, "password", "Use at most 128 characters."),
        ({"password": "Password123"}, "password", "This password is too common."),
        ({"email": "not-an-email"}, "email", None),
        ({"name": "   "}, "name", None),
    ],
)
def test_invalid_input_returns_422_naming_the_field(
    client: TestClient, overrides: dict[str, str], field: str, message: str | None
) -> None:
    response = register(client, **overrides)

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    fields = error["details"]["fields"]
    assert [f["loc"] for f in fields] == [["body", field]]
    if message:
        assert fields[0]["msg"].startswith(message)


def test_validation_errors_never_echo_the_password(client: TestClient) -> None:
    response = register(client, password="Password123")

    assert response.status_code == 422
    assert "Password123" not in response.text


def test_unknown_fields_are_rejected(client: TestClient) -> None:
    response = register(client, is_admin=True)

    assert response.status_code == 422
    assert response.json()["error"]["details"]["fields"][0]["loc"] == ["body", "is_admin"]


def test_logs_contain_neither_email_nor_password(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        register(client)
        register(client)  # the duplicate path logs too

    logged = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "user_registered" in logged
    assert "register_email_taken" in logged
    assert "asha@example.com" not in logged
    assert VALID["password"] not in logged

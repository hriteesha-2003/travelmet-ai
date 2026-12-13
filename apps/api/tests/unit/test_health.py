from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import FakeDb


def test_health_returns_ok_when_database_reachable(app: FastAPI) -> None:
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_returns_503_envelope_when_database_unreachable(
    app: FastAPI, fake_db: FakeDb
) -> None:
    fake_db.reachable = False

    response = TestClient(app).get("/health")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"
    assert "no servers available" not in response.text

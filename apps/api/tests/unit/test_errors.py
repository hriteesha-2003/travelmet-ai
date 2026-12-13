"""T-003 check: a forced error returns the envelope with no trace (PLAT-03)."""

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _client(app: FastAPI) -> TestClient:
    # raise_server_exceptions=False: see the response a real client would get.
    return TestClient(app, raise_server_exceptions=False)


def test_unexpected_error_returns_envelope_without_trace(app: FastAPI) -> None:
    response = _client(app).get("/_test/boom")

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert error["details"] == {}
    assert error["request_id"] == response.headers["x-request-id"]
    for leaked in ("Traceback", "RuntimeError", "hunter2", ".py"):
        assert leaked not in response.text


def test_app_error_uses_its_code_and_status(app: FastAPI) -> None:
    response = _client(app).get("/_test/app-error")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "trip_not_found",
            "message": "Trip not found.",
            "details": {"hint": "check the id"},
            "request_id": response.headers["x-request-id"],
        }
    }


def test_unknown_route_returns_not_found_envelope(app: FastAPI) -> None:
    response = _client(app).get("/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_validation_error_lists_fields_without_echoing_input(app: FastAPI) -> None:
    response = _client(app).get("/_test/items/not-a-number")

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]["fields"][0]["loc"] == ["path", "item_id"]
    assert "not-a-number" not in response.text

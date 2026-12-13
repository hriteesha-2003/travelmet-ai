"""T-003 check: logs include request_id (PLAT-08)."""

import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.logging import JsonFormatter


def _request_log(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    return next(r for r in caplog.records if r.name == "app.request" and r.msg == "request")


def test_response_has_request_id_and_access_log_matches(
    app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        response = TestClient(app).get("/health")

    request_id = response.headers["x-request-id"]
    record = _request_log(caplog)
    assert record.request_id == request_id  # type: ignore[attr-defined]
    assert record.route == "/health"  # type: ignore[attr-defined]
    assert record.status == 200  # type: ignore[attr-defined]


def test_safe_incoming_request_id_is_reused_unsafe_one_is_replaced(app: FastAPI) -> None:
    client = TestClient(app)

    assert (
        client.get("/health", headers={"X-Request-ID": "abc-123"}).headers["x-request-id"]
        == "abc-123"
    )
    replaced = client.get("/health", headers={"X-Request-ID": "bad id <script>"})
    assert replaced.headers["x-request-id"] != "bad id <script>"


def test_unhandled_error_is_logged_with_trace_and_request_id(
    app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        response = TestClient(app, raise_server_exceptions=False).get("/_test/boom")

    error_log = next(r for r in caplog.records if r.msg == "unhandled_error")
    assert error_log.request_id == response.headers["x-request-id"]  # type: ignore[attr-defined]
    assert error_log.exc_info is not None  # the trace stays in server logs


def test_json_formatter_emits_one_json_object_with_request_id(
    app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        TestClient(app).get("/health")

    line = JsonFormatter().format(_request_log(caplog))
    payload = json.loads(line)
    assert payload["request_id"]
    assert payload["route"] == "/health"
    assert payload["status"] == 200
    assert isinstance(payload["duration_ms"], float)

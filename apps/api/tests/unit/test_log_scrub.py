"""T-412, §16.8: logs never hold passwords, tokens, cookies, emails or note text.

The auth paths are checked where they live (test_register, test_sessions), and so is
the LLM client (test_llm). This file covers the rest:
- a trip's notes, and the phone number and email inside them, reach no record;
- a worker crash whose exception echoes a note writes no note text;
- the formatter's second line: whatever slips through is masked in the output.

Each test reads the records two ways: as the code wrote them (nothing secret may be
passed at all), and as production writes them, one JSON line each.
"""

import json
import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.clock import get_clock
from app.core.config import get_app_settings
from app.core.logging import REDACTED, JsonFormatter
from app.integrations.places import get_places
from app.integrations.timezones import get_time_zones
from app.modules.auth.repository import get_user_repository
from app.modules.destinations.repository import get_destination_repo
from app.modules.jobs.repository import get_job_repo
from app.modules.trips.repository import get_trip_repo
from app.modules.trips.schemas import TripCreate
from tests.unit.job_fakes import FakeJobs
from tests.unit.test_generation_worker import Raises
from tests.unit.test_generation_worker import run as run_job
from tests.unit.test_generation_worker import setup as job_setup
from tests.unit.test_trips import (
    NOW,
    SETTINGS,
    URL,
    FakeDestinations,
    FakePlaces,
    FakeTimeZones,
    FakeTrips,
    FakeUsers,
    auth,
    valid_body,
)

NOTE = "Anniversary surprise. Call me on +91 98765 43210 or asha.rao@example.com"
NOTE_PARTS = ("Anniversary surprise", "98765 43210", "asha.rao@example.com")


def as_passed(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


def as_written(caplog: pytest.LogCaptureFixture) -> str:
    formatter = JsonFormatter()
    return "\n".join(formatter.format(r) for r in caplog.records)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_trip_repo] = lambda: FakeTrips()
    app.dependency_overrides[get_job_repo] = lambda: FakeJobs()
    app.dependency_overrides[get_time_zones] = lambda: FakeTimeZones()
    app.dependency_overrides[get_destination_repo] = lambda: FakeDestinations([])
    app.dependency_overrides[get_places] = lambda: FakePlaces(None)
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    yield TestClient(app)


def test_a_trips_notes_and_the_token_reach_no_record(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    headers = auth()
    with caplog.at_level(logging.DEBUG):
        created = client.post(URL, json=valid_body(notes=NOTE), headers=headers)
        client.get(f"{URL}/{created.json()['id']}", headers=headers)
        too_long = client.post(URL, json=valid_body(notes=NOTE * 10), headers=headers)

    assert (created.status_code, too_long.status_code) == (201, 422)
    assert any(r.getMessage() == "request" for r in caplog.records)
    token = headers["Authorization"].removeprefix("Bearer ")
    for logged in (as_passed(caplog), as_written(caplog)):
        for secret in (*NOTE_PARTS, token):
            assert secret not in logged


def test_a_crash_that_echoes_a_note_writes_no_note_text(caplog: pytest.LogCaptureFixture) -> None:
    try:
        TripCreate.model_validate({"notes": NOTE})
        raise AssertionError("a trip needs more than notes")
    except ValidationError as error:
        echoed = error
    echoed_parts = ("Anniversary", "asha.rao@example.com")  # Pydantic shortens the middle
    assert all(part in str(echoed) for part in echoed_parts)

    _, _, _, job_id, deps = job_setup(Raises(echoed))
    with caplog.at_level(logging.INFO):
        run_job(deps, job_id)

    crash = next(r for r in caplog.records if r.getMessage() == "job_crashed")
    line = json.loads(JsonFormatter().format(crash))
    assert "Traceback" in line["exc_info"] and "ValidationError" in line["exc_info"]
    assert not any(part in json.dumps(line) for part in (*echoed_parts, *NOTE_PARTS))


def written(message: str, **extra: object) -> dict[str, object]:
    record = logging.makeLogRecord({"msg": message, "levelname": "INFO", **extra})
    payload: dict[str, object] = json.loads(JsonFormatter().format(record))
    return payload


def test_secret_named_fields_are_never_written() -> None:
    line = written(
        "login",
        password="hunter2",
        notes="Anniversary",
        session={"Authorization": "Bearer abc", "refresh_token": "r1", "family_id": "f1"},
    )
    assert line["password"] == line["notes"] == REDACTED
    assert line["session"] == {
        "Authorization": REDACTED,
        "refresh_token": REDACTED,
        "family_id": "f1",
    }


def test_emails_and_tokens_are_masked_wherever_they_appear() -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1MSJ9.c2lnbmF0dXJl"
    line = written(
        "signed in as asha@example.com",
        detail="sent Bearer abc.def-123",
        seen=[jwt, "mongodb://app:s3cret@db.example.net/travelmet"],
    )
    text = json.dumps(line)
    for secret in ("asha@example.com", "abc.def-123", jwt, "s3cret"):
        assert secret not in text
    assert line["message"] == "signed in as [email]"


def test_ordinary_fields_are_written_as_they_are() -> None:
    fields = {
        "job_id": "6766d9a0c2a4e5b1f0a1b2c3",
        "user_id": "6766d9a0c2a4e5b1f0a1b2c4",
        "route": "/api/v1/trips/{trip_id}",
        "status": 404,
        "duration_ms": 12.5,
        "next": ["planner"],
        "reason": "places_unavailable",
    }
    line = written("request", **fields)
    assert {k: line[k] for k in fields} == fields

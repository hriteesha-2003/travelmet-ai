"""T-403 check: tokens and latency visible per job (PLAT-04).

`GET /jobs/{id}/llm-calls` lists the job's model calls with their tokens, latency and
outcome, and sums them. Only the job's owner sees them; never a prompt or an answer.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings, get_app_settings
from app.llm.calls import LlmCall, MemoryCallLog, get_call_log
from app.llm.metrics import summarise
from app.modules.auth.repository import UserRecord, get_user_repository
from app.modules.auth.tokens import create_access_token
from app.modules.jobs.repository import get_job_repo
from tests.unit.job_fakes import FakeJobs

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("t" * 64))
ALICE, BOB = str(ObjectId()), str(ObjectId())
NOW = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)
CALL_KEYS = {
    "node",
    "kind",
    "attempt",
    "provider",
    "model",
    "input_tokens",
    "output_tokens",
    "latency_ms",
    "outcome",
    "at",
}


class FakeUsers:
    async def get_by_id(self, user_id: str) -> UserRecord | None:
        return None


def call(
    job_id: str,
    *,
    kind: str = "generate",
    attempt: int = 1,
    outcome: str = "ok",
    tokens: tuple[int | None, int | None] = (900, 300),
    latency_ms: float = 12_000.0,
    minute: int = 0,
) -> LlmCall:
    return LlmCall(
        job_id=job_id,
        node="planner",
        kind=kind,  # type: ignore[arg-type]
        attempt=attempt,
        provider="ollama",
        model="qwen3:4b",
        input_tokens=tokens[0],
        output_tokens=tokens[1],
        latency_ms=latency_ms,
        outcome=outcome,
        created_at=NOW + timedelta(minutes=minute),
    )


@pytest.fixture
def jobs() -> FakeJobs:
    return FakeJobs()


@pytest.fixture
def log() -> MemoryCallLog:
    return MemoryCallLog()


@pytest.fixture
def client(app: FastAPI, jobs: FakeJobs, log: MemoryCallLog) -> TestClient:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_job_repo] = lambda: jobs
    app.dependency_overrides[get_call_log] = lambda: log
    return TestClient(app)


def auth(user_id: str = ALICE) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id, role="user", settings=SETTINGS, now=datetime.now(UTC)
    )
    return {"Authorization": f"Bearer {token}"}


def a_job(jobs: FakeJobs, user_id: str = ALICE) -> str:
    job_id = str(ObjectId())
    jobs.docs[job_id] = {
        "_id": ObjectId(job_id),
        "user_id": user_id,
        "trip_id": "t",
        "status": "succeeded",
    }
    return job_id


def get(client: TestClient, job_id: str, user_id: str = ALICE) -> Any:
    return client.get(f"/api/v1/jobs/{job_id}/llm-calls", headers=auth(user_id))


def test_the_owner_sees_each_call_and_the_totals(
    client: TestClient, jobs: FakeJobs, log: MemoryCallLog
) -> None:
    job_id = a_job(jobs)
    log.calls += [
        call(job_id, outcome="invalid_output", tokens=(1_000, 400), latency_ms=20_000.0),
        call(
            job_id, kind="repair", outcome="ok", tokens=(1_400, 350), latency_ms=8_000.0, minute=1
        ),
        call(a_job(jobs), latency_ms=99_000.0),  # another job's: not listed
    ]
    response = get(client, job_id)

    assert response.status_code == 200
    body = response.json()
    assert body["job_id"] == job_id
    assert [(c["kind"], c["outcome"]) for c in body["calls"]] == [
        ("generate", "invalid_output"),
        ("repair", "ok"),
    ]
    assert all(set(c) == CALL_KEYS for c in body["calls"])  # no prompt, no answer (§16.6)
    assert body["summary"] == {
        "calls": 2,
        "answered": 2,
        "outcomes": {"invalid_output": 1, "ok": 1},
        "input_tokens": 2_400,
        "output_tokens": 750,
        "calls_without_tokens": 0,
        "latency_ms": 28_000.0,
        "latency_p50_ms": 8_000.0,
        "latency_p95_ms": 20_000.0,
    }


def test_someone_elses_job_is_not_found_like_a_missing_one(
    client: TestClient, jobs: FakeJobs, log: MemoryCallLog
) -> None:
    job_id = a_job(jobs, user_id=BOB)
    log.calls.append(call(job_id))
    theirs, missing = get(client, job_id), get(client, str(ObjectId()))
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json()["error"]["code"] == missing.json()["error"]["code"] == "job_not_found"
    assert get(client, "not-an-id").status_code == 404


def test_a_job_with_no_calls_says_so(client: TestClient, jobs: FakeJobs) -> None:
    body = get(client, a_job(jobs)).json()
    assert body["calls"] == []
    assert body["summary"]["calls"] == 0 and body["summary"]["latency_p50_ms"] is None


def test_tokens_a_provider_did_not_report_are_counted_not_guessed() -> None:
    summary = summarise(
        [
            call("j", tokens=(900, 300)),
            call("j", tokens=(None, None), outcome="ok"),
            call("j", tokens=(None, None), outcome="llm_timeout", latency_ms=300_000.0),
        ]
    )
    assert (summary.input_tokens, summary.output_tokens) == (900, 300)
    assert summary.calls_without_tokens == 2
    assert summary.answered == 2 and summary.outcomes == {"llm_timeout": 1, "ok": 2}

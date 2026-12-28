"""`llm_calls` against a real MongoDB: record, list per job, 90-day TTL, and read through
`GET /jobs/{id}/llm-calls` (PLAT-04, §11.1, T-403)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.llm import calls
from app.llm.base import LlmError, Message
from app.llm.calls import CallContext, LlmClient, MongoCallLog
from app.llm.fake import FakeProvider
from app.main import create_app
from app.modules.auth.tokens import create_access_token
from app.modules.jobs import repository as jobs_repository
from tests.integration.test_jobs_mongodb import job_doc

pytestmark = pytest.mark.integration

MESSAGES = [Message("user", "hi")]
SCHEMA = {"type": "object"}


async def exercise_call_log() -> None:
    settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
    client = make_client(settings)
    db = client[settings.mongodb_db]
    try:
        await ensure_indexes(db, {calls.COLLECTION: calls.INDEXES})
        log = MongoCallLog(db)
        start = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)
        ticks = iter(start + timedelta(seconds=s) for s in range(10))
        fake = FakeProvider(['{"a": 1}', LlmError("llm_timeout", "slow", "fake", 300_000.0)])
        llm = LlmClient(fake, log, clock=lambda: next(ticks))

        await llm.generate_structured(
            MESSAGES, SCHEMA, context=CallContext(node="planner", job_id="job_a")
        )
        with pytest.raises(LlmError):
            await llm.generate_structured(
                MESSAGES, SCHEMA, context=CallContext(node="planner", job_id="job_a", attempt=2)
            )
        fake.add("{}")
        await llm.generate_structured(
            MESSAGES, SCHEMA, context=CallContext(node="planner", job_id="job_b")
        )

        job_a = await log.list_for_job("job_a")
        assert [(c.attempt, c.outcome) for c in job_a] == [(1, "ok"), (2, "llm_timeout")]
        assert job_a[1].latency_ms == 300_000.0 and job_a[1].output_tokens is None
        assert job_a[0].created_at == start  # stored and read back as aware UTC
        assert len(await log.list_for_job("job_b")) == 1

        stored = await db[calls.COLLECTION].find_one({"job_id": "job_b"})
        assert stored is not None
        assert set(stored) - {"_id"} == {
            "job_id", "node", "kind", "attempt", "provider", "model",
            "input_tokens", "output_tokens", "latency_ms", "outcome", "created_at",
        }  # fmt: skip

        indexes = await db[calls.COLLECTION].index_information()
        assert indexes["created_at_ttl"]["expireAfterSeconds"] == 90 * 24 * 3600
        assert "job_id_created_at" in indexes
    finally:
        await client.drop_database(settings.mongodb_db)
        await client.close()


def test_llm_call_log() -> None:
    asyncio.run(exercise_call_log())


def test_a_jobs_calls_through_the_api() -> None:
    """T-403 check, end to end: the owner reads a job's calls and totals from MongoDB."""
    settings = Settings(
        app_env="test",
        mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}",
        jwt_secret=SecretStr("j" * 64),
    )
    alice = str(ObjectId())
    app = create_app(settings)
    with TestClient(app) as client:
        db: Database = app.state.db
        job = job_doc("trip-1", user_id=alice, status="succeeded")
        job["_id"] = ObjectId()
        job_id = str(job["_id"])
        at = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)

        async def insert() -> None:
            await db[jobs_repository.COLLECTION].insert_one(job)
            log = MongoCallLog(db)
            for n, (outcome, latency) in enumerate([("invalid_output", 20_000.0), ("ok", 8_000.0)]):
                await log.record(
                    calls.LlmCall(
                        job_id=job_id,
                        node="planner",
                        kind="repair" if n else "generate",
                        attempt=1,
                        provider="ollama",
                        model="qwen3:4b",
                        input_tokens=1_000,
                        output_tokens=300,
                        latency_ms=latency,
                        outcome=outcome,
                        created_at=at + timedelta(seconds=n),
                    )
                )

        assert client.portal is not None
        try:
            client.portal.call(insert)
            token = create_access_token(
                user_id=alice, role="user", settings=settings, now=datetime.now(UTC)
            )
            response = client.get(
                f"/api/v1/jobs/{job_id}/llm-calls", headers={"Authorization": f"Bearer {token}"}
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert [c["outcome"] for c in body["calls"]] == ["invalid_output", "ok"]
            summary = body["summary"]
            assert (summary["calls"], summary["input_tokens"], summary["latency_ms"]) == (
                2,
                2_000,
                28_000.0,
            )
        finally:
            client.portal.call(lambda: db.client.drop_database(settings.mongodb_db))

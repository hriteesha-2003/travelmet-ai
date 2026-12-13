import asyncio

from app.workers.jobs import ping
from app.workers.settings import WorkerSettings


def test_ping_job_echoes_message_and_job_id() -> None:
    result = asyncio.run(ping({"job_id": "abc"}, "hello"))

    assert result == {"reply": "hello", "job_id": "abc"}


def test_ping_is_registered_with_the_worker() -> None:
    assert ping in WorkerSettings.functions

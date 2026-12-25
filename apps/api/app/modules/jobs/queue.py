"""Handing jobs to the arq worker (ADR 0001: all arq use stays here and in app/workers).

The job's state lives in MongoDB (PLAT-01); Redis only carries "run job X for user Y".
The arq job id is our job id, so a job can never be queued twice.

`is_alive` answers "will a worker still run or finish this job?": queued, deferred or
in progress. After a worker crash arq keeps the job queued and runs it again (§13.3),
so that is alive too. Complete or not found while MongoDB still says active means the
job was lost (the API died before queueing it, or arq gave up after its retries).
"""

from typing import Annotated, Protocol

from arq.connections import ArqRedis
from arq.jobs import Job as ArqJob
from arq.jobs import JobStatus
from fastapi import Depends, Request
from redis.exceptions import RedisError

from app.core.errors import DependencyDown

GENERATE_FUNCTION = "generate_trip"  # registered in app/workers/settings.py
REVIEW_FUNCTION = "resume_review"
ASSISTANT_FUNCTION = "answer_question"  # T-303
_ALIVE = {JobStatus.queued, JobStatus.deferred, JobStatus.in_progress}


class JobQueue(Protocol):
    async def enqueue_generation(self, *, job_id: str, user_id: str) -> None: ...

    async def enqueue_review(self, *, job_id: str, user_id: str) -> None: ...

    async def is_alive(self, job_id: str) -> bool: ...


class AssistantQueue(JobQueue, Protocol):
    """The queue as the assistant's endpoint uses it (T-303)."""

    async def enqueue_assistant(self, *, job_id: str, user_id: str) -> None: ...


class ArqJobQueue:
    def __init__(self, redis: ArqRedis) -> None:
        self._redis = redis

    async def enqueue_generation(self, *, job_id: str, user_id: str) -> None:
        await self._enqueue(GENERATE_FUNCTION, job_id, user_id)

    async def enqueue_review(self, *, job_id: str, user_id: str) -> None:
        await self._enqueue(REVIEW_FUNCTION, job_id, user_id)

    async def enqueue_assistant(self, *, job_id: str, user_id: str) -> None:
        await self._enqueue(ASSISTANT_FUNCTION, job_id, user_id)

    async def _enqueue(self, function: str, job_id: str, user_id: str) -> None:
        try:
            await self._redis.enqueue_job(function, job_id, user_id, _job_id=job_id)
        except (RedisError, OSError) as error:
            raise DependencyDown("job queue unreachable") from error

    async def is_alive(self, job_id: str) -> bool:
        try:
            queue_name = self._redis.default_queue_name
            status = await ArqJob(job_id, self._redis, _queue_name=queue_name).status()
        except (RedisError, OSError) as error:
            raise DependencyDown("job queue unreachable") from error
        return status in _ALIVE


def get_job_queue(request: Request) -> JobQueue:
    queue: JobQueue = ArqJobQueue(request.app.state.redis)
    return queue


JobQueueDep = Annotated[JobQueue, Depends(get_job_queue)]


def get_assistant_queue(request: Request) -> AssistantQueue:
    return ArqJobQueue(request.app.state.redis)


AssistantQueueDep = Annotated[AssistantQueue, Depends(get_assistant_queue)]

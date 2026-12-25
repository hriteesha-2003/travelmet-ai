"""The assistant's history (ASST-06, T-301) and asking it a question (ASST-02,
PLAT-09, T-303).

`POST /trips/{id}/assistant/messages`, in order:

1. The demo account may ask only when it may plan (403 `demo_read_only`, §16.2): an
   answer is model calls, like a plan.
2. The trip must be yours (404 `trip_not_found`).
3. The assistant must be on: LLM_DAILY_GENERATION_CAP=0 means no model calls on this
   server (503 `assistant_off`, §20.1).
4. No job may be active for the trip (409 `job_active`, with its id and type): while
   a plan is being made it is about to change, and one answer is written at a time.
5. The user must be under the chat limit, 30 questions an hour by default (429
   `rate_limited` with `Retry-After`, PLAT-09). A refusal after this gives it back.
6. The job is saved `queued` (type `assistant`), the question added to the chat,
   event `job.queued` written and the job queued. If the queue is down the question
   is taken back out, the job fails at once and the user gets 503: never a question
   no one will answer.

The worker writes the answer (app/workers/assistant.py): `assistant.delta` events as
it is written, then the reply in the chat and `job.succeeded`.
"""

import logging
import math
from datetime import datetime
from typing import Any, Protocol

from bson import ObjectId

from app.core.db import Document
from app.core.errors import AppError, DependencyDown, service_unavailable
from app.core.ownership import not_found
from app.core.rate_limit import RateLimiter
from app.core.rate_limit import rate_limited as limit_error
from app.modules.assistant.schemas import Conversation, Message, MessageAccepted
from app.modules.auth.permissions import ensure_can_generate
from app.modules.auth.tokens import Role
from app.modules.jobs.events import EventStore
from app.modules.jobs.queue import AssistantQueue
from app.modules.jobs.repository import ActiveJobExists, JobRepository
from app.modules.jobs.service import busy, end_job, settle_if_lost
from app.modules.trips.repository import TripRepository

logger = logging.getLogger(__name__)

QUEUE_DOWN = {"code": "service_unavailable", "message": "The assistant couldn't be reached."}


class Trips(Protocol):
    async def get(self, *, user_id: str, trip_id: str) -> Document | None: ...


class Conversations(Protocol):
    async def get(self, *, user_id: str, trip_id: str) -> Document | None: ...


class ConversationStore(Conversations, Protocol):
    async def append(
        self, *, user_id: str, trip_id: str, messages: list[dict[str, Any]], now: datetime
    ) -> None: ...

    async def remove(self, *, user_id: str, trip_id: str, message_id: str) -> None: ...


def assistant_off() -> AppError:
    return AppError(503, "assistant_off", "The trip assistant is switched off on this server.")


def chat_limited(retry_after_s: int) -> AppError:
    minutes = max(1, math.ceil(retry_after_s / 60))
    return limit_error(
        retry_after_s,
        f"You can ask the assistant again in {minutes} minute{'s' if minutes != 1 else ''}.",
    )


async def history(
    trips: Trips, conversations: Conversations, *, user_id: str, trip_id: str
) -> Conversation:
    """The trip's chat, oldest first. Another user's trip is a 404, as a missing one
    (AUTH-04); a trip with no chat yet has an empty one."""
    if await trips.get(user_id=user_id, trip_id=trip_id) is None:
        raise not_found("trip")
    doc = await conversations.get(user_id=user_id, trip_id=trip_id) or {}
    return Conversation(
        trip_id=trip_id,
        messages=[Message.model_validate(m) for m in doc.get("messages", [])],
        updated_at=doc.get("updated_at"),
    )


async def send(
    trips: TripRepository,
    conversations: ConversationStore,
    jobs: JobRepository,
    queue: AssistantQueue,
    limiter: RateLimiter,
    events: EventStore,
    *,
    user_id: str,
    role: Role,
    trip_id: str,
    text: str,
    limit: int,
    window_s: int,
    now: datetime,
    live_demo: bool = False,
    daily_cap: int | None = None,
) -> MessageAccepted:
    """Save the question and queue its answer. See the module docstring."""
    ensure_can_generate(role, live_demo=live_demo)
    if await trips.get(user_id=user_id, trip_id=trip_id) is None:
        raise not_found("trip")
    if daily_cap == 0:
        raise assistant_off()
    active = await jobs.active_for_trip(user_id=user_id, trip_id=trip_id)
    active = await settle_if_lost(jobs, trips, events, queue, active, now)
    if active is not None:
        raise busy(active)

    key = f"chat:{user_id}"  # every trip of the user's counts (PLAT-09: per user)
    try:
        decision = await limiter.hit(key, limit=limit, window_s=window_s, now=now)
    except DependencyDown:
        raise service_unavailable() from None
    if not decision.allowed:
        raise chat_limited(decision.retry_after_s)

    async def give_back() -> None:
        await limiter.release(key, decision.token or "")

    oid = ObjectId()
    job_id = str(oid)
    question = Message(id=str(ObjectId()), role="user", text=text, created_at=now, job_id=job_id)
    doc: dict[str, Any] = {
        "_id": oid,
        "user_id": user_id,
        "trip_id": trip_id,
        "type": "assistant",
        "status": "queued",
        "thread_id": job_id,
        "message_id": question.id,
        "attempts": 0,
        "error": None,
        "result": None,
        "created_at": now,
        "updated_at": now,
    }
    try:
        await jobs.insert(doc)
    except ActiveJobExists:  # another request for this trip won the race
        await give_back()
        raise busy(await jobs.active_for_trip(user_id=user_id, trip_id=trip_id)) from None
    await conversations.append(
        user_id=user_id, trip_id=trip_id, messages=[question.model_dump()], now=now
    )
    await events.append(
        user_id=user_id, job_id=job_id, type="job.queued", message="Waiting for the assistant",
        now=now,
    )  # fmt: skip
    try:
        await queue.enqueue_assistant(job_id=job_id, user_id=user_id)
    except DependencyDown:
        logger.warning("job_queue_unreachable", extra={"job_id": job_id, "user_id": user_id})
        await conversations.remove(user_id=user_id, trip_id=trip_id, message_id=question.id)
        await end_job(jobs, trips, events, doc, error=QUEUE_DOWN, now=now)
        await give_back()
        raise service_unavailable() from None
    return MessageAccepted(job_id=job_id, message=question)

"""The `answer_question` job: one answer from the trip assistant (§10.9, ASST-01–ASST-03,
T-303).

1. Claim the job (queued → running, attempts + 1) and write `job.started`. A job
   that already ended is skipped. A second attempt, after a worker crash, isn't run
   again: part of the answer may already be on screen, and writing it again would
   repeat it. It ends `job_lost`, with a reply that says so.
2. Load what the assistant sees: the trip, its current version, the saved preferences
   and the chat before the question (app/assistant/context.py).
3. Run the graph (app/assistant/graph.py) within the job timeout. The answer is
   written as `assistant.delta` events, a few words at a time (`DeltaWriter`), so the
   browser shows it as it is written (ASST-02). Lookups write `node.progress`.
4. Save the reply in the chat with the lookups it used, what was unavailable and the
   change it proposes (T-304), end the job `succeeded` with the reply's id, then write
   `job.succeeded` with the reply.

A failure saves a reply that says, in our words, that no answer could be written
(`failed: true`), ends the job `failed` and writes `job.failed`. Nothing here changes
the trip or its plan: a change the traveller wants goes through Apply (T-304).
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from bson import ObjectId

from app.assistant.context import AssistantContext, Said, load_context
from app.assistant.graph import AssistantDeps, AssistantGraph
from app.assistant.tools import Tools
from app.core.clock import Clock
from app.core.db import Document
from app.llm.base import LlmError
from app.llm.calls import LlmClient
from app.modules.assistant.repository import ConversationRepository
from app.modules.assistant.schemas import MAX_MESSAGE_CHARS, Message, ToolUse
from app.modules.itinerary.repository import VersionRepository
from app.modules.jobs.events import EventStore
from app.modules.jobs.repository import JobRepository
from app.modules.jobs.service import end_job
from app.modules.trips.repository import TripRepository
from app.modules.users.preferences_repository import PreferencesRepository

logger = logging.getLogger(__name__)

NODE = "assistant"
DELTA_CHARS = 48  # an event once this much of the answer has gathered…
DELTA_WAIT_S = 0.25  # …or this long after the last one, whichever comes first
MESSAGES = {  # what the traveller reads when no answer could be written (§17)
    "llm_unavailable": "The assistant couldn't answer: the model isn't responding. Ask again "
    "in a moment.",
    "job_timeout": "The assistant took too long to answer. Ask again.",
    "job_lost": "The assistant stopped part-way through answering. Ask again.",
    "question_missing": "Your question couldn't be found. Ask it again.",
    "trip_not_found": "This trip no longer exists.",
    "internal_error": "Something went wrong while answering. Ask again.",
}


@dataclass(frozen=True)
class AssistantJobDeps:
    jobs: JobRepository
    trips: TripRepository
    versions: VersionRepository
    preferences: PreferencesRepository
    conversations: ConversationRepository
    events: EventStore
    graph: AssistantGraph
    llm: LlmClient
    tools: Tools
    clock: Clock
    timeout_s: float
    delta_chars: int = DELTA_CHARS
    delta_wait_s: float = DELTA_WAIT_S
    monotonic: Callable[[], float] = field(default=time.monotonic)


class DeltaWriter:
    """Batches the answer's pieces into `assistant.delta` events, in order: one when
    `min_chars` have gathered or `max_wait_s` has passed since the last, and the rest
    at `flush()`. One event per token would be hundreds of writes per answer."""

    def __init__(self, deps: AssistantJobDeps, *, user_id: str, job_id: str) -> None:
        self._deps, self._user_id, self._job_id = deps, user_id, job_id
        self._pieces: list[str] = []
        self._size = 0
        self._last = deps.monotonic()
        self.written = 0  # events so far

    async def __call__(self, piece: str) -> None:
        self._pieces.append(piece)
        self._size += len(piece)
        waited = self._deps.monotonic() - self._last
        if self._size >= self._deps.delta_chars or waited >= self._deps.delta_wait_s:
            await self.flush()

    async def flush(self) -> None:
        if not self._pieces:
            return
        text = "".join(self._pieces)
        self._pieces.clear()
        self._size = 0
        self._last = self._deps.monotonic()
        self.written += 1
        await self._deps.events.append(
            user_id=self._user_id,
            job_id=self._job_id,
            type="assistant.delta",
            node=NODE,
            message="Writing the answer",
            data={"text": text},
            now=self._deps.clock(),
        )


class Unanswerable(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def answer_question(ctx: dict[str, Any], job_id: str, user_id: str) -> dict[str, Any]:
    """arq entry point. Dependencies are built once per worker, in `startup`."""
    deps: AssistantJobDeps = ctx["assistant"]
    return await run_answer(deps, job_id=job_id, user_id=user_id)


async def run_answer(deps: AssistantJobDeps, *, job_id: str, user_id: str) -> dict[str, Any]:
    job = await deps.jobs.claim(user_id=user_id, job_id=job_id, now=deps.clock())
    if job is None:
        logger.info("job_skipped", extra={"job_id": job_id, "user_id": user_id})
        return {"outcome": "skipped"}
    log = {"job_id": job_id, "user_id": user_id, "attempt": job["attempts"]}
    if job["attempts"] > 1:
        return await _fail(deps, job, "job_lost", reply=True)
    await deps.events.append(
        user_id=user_id, job_id=job_id, type="job.started", message="Reading your question",
        data={"attempt": job["attempts"]}, now=deps.clock(),
    )  # fmt: skip

    writer = DeltaWriter(deps, user_id=user_id, job_id=job_id)

    async def progress(node: str, message: str) -> None:
        await deps.events.append(
            user_id=user_id, job_id=job_id, type="node.progress", node=node, message=message,
            now=deps.clock(),
        )  # fmt: skip

    try:
        async with asyncio.timeout(deps.timeout_s):
            context = await _context(deps, job)
            reply = await deps.graph.reply(
                AssistantDeps(
                    llm=deps.llm,
                    tools=deps.tools,
                    job_id=job_id,
                    on_delta=writer,
                    progress=progress,
                ),
                context,
            )
            await writer.flush()
    except Unanswerable as unanswerable:
        # No trip, or no question: there is no chat to answer in.
        return await _fail(deps, job, unanswerable.code, reply=False)
    except TimeoutError:
        return await _fail(deps, job, "job_timeout", reply=True)
    except LlmError as error:
        logger.info("assistant_llm_failed", extra={**log, "code": error.code})
        return await _fail(deps, job, "llm_unavailable", reply=True)
    except Exception:
        logger.exception("job_crashed", extra=log)
        return await _fail(deps, job, "internal_error", reply=True)

    now = deps.clock()
    message = Message(
        id=str(ObjectId()),
        role="assistant",
        text=reply.text[:MAX_MESSAGE_CHARS],
        created_at=now,
        job_id=job_id,
        tools=[ToolUse(name=t.name, status=t.status) for t in reply.tools],
        notices=reply.notices,
        proposal=reply.proposal,
    )
    await deps.conversations.append(
        user_id=user_id, trip_id=job["trip_id"], messages=[message.model_dump()], now=now
    )
    finished = await deps.jobs.finish(
        user_id=user_id,
        job_id=job_id,
        status="succeeded",
        result={"version_id": None, "message_id": message.id},
        now=now,
    )
    if finished:  # else it already ended (lost) and has its terminal event
        await deps.events.append(
            user_id=user_id,
            job_id=job_id,
            type="job.succeeded",
            message="Answered",
            data={"message": message.model_dump(mode="json")},
            now=now,
        )
    logger.info("assistant_answered", extra={**log, "deltas": writer.written})
    return {"outcome": "succeeded", "message_id": message.id}


async def _context(deps: AssistantJobDeps, job: Document) -> AssistantContext:
    user_id, trip_id = job["user_id"], job["trip_id"]
    chat = await deps.conversations.get(user_id=user_id, trip_id=trip_id) or {}
    messages: list[dict[str, Any]] = chat.get("messages", [])
    at = next((i for i, m in enumerate(messages) if m.get("id") == job.get("message_id")), None)
    if at is None:
        raise Unanswerable("question_missing")
    history = tuple(
        Said(role=m["role"], text=m["text"]) for m in messages[:at] if not m.get("failed")
    )
    context = await load_context(
        deps.trips, deps.versions, deps.preferences, user_id=user_id, trip_id=trip_id,
        question=messages[at]["text"], history=history, today=deps.clock().date(),
    )  # fmt: skip
    if context is None:
        raise Unanswerable("trip_not_found")
    return context


async def _fail(deps: AssistantJobDeps, job: Document, code: str, *, reply: bool) -> dict[str, Any]:
    """End the job `failed` with our message; with `reply`, also say it in the chat, so
    the question doesn't sit there unanswered."""
    now = deps.clock()
    message = MESSAGES[code]
    if reply:
        said = Message(
            id=str(ObjectId()), role="assistant", text=message, created_at=now,
            job_id=str(job["_id"]), failed=True,
        )  # fmt: skip
        await deps.conversations.append(
            user_id=job["user_id"], trip_id=job["trip_id"], messages=[said.model_dump()], now=now
        )
    await end_job(
        deps.jobs, deps.trips, deps.events, job, error={"code": code, "message": message}, now=now
    )
    logger.info(
        "job_failed", extra={"job_id": str(job["_id"]), "user_id": job["user_id"], "code": code}
    )
    return {"outcome": "failed", "code": code}

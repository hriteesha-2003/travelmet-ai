"""Every LLM call, recorded: the `llm_calls` collection and `LlmClient` (PLAT-04, §11.1).

Nodes call the model through `LlmClient`, never a provider directly, so no call can
skip the record. One document per call, success or failure:

    {job_id, node, kind, attempt, provider, model, input_tokens, output_tokens,
     latency_ms, outcome, created_at}

`outcome` is "ok", "truncated" (the answer hit the token limit), "invalid_output" (it
broke the schema; set by the T-118 helper) or an `LlmError` code.
Records hold no prompt or answer text and no personal data, and expire after 90 days
(§16.9). A failed write is logged and ignored: metrics must never fail a plan.
"""

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Protocol

from fastapi import Depends
from pymongo import ASCENDING, IndexModel

from app.core.clock import Clock, system_clock
from app.core.db import Database, DbDep
from app.llm.base import (
    GenerateOptions,
    JsonSchema,
    LlmError,
    LlmProvider,
    LlmResponse,
    Message,
    OnDelta,
    TextStreaming,
)

logger = logging.getLogger(__name__)

COLLECTION = "llm_calls"
RETENTION = timedelta(days=90)
INDEXES = [
    IndexModel([("job_id", ASCENDING), ("created_at", ASCENDING)], name="job_id_created_at"),
    IndexModel(
        [("created_at", ASCENDING)],
        expireAfterSeconds=int(RETENTION.total_seconds()),
        name="created_at_ttl",
    ),
]

# "repair": T-118's one schema-repair retry; "stream": a streamed text answer (T-302)
CallKind = Literal["generate", "repair", "stream"]


@dataclass(frozen=True)
class CallContext:
    """Where a call happens. Only internal ids; nothing about the user (§16.6)."""

    node: str  # the graph node, e.g. "planner"
    job_id: str | None = None  # None outside a job (scripts, evaluation runs)
    attempt: int = 1  # Planner attempt, 1 to 3 (§10.5)
    kind: CallKind = "generate"


@dataclass(frozen=True)
class LlmCall:
    job_id: str | None
    node: str
    kind: CallKind
    attempt: int
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: float
    outcome: str
    created_at: datetime

    def to_document(self) -> dict[str, Any]:
        return asdict(self)


class CallLog(Protocol):
    async def record(self, call: LlmCall) -> None: ...


class CallReader(Protocol):
    async def list_for_job(self, job_id: str) -> list[LlmCall]: ...


class MongoCallLog:
    def __init__(self, db: Database) -> None:
        self._calls = db[COLLECTION]

    async def record(self, call: LlmCall) -> None:
        try:
            await self._calls.insert_one(call.to_document())
        except Exception:
            logger.warning("llm_call_record_failed", exc_info=True, extra={"job_id": call.job_id})

    async def list_for_job(self, job_id: str) -> list[LlmCall]:
        """The calls of one job, oldest first. Callers check job ownership first."""
        cursor = self._calls.find({"job_id": job_id}, {"_id": 0}).sort("created_at", ASCENDING)
        return [LlmCall(**doc) async for doc in cursor]


def get_call_log(db: DbDep) -> MongoCallLog:
    return MongoCallLog(db)


CallLogDep = Annotated[MongoCallLog, Depends(get_call_log)]


class MemoryCallLog:
    """Keeps calls in a list: for tests and for scripts that run without MongoDB."""

    def __init__(self) -> None:
        self.calls: list[LlmCall] = []

    async def record(self, call: LlmCall) -> None:
        self.calls.append(call)

    async def list_for_job(self, job_id: str) -> list[LlmCall]:
        return [c for c in self.calls if c.job_id == job_id]


class LlmClient:
    """A provider plus the call log. The one way node code talks to a model."""

    def __init__(self, provider: LlmProvider, log: CallLog, clock: Clock = system_clock) -> None:
        self._provider = provider
        self._log = log
        self._clock = clock

    @property
    def provider(self) -> LlmProvider:
        return self._provider

    async def generate_structured(
        self,
        messages: list[Message],
        output_schema: JsonSchema,
        options: GenerateOptions | None = None,
        *,
        context: CallContext,
        outcome_of: Callable[[LlmResponse], str] | None = None,
    ) -> LlmResponse:
        """Call the model and record it. `outcome_of` names the recorded outcome of an
        answered call (the T-118 helper passes one that checks the schema); by default
        it is "ok", or "truncated" when the answer was cut off.
        """
        try:
            response = await self._provider.generate_structured(messages, output_schema, options)
        except LlmError as error:
            await self._record(context, error.code, latency_ms=error.latency_ms)
            raise
        except Exception:
            await self._record(context, "internal_error", latency_ms=0.0)
            raise
        outcome = outcome_of(response) if outcome_of else default_outcome(response)
        await self._record(
            context,
            outcome,
            latency_ms=response.usage.latency_ms,
            model=response.usage.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        return response

    async def stream_text(
        self,
        messages: list[Message],
        options: GenerateOptions | None = None,
        *,
        context: CallContext,
        on_delta: OnDelta,
    ) -> LlmResponse:
        """Stream a plain-text answer to `on_delta` and record the call, as above."""
        if not isinstance(self._provider, TextStreaming):
            raise LlmError(
                "llm_bad_request", "This model provider can't stream text.", self._provider.name
            )
        try:
            response = await self._provider.stream_text(messages, options, on_delta)
        except LlmError as error:
            await self._record(context, error.code, latency_ms=error.latency_ms)
            raise
        except Exception:
            await self._record(context, "internal_error", latency_ms=0.0)
            raise
        await self._record(
            context,
            default_outcome(response),
            latency_ms=response.usage.latency_ms,
            model=response.usage.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        return response

    async def _record(
        self,
        context: CallContext,
        outcome: str,
        *,
        latency_ms: float,
        model: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        await self._log.record(
            LlmCall(
                job_id=context.job_id,
                node=context.node,
                kind=context.kind,
                attempt=context.attempt,
                provider=self._provider.name,
                model=model or self._provider.model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=latency_ms,
                outcome=outcome,
                created_at=self._clock(),
            )
        )


def default_outcome(response: LlmResponse) -> str:
    return "truncated" if response.finish_reason == "length" else "ok"

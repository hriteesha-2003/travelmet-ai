"""The LLM provider interface (blueprint §10.7, PLAN-12, T-117).

One method, `generate_structured(messages, output_schema, options)`, implemented by
Ollama, an OpenAI-compatible API and a scripted fake for tests. Node logic only ever
sees this interface, so the provider is a configuration choice (PLAN-12).

A provider is transport only: it sends the messages with the JSON schema the output
must follow and returns the model's raw text plus usage. Parsing that text into a
Pydantic model, and the one schema-repair retry, belong to T-118's helper; recording
each call in `llm_calls` belongs to `LlmClient` (app/llm/calls.py).

Failures raise `LlmError` with a stable code. Unlike data adapters, which return
`Unavailable` and let the plan continue, the Planner cannot work without its model.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import httpx

logger = logging.getLogger(__name__)

Role = Literal["system", "user", "assistant"]
JsonSchema = dict[str, Any]
FinishReason = Literal["stop", "length", "other"]

# Stable codes for `LlmError.code`. The job fails `llm_unavailable` (§13.3) for the
# first five; `llm_invalid_output` comes from the structured-output helper (T-118).
LlmErrorCode = Literal[
    "llm_timeout",  # no answer within LLM_TIMEOUT_S
    "llm_unavailable",  # unreachable, or 5xx after retries
    "llm_rate_limited",  # 429 after retries
    "llm_bad_request",  # 4xx: wrong model name, bad key, unsupported option
    "llm_bad_response",  # 200 with a body we cannot read
    "llm_invalid_output",  # the answer broke the schema, and so did its one repair (§17)
]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True)
class GenerateOptions:
    """Per-call settings. Temperature is low for the Planner (§10.5)."""

    temperature: float = 0.2
    seed: int | None = None  # fixed in evaluation runs where the provider supports it
    max_output_tokens: int | None = None
    schema_name: str = "output"  # some OpenAI-compatible APIs require a name


@dataclass(frozen=True)
class Usage:
    """What PLAT-04 stores per call. Token counts are None when a provider omits them."""

    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: float


@dataclass(frozen=True)
class LlmResponse:
    content: str  # the model's raw text, expected to be JSON matching the schema
    finish_reason: FinishReason  # "length" means the output was cut off
    usage: Usage


@dataclass
class LlmError(Exception):
    code: LlmErrorCode
    message: str
    provider: str
    latency_ms: float = 0.0
    status: int | None = None  # the HTTP status, when there was one
    details: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


class LlmProvider(Protocol):
    """Anything that can answer a structured request. See the module docstring."""

    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    async def generate_structured(
        self,
        messages: list[Message],
        output_schema: JsonSchema,
        options: GenerateOptions | None = None,
    ) -> LlmResponse: ...


def finish_reason(reason: object) -> FinishReason:
    """Map a provider's stop reason. "length" means the output was cut off."""
    return "stop" if reason == "stop" else "length" if reason == "length" else "other"


def token_count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# --- HTTP transport shared by the Ollama and OpenAI-compatible adapters -----------------

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


@dataclass(frozen=True)
class Transport:
    client: httpx.AsyncClient
    timeout_s: float
    retries: int = 2  # §13.3: 2 transport retries
    backoff_s: float = 0.5


async def post_json(
    transport: Transport,
    url: str,
    body: dict[str, Any],
    *,
    provider: str,
    headers: dict[str, str] | None = None,
) -> tuple[Any, float]:
    """POST a JSON body; return (parsed JSON, latency ms of the successful attempt).

    Retries connection errors, 429 and 5xx with backoff. Never retries a timeout (the
    model would only run out of time again) or another 4xx (the request is wrong).
    Prompts and answers are never logged (§16.8); only outcome and timing are.
    """
    attempts = transport.retries + 1
    for attempt in range(1, attempts + 1):
        if attempt > 1:
            await asyncio.sleep(transport.backoff_s * 2 ** (attempt - 2))
        started = time.perf_counter()

        def elapsed(start: float = started) -> float:
            return round((time.perf_counter() - start) * 1000, 1)

        try:
            response = await transport.client.post(
                url, json=body, headers=headers, timeout=transport.timeout_s
            )
        except httpx.TimeoutException:
            raise LlmError(
                "llm_timeout",
                f"{provider} did not answer within {transport.timeout_s:g} s.",
                provider,
                elapsed(),
            ) from None
        except httpx.HTTPError as exc:
            error = LlmError("llm_unavailable", f"{provider} could not be reached.", provider)
            _log_attempt(provider, attempt, type(exc).__name__, elapsed())
            if attempt == attempts:
                error.latency_ms = elapsed()
                raise error from None
            continue

        if response.status_code == 200:
            try:
                return response.json(), elapsed()
            except ValueError:
                raise LlmError(
                    "llm_bad_response", f"{provider} sent invalid JSON.", provider, elapsed(), 200
                ) from None

        status = response.status_code
        _log_attempt(provider, attempt, str(status), elapsed())
        if status in RETRYABLE_STATUS and attempt < attempts:
            continue
        code: LlmErrorCode = (
            "llm_rate_limited"
            if status == 429
            else "llm_unavailable"
            if status >= 500
            else "llm_bad_request"
        )
        raise LlmError(
            code,
            f"{provider} answered {status}: {_error_text(response)}",
            provider,
            elapsed(),
            status,
        )
    raise AssertionError("unreachable")  # the loop always returns or raises


def _log_attempt(provider: str, attempt: int, outcome: str, duration_ms: float) -> None:
    logger.info(
        "llm_attempt_failed",
        extra={
            "provider": provider,
            "attempt": attempt,
            "outcome": outcome,
            "duration_ms": duration_ms,
        },
    )


def _error_text(response: httpx.Response) -> str:
    """The provider's own error message, short. Error bodies hold no prompt text."""
    try:
        data = response.json()
    except ValueError:
        return response.text[:200] or response.reason_phrase
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        error = error.get("message")
    return str(error or response.reason_phrase)[:200]

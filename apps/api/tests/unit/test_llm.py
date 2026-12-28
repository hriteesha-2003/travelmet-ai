"""T-117 check: the same test suite passes against a fake provider (PLAN-12, PLAT-04).

`CONTRACT` tests run three times: against Ollama and an OpenAI-compatible API (HTTP
mocked with respx, answers hand-made in each API's JSON shape) and against
`FakeProvider`. Node code can therefore be tested with the fake and run on either.
"""

import asyncio
import json
import logging
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any, Protocol, cast

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.core.config import Settings
from app.core.db import Database
from app.llm.base import GenerateOptions, LlmError, LlmErrorCode, LlmProvider, Message, Transport
from app.llm.calls import COLLECTION, CallContext, LlmCall, LlmClient, MemoryCallLog, MongoCallLog
from app.llm.factory import make_llm_provider
from app.llm.fake import FakeProvider, FakeReply
from app.llm.ollama import OllamaProvider
from app.llm.openai_compatible import OpenAICompatibleProvider

OLLAMA = "http://ollama.test"
HOSTED = "https://llm.test/api/v1"
SCHEMA = {
    "type": "object",
    "properties": {"reply": {"type": "string"}},
    "required": ["reply"],
}
MESSAGES = [
    Message("system", "Answer in JSON."),
    Message("user", "Plan a morning near Amber Fort."),
]
ANSWER = '{"reply": "ready"}'
NOW = datetime(2027, 1, 3, 10, 12, tzinfo=UTC)

# Failure kinds every provider must report with the same code.
FAILURES: dict[str, LlmErrorCode] = {
    "timeout": "llm_timeout",
    "unreachable": "llm_unavailable",
    "server_error": "llm_unavailable",
    "rate_limited": "llm_rate_limited",
    "bad_request": "llm_bad_request",
    "bad_json": "llm_bad_response",
    "no_content": "llm_bad_response",
}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def transport(client: httpx.AsyncClient, retries: int = 2) -> Transport:
    return Transport(client=client, timeout_s=5, retries=retries, backoff_s=0)


# --- Harnesses: one way to script each provider ------------------------------------------


class Harness(Protocol):
    provider: LlmProvider

    def ok(self, content: str, *, truncated: bool = False) -> None: ...

    def fail(self, kind: str) -> None: ...

    def last_request(self) -> tuple[list[dict[str, str]], dict[str, Any]]: ...


class HttpHarness:
    """Queues HTTP answers for one mocked endpoint; every attempt takes the next one."""

    def __init__(
        self,
        router: respx.MockRouter,
        url: str,
        provider: LlmProvider,
        ok_body: Callable[[str, bool], dict[str, Any]],
        no_content_body: dict[str, Any],
        read_request: Callable[[dict[str, Any]], tuple[list[dict[str, str]], dict[str, Any]]],
    ) -> None:
        self.provider = provider
        self.route = router.post(url)
        self.route.side_effect = self._next
        self._queue: list[httpx.Response | type[Exception]] = []
        self._ok_body = ok_body
        self._no_content = no_content_body
        self._read_request = read_request

    def _next(self, request: httpx.Request) -> httpx.Response:
        item = self._queue.pop(0)
        if isinstance(item, httpx.Response):
            return item
        raise item("scripted failure", request=request)  # type: ignore[call-arg]

    def ok(self, content: str, *, truncated: bool = False) -> None:
        self._queue.append(httpx.Response(200, json=self._ok_body(content, truncated)))

    def fail(self, kind: str) -> None:
        failures: dict[str, httpx.Response | type[Exception]] = {
            "timeout": httpx.ReadTimeout,
            "unreachable": httpx.ConnectError,
            "server_error": httpx.Response(503, json={"error": "overloaded"}),
            "rate_limited": httpx.Response(429, json={"error": {"message": "slow down"}}),
            "bad_request": httpx.Response(404, json={"error": "model 'nope' not found"}),
            "bad_json": httpx.Response(200, text="<html>proxy error</html>"),
            "no_content": httpx.Response(200, json=self._no_content),
        }
        self._queue.extend([failures[kind]] * 3)  # enough for every retry; unused ones are ignored

    def last_request(self) -> tuple[list[dict[str, str]], dict[str, Any]]:
        body = json.loads(self.route.calls.last.request.content)
        return self._read_request(body)


class FakeHarness:
    def __init__(self) -> None:
        self.fake = FakeProvider()
        self.provider: LlmProvider = self.fake

    def ok(self, content: str, *, truncated: bool = False) -> None:
        self.fake.add(FakeReply(content, "length" if truncated else "stop"))

    def fail(self, kind: str) -> None:
        self.fake.add(LlmError(FAILURES[kind], f"scripted {kind}", "fake"))

    def last_request(self) -> tuple[list[dict[str, str]], dict[str, Any]]:
        request = self.fake.requests[-1]
        messages = [{"role": m.role, "content": m.content} for m in request.messages]
        return messages, request.output_schema


def ollama_ok(content: str, truncated: bool) -> dict[str, Any]:
    return {
        "model": "qwen3:4b",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": "length" if truncated else "stop",
        "prompt_eval_count": 120,
        "eval_count": 40,
    }


def hosted_ok(content: str, truncated: bool) -> dict[str, Any]:
    return {
        "model": "vendor/model-2027-01",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "length" if truncated else "stop",
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 40},
    }


@pytest.fixture
def client() -> Iterator[httpx.AsyncClient]:
    http = httpx.AsyncClient()
    yield http
    run(http.aclose())


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


@pytest.fixture(params=["ollama", "openai_compatible", "fake"])
def harness(
    request: pytest.FixtureRequest, client: httpx.AsyncClient, router: respx.MockRouter
) -> Harness:
    if request.param == "ollama":
        return HttpHarness(
            router,
            f"{OLLAMA}/api/chat",
            OllamaProvider(transport(client), base_url=OLLAMA, model="qwen3:4b"),
            ollama_ok,
            {"done": True},
            lambda body: (body["messages"], body["format"]),
        )
    if request.param == "openai_compatible":
        return HttpHarness(
            router,
            f"{HOSTED}/chat/completions",
            OpenAICompatibleProvider(transport(client), base_url=HOSTED, model="vendor/model"),
            hosted_ok,
            {"choices": []},
            lambda body: (body["messages"], body["response_format"]["json_schema"]["schema"]),
        )
    return FakeHarness()


# --- CONTRACT: every provider ------------------------------------------------------------


def test_returns_the_raw_answer_and_usage(harness: Harness) -> None:
    harness.ok(ANSWER)
    response = run(harness.provider.generate_structured(MESSAGES, SCHEMA))
    assert response.content == ANSWER
    assert response.finish_reason == "stop"
    usage = response.usage
    assert usage.provider == harness.provider.name and usage.model
    assert isinstance(usage.input_tokens, int) and isinstance(usage.output_tokens, int)
    assert usage.latency_ms >= 0


def test_messages_and_schema_reach_the_model(harness: Harness) -> None:
    harness.ok(ANSWER)
    run(harness.provider.generate_structured(MESSAGES, SCHEMA))
    messages, schema = harness.last_request()
    assert messages == [{"role": m.role, "content": m.content} for m in MESSAGES]
    assert schema == SCHEMA


def test_cut_off_answer_is_flagged(harness: Harness) -> None:
    harness.ok('{"reply": "rea', truncated=True)
    response = run(harness.provider.generate_structured(MESSAGES, SCHEMA))
    assert response.finish_reason == "length"


@pytest.mark.parametrize("kind", FAILURES)
def test_failures_raise_a_stable_code(harness: Harness, kind: str) -> None:
    harness.fail(kind)
    with pytest.raises(LlmError) as raised:
        run(harness.provider.generate_structured(MESSAGES, SCHEMA))
    assert raised.value.code == FAILURES[kind]


def test_client_records_a_successful_call(harness: Harness) -> None:
    log = MemoryCallLog()
    llm = LlmClient(harness.provider, log, clock=lambda: NOW)
    harness.ok(ANSWER)
    context = CallContext(node="planner", job_id="job_1", attempt=2, kind="repair")
    response = run(llm.generate_structured(MESSAGES, SCHEMA, context=context))
    assert log.calls == [
        LlmCall(
            job_id="job_1",
            node="planner",
            kind="repair",
            attempt=2,
            provider=harness.provider.name,
            model=response.usage.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            latency_ms=response.usage.latency_ms,
            outcome="ok",
            created_at=NOW,
        )
    ]


def test_client_records_a_cut_off_call_as_truncated(harness: Harness) -> None:
    log = MemoryCallLog()
    harness.ok("{", truncated=True)
    run(LlmClient(harness.provider, log).generate_structured(
        MESSAGES, SCHEMA, context=CallContext(node="planner")
    ))  # fmt: skip
    assert log.calls[0].outcome == "truncated"


@pytest.mark.parametrize("kind", ["timeout", "rate_limited", "no_content"])
def test_client_records_failures_and_reraises(harness: Harness, kind: str) -> None:
    log = MemoryCallLog()
    harness.fail(kind)
    with pytest.raises(LlmError):
        run(LlmClient(harness.provider, log).generate_structured(
            MESSAGES, SCHEMA, context=CallContext(node="planner", job_id="job_9")
        ))  # fmt: skip
    [call] = log.calls
    assert call.outcome == FAILURES[kind]
    assert call.job_id == "job_9" and call.input_tokens is None


# --- Ollama wire format ------------------------------------------------------------------


@respx.mock
def test_ollama_request_shape(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{OLLAMA}/api/chat").respond(json=ollama_ok(ANSWER, False))
    provider = OllamaProvider(transport(client), base_url=f"{OLLAMA}/", model="qwen3:4b")
    options = GenerateOptions(temperature=0.1, seed=7, max_output_tokens=800)
    run(provider.generate_structured(MESSAGES, SCHEMA, options))
    body = json.loads(route.calls.last.request.content)
    assert body["model"] == "qwen3:4b"
    assert body["stream"] is False and body["think"] is False
    assert body["options"] == {"temperature": 0.1, "seed": 7, "num_predict": 800}


@respx.mock
def test_ollama_defaults_send_only_temperature(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{OLLAMA}/api/chat").respond(json=ollama_ok(ANSWER, False))
    provider = OllamaProvider(transport(client), base_url=OLLAMA, model="qwen3:4b")
    run(provider.generate_structured(MESSAGES, SCHEMA))
    assert json.loads(route.calls.last.request.content)["options"] == {"temperature": 0.2}


@respx.mock
def test_ollama_asks_for_the_configured_context_window(client: httpx.AsyncClient) -> None:
    """ADR 0070: without `num_ctx`, Ollama's 4096-token default cuts a Planner prompt."""
    route = respx.post(f"{OLLAMA}/api/chat").respond(json=ollama_ok(ANSWER, False))
    provider = make_llm_provider(Settings(app_env="test", llm_base_url=OLLAMA), client)
    run(provider.generate_structured(MESSAGES, SCHEMA))
    assert json.loads(route.calls.last.request.content)["options"]["num_ctx"] == 16384

    unset = Settings(app_env="test", llm_base_url=OLLAMA, llm_context_tokens=None)
    run(make_llm_provider(unset, client).generate_structured(MESSAGES, SCHEMA))
    assert "num_ctx" not in json.loads(route.calls.last.request.content)["options"]


# --- OpenAI-compatible wire format -------------------------------------------------------


@respx.mock
def test_hosted_request_shape_and_key(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{HOSTED}/chat/completions").respond(json=hosted_ok(ANSWER, False))
    provider = OpenAICompatibleProvider(
        transport(client), base_url=HOSTED, model="vendor/model", api_key=SecretStr("sk-test")
    )
    options = GenerateOptions(temperature=0.0, seed=3, max_output_tokens=500, schema_name="plan")
    response = run(provider.generate_structured(MESSAGES, SCHEMA, options))
    request = route.calls.last.request
    body = json.loads(request.content)
    assert request.headers["Authorization"] == "Bearer sk-test"
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "plan", "schema": SCHEMA},
    }
    assert (body["temperature"], body["seed"], body["max_tokens"]) == (0.0, 3, 500)
    assert response.usage.model == "vendor/model-2027-01"  # the model that actually answered


@respx.mock
def test_hosted_without_key_sends_no_auth_header(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{HOSTED}/chat/completions").respond(json=hosted_ok(ANSWER, False))
    provider = OpenAICompatibleProvider(transport(client), base_url=HOSTED, model="local")
    run(provider.generate_structured(MESSAGES, SCHEMA))
    assert "Authorization" not in route.calls.last.request.headers


# --- Retries (§13.3: 2 transport retries) ------------------------------------------------


def ollama_route(responses: list[Any]) -> respx.Route:
    return respx.post(f"{OLLAMA}/api/chat").mock(side_effect=responses)


@respx.mock
def test_server_error_is_retried_then_succeeds(client: httpx.AsyncClient) -> None:
    route = ollama_route([httpx.Response(503), httpx.Response(200, json=ollama_ok(ANSWER, False))])
    provider = OllamaProvider(transport(client), base_url=OLLAMA, model="qwen3:4b")
    assert run(provider.generate_structured(MESSAGES, SCHEMA)).content == ANSWER
    assert route.call_count == 2


@respx.mock
def test_unreachable_is_tried_three_times(client: httpx.AsyncClient) -> None:
    route = ollama_route([httpx.ConnectError("refused")] * 3)
    provider = OllamaProvider(transport(client), base_url=OLLAMA, model="qwen3:4b")
    with pytest.raises(LlmError, match="llm_unavailable"):
        run(provider.generate_structured(MESSAGES, SCHEMA))
    assert route.call_count == 3


@pytest.mark.parametrize(
    "failure", [httpx.ReadTimeout("slow"), httpx.Response(400, json={"error": "bad"})]
)
@respx.mock
def test_timeouts_and_bad_requests_are_not_retried(client: httpx.AsyncClient, failure: Any) -> None:
    route = ollama_route([failure] * 3)
    provider = OllamaProvider(transport(client), base_url=OLLAMA, model="qwen3:4b")
    with pytest.raises(LlmError):
        run(provider.generate_structured(MESSAGES, SCHEMA))
    assert route.call_count == 1


@respx.mock
def test_provider_error_message_is_kept_short(client: httpx.AsyncClient) -> None:
    ollama_route([httpx.Response(404, json={"error": "model 'qwen9' not found"})])
    provider = OllamaProvider(transport(client), base_url=OLLAMA, model="qwen9")
    with pytest.raises(LlmError) as raised:
        run(provider.generate_structured(MESSAGES, SCHEMA))
    assert raised.value.code == "llm_bad_request" and raised.value.status == 404
    assert "model 'qwen9' not found" in raised.value.message


# --- Privacy: prompts and keys stay out of logs (§16.8) ----------------------------------


@respx.mock
def test_failed_attempts_log_no_prompt_or_key(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    respx.post(f"{HOSTED}/chat/completions").mock(side_effect=[httpx.Response(503)] * 3)
    provider = OpenAICompatibleProvider(
        transport(client), base_url=HOSTED, model="m", api_key=SecretStr("sk-secret")
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(LlmError):
        run(provider.generate_structured(MESSAGES, SCHEMA))
    logged = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "llm_attempt_failed" in logged
    assert "Amber Fort" not in logged and "sk-secret" not in logged


# --- Configuration (PLAN-12) -------------------------------------------------------------


def test_factory_picks_the_configured_provider(client: httpx.AsyncClient) -> None:
    local = make_llm_provider(Settings(app_env="test"), client)
    assert isinstance(local, OllamaProvider) and local.model == "qwen3:4b"
    hosted = make_llm_provider(
        Settings(
            app_env="test",
            llm_provider="openai_compatible",
            llm_base_url=HOSTED,
            llm_model="vendor/model",
            llm_api_key=SecretStr("sk-x"),
        ),
        client,
    )
    assert isinstance(hosted, OpenAICompatibleProvider) and hosted.model == "vendor/model"


# --- Fake and call log details -----------------------------------------------------------


def test_fake_fails_loudly_when_unscripted() -> None:
    with pytest.raises(AssertionError, match="no reply left"):
        run(FakeProvider().generate_structured(MESSAGES, SCHEMA))


class BrokenCollection:
    async def insert_one(self, document: dict[str, Any]) -> None:
        raise RuntimeError("disk full")


def test_a_failed_record_never_fails_the_call(caplog: pytest.LogCaptureFixture) -> None:
    db = cast(Database, {COLLECTION: BrokenCollection()})
    llm = LlmClient(FakeProvider([ANSWER]), MongoCallLog(db))
    response = run(llm.generate_structured(MESSAGES, SCHEMA, context=CallContext(node="planner")))
    assert response.content == ANSWER
    assert any(r.getMessage() == "llm_call_record_failed" for r in caplog.records)


@respx.mock
def test_a_hosted_api_that_rejects_seed_is_sent_none(client: httpx.AsyncClient) -> None:
    """Gemini answers 400 "Unknown name seed" (ADR 0075): LLM_SEND_SEED=false leaves it out."""
    route = respx.post(f"{HOSTED}/chat/completions").respond(json=hosted_ok(ANSWER, False))
    provider = OpenAICompatibleProvider(
        transport(client), base_url=HOSTED, model="gemini", send_seed=False
    )
    run(provider.generate_structured(MESSAGES, SCHEMA, GenerateOptions(seed=7)))
    assert "seed" not in json.loads(route.calls.last.request.content)


@respx.mock
def test_without_schema_constraints_only_types_and_enums_are_sent(
    client: httpx.AsyncClient,
) -> None:
    """Gemini: "too many states for serving" with length and range limits (ADR 0075)."""
    route = respx.post(f"{HOSTED}/chat/completions").respond(json=hosted_ok(ANSWER, False))
    provider = OpenAICompatibleProvider(
        transport(client), base_url=HOSTED, model="gemini", schema_constraints=False
    )
    schema = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "enum": ["a", "b"], "maxLength": 9},
            "n": {"type": "integer", "minimum": 1},
            "xs": {"type": "array", "maxItems": 3},
        },
    }
    run(provider.generate_structured(MESSAGES, schema, GenerateOptions()))
    sent = json.loads(route.calls.last.request.content)["response_format"]["json_schema"]["schema"]
    assert sent["properties"] == {
        "id": {"type": "string", "enum": ["a", "b"]},
        "n": {"type": "integer"},
        "xs": {"type": "array"},
    }

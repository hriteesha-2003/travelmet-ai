"""T-302 (ASST-02): the assistant's answer streams from each provider, piece by piece.

Ollama sends NDJSON lines, an OpenAI-compatible API server-sent `data:` lines. Both
are mocked with respx in each API's own shape. A failure before the answer starts is
retried like any call; once a line has arrived, part of the answer may be on screen,
so a failure is raised and never retried (it would repeat the text).
"""

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.llm.base import GenerateOptions, LlmError, LlmResponse, Message, Transport, Usage
from app.llm.calls import CallContext, LlmClient, MemoryCallLog
from app.llm.fake import FakeProvider
from app.llm.ollama import OllamaProvider
from app.llm.openai_compatible import OpenAICompatibleProvider

OLLAMA = "http://ollama.test"
HOSTED = "https://llm.test/api/v1"
MESSAGES = [Message("system", "Answer in plain text."), Message("user", "When does it open?")]
OPTIONS = GenerateOptions(temperature=0.3, max_output_tokens=400)
PIECES = ["Amber ", "Fort ", "opens at 8."]
NOW = datetime(2027, 1, 3, 10, 12, tzinfo=UTC)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class Collect:
    def __init__(self) -> None:
        self.pieces: list[str] = []

    async def __call__(self, piece: str) -> None:
        self.pieces.append(piece)


def transport(client: httpx.AsyncClient, retries: int = 2) -> Transport:
    return Transport(client=client, timeout_s=5, retries=retries, backoff_s=0)


@pytest.fixture
def client() -> Iterator[httpx.AsyncClient]:
    http = httpx.AsyncClient()
    yield http
    run(http.aclose())


def ollama(
    client: httpx.AsyncClient, retries: int = 2, capabilities: list[str] | None = None
) -> OllamaProvider:
    """Call inside a respx mock: Ollama also says what the model can do (`/api/show`)."""
    respx.post(f"{OLLAMA}/api/show").respond(
        json={"capabilities": capabilities or ["completion", "tools"]}
    )
    return OllamaProvider(transport(client, retries), base_url=OLLAMA, model="qwen3:4b")


def hosted(client: httpx.AsyncClient) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        transport(client), base_url=HOSTED, model="vendor/model", api_key=SecretStr("sk-test")
    )


def ollama_lines(pieces: list[str] = PIECES, reason: str = "stop") -> list[str]:
    lines = [
        json.dumps(
            {"model": "qwen3:4b", "message": {"role": "assistant", "content": p}, "done": False}
        )
        for p in pieces
    ]
    done = {
        "model": "qwen3:4b",
        "message": {"role": "assistant", "content": ""},
        "done": True,
        "done_reason": reason,
        "prompt_eval_count": 210,
        "eval_count": 12,
    }
    return [*lines, json.dumps(done)]


def hosted_lines(pieces: list[str] = PIECES) -> list[str]:
    def chunk(delta: dict[str, Any], reason: str | None = None) -> str:
        body = {
            "model": "vendor/model-2",
            "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
        }
        return "data: " + json.dumps(body)

    return [
        ": keep-alive",
        chunk({"role": "assistant", "content": ""}),
        *(chunk({"content": p}) for p in pieces),
        chunk({}, "length"),
        "data: "
        + json.dumps({"choices": [], "usage": {"prompt_tokens": 150, "completion_tokens": 9}}),
        "data: [DONE]",
    ]


def body(lines: list[str]) -> str:
    return "".join(line + "\n\n" for line in lines)  # blank lines between, as SSE has


class Cut(httpx.AsyncByteStream):
    """Sends these lines, then fails as a dropped or stalled connection would."""

    def __init__(self, lines: list[str], error: type[httpx.TransportError]) -> None:
        self.lines, self.error = lines, error

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for line in self.lines:
            yield (line + "\n").encode()
        raise self.error("connection lost")


# --- Each provider streams -----------------------------------------------------------------


@respx.mock
def test_ollama_streams_each_piece_in_order(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{OLLAMA}/api/chat").respond(200, text=body(ollama_lines()))
    collect = Collect()
    response = run(ollama(client).stream_text(MESSAGES, OPTIONS, collect))

    assert collect.pieces == PIECES
    assert response.content == "Amber Fort opens at 8."
    assert response.finish_reason == "stop"
    assert (response.usage.input_tokens, response.usage.output_tokens) == (210, 12)
    sent = json.loads(route.calls.last.request.content)
    assert sent["stream"] is True and sent["think"] is False and "format" not in sent
    assert sent["options"] == {"temperature": 0.3, "num_predict": 400}
    assert sent["messages"][1] == {"role": "user", "content": "When does it open?"}


def thinking_lines() -> list[str]:
    """An always-reasoning model with `think: true`: the reasoning in `thinking`."""
    reasoning = [
        {"role": "assistant", "content": "", "thinking": "The user asks when it opens. "},
        {"role": "assistant", "content": "", "thinking": "The itinerary says 8."},
    ]
    lines = [json.dumps({"model": "qwen3:4b", "message": m, "done": False}) for m in reasoning]
    return [*lines, *ollama_lines()]


@respx.mock
def test_a_reasoning_model_streams_only_its_answer(client: httpx.AsyncClient) -> None:
    """qwen3:4b reasons whatever `think` says: its template opens <think> in the prompt.
    With `think: true` Ollama keeps the reasoning apart, and the traveller never sees it."""
    route = respx.post(f"{OLLAMA}/api/chat").respond(200, text=body(thinking_lines()))
    provider = ollama(client, capabilities=["completion", "tools", "thinking"])
    collect = Collect()
    response = run(provider.stream_text(MESSAGES, OPTIONS, collect))

    assert collect.pieces == PIECES
    assert response.content == "Amber Fort opens at 8."
    sent = json.loads(route.calls.last.request.content)
    assert sent["think"] is True
    assert sent["options"]["num_predict"] == 400 + 1024  # room for the reasoning first


@respx.mock
def test_the_model_is_asked_about_once(client: httpx.AsyncClient) -> None:
    respx.post(f"{OLLAMA}/api/chat").respond(200, text=body(ollama_lines()))
    provider = ollama(client)
    run(provider.stream_text(MESSAGES, OPTIONS, Collect()))
    run(provider.stream_text(MESSAGES, OPTIONS, Collect()))
    assert sum(call.request.url.path == "/api/show" for call in respx.calls) == 1


@respx.mock
def test_if_ollama_cannot_say_the_answer_streams_as_before(client: httpx.AsyncClient) -> None:
    respx.post(f"{OLLAMA}/api/show").respond(404, json={"error": "not found"})
    route = respx.post(f"{OLLAMA}/api/chat").respond(200, text=body(ollama_lines()))
    provider = OllamaProvider(transport(client), base_url=OLLAMA, model="qwen3:4b")
    response = run(provider.stream_text(MESSAGES, OPTIONS, Collect()))

    assert response.content == "Amber Fort opens at 8."
    assert json.loads(route.calls.last.request.content)["think"] is False


@respx.mock
def test_an_openai_compatible_api_streams_server_sent_events(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{HOSTED}/chat/completions").respond(200, text=body(hosted_lines()))
    collect = Collect()
    response = run(hosted(client).stream_text(MESSAGES, OPTIONS, collect))

    assert collect.pieces == PIECES
    assert response.content == "Amber Fort opens at 8."
    assert response.finish_reason == "length"
    assert response.usage.model == "vendor/model-2"
    assert (response.usage.input_tokens, response.usage.output_tokens) == (150, 9)
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer sk-test"
    sent = json.loads(request.content)
    assert sent["stream"] is True and "response_format" not in sent
    assert (sent["temperature"], sent["max_tokens"]) == (0.3, 400)


@respx.mock
def test_without_usage_the_token_counts_are_unknown(client: httpx.AsyncClient) -> None:
    lines = [line for line in hosted_lines() if "usage" not in line]
    respx.post(f"{HOSTED}/chat/completions").respond(200, text=body(lines))
    response = run(hosted(client).stream_text(MESSAGES, OPTIONS, Collect()))
    assert (response.usage.input_tokens, response.usage.output_tokens) == (None, None)


# --- Failures ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "first",
    [httpx.Response(503, json={"error": "loading model"}), httpx.ConnectError("refused")],
    ids=["overloaded", "unreachable"],
)
@respx.mock
def test_a_failure_before_the_answer_starts_is_retried(
    client: httpx.AsyncClient, first: httpx.Response | Exception
) -> None:
    route = respx.post(f"{OLLAMA}/api/chat").mock(
        side_effect=[first, httpx.Response(200, text=body(ollama_lines()))]
    )
    collect = Collect()
    response = run(ollama(client).stream_text(MESSAGES, OPTIONS, collect))
    assert route.call_count == 2
    assert collect.pieces == PIECES and response.content == "Amber Fort opens at 8."


@pytest.mark.parametrize(
    ("error", "code"),
    [(httpx.ReadError, "llm_unavailable"), (httpx.ReadTimeout, "llm_timeout")],
    ids=["dropped", "stalled"],
)
@respx.mock
def test_a_failure_part_way_is_raised_and_never_retried(
    client: httpx.AsyncClient, error: type[httpx.TransportError], code: str
) -> None:
    started = ollama_lines()[:2]
    route = respx.post(f"{OLLAMA}/api/chat").mock(
        side_effect=[
            httpx.Response(200, stream=Cut(started, error)),
            httpx.Response(200, text=body(ollama_lines())),
        ]
    )
    collect = Collect()
    with pytest.raises(LlmError) as raised:
        run(ollama(client).stream_text(MESSAGES, OPTIONS, collect))
    assert raised.value.code == code
    assert route.call_count == 1  # a retry would repeat "Amber Fort"
    assert collect.pieces == PIECES[:2]


@pytest.mark.parametrize(
    ("status", "code", "calls"),
    [(404, "llm_bad_request", 1), (429, "llm_rate_limited", 3), (500, "llm_unavailable", 3)],
)
@respx.mock
def test_an_error_status_has_the_usual_code(
    client: httpx.AsyncClient, status: int, code: str, calls: int
) -> None:
    route = respx.post(f"{HOSTED}/chat/completions").respond(status, json={"error": "no"})
    with pytest.raises(LlmError) as raised:
        run(hosted(client).stream_text(MESSAGES, OPTIONS, Collect()))
    assert (raised.value.code, raised.value.status, route.call_count) == (code, status, calls)


@pytest.mark.parametrize("provider", ["ollama", "hosted"])
@respx.mock
def test_a_line_that_isnt_json_is_a_bad_response(client: httpx.AsyncClient, provider: str) -> None:
    if provider == "ollama":
        respx.post(f"{OLLAMA}/api/chat").respond(200, text="<html>proxy error</html>\n")
        streamer: Any = ollama(client)
    else:
        respx.post(f"{HOSTED}/chat/completions").respond(200, text="data: <html>\n\n")
        streamer = hosted(client)
    with pytest.raises(LlmError) as raised:
        run(streamer.stream_text(MESSAGES, OPTIONS, Collect()))
    assert raised.value.code == "llm_bad_response"


# --- The client records each streamed call (PLAT-04) -----------------------------------------


def test_the_client_records_a_streamed_call() -> None:
    log = MemoryCallLog()
    llm = LlmClient(FakeProvider(["Amber Fort opens at 8."]), log, clock=lambda: NOW)
    collect = Collect()
    context = CallContext(node="assistant", job_id="job-1", kind="stream")
    response = run(llm.stream_text(MESSAGES, OPTIONS, context=context, on_delta=collect))

    assert "".join(collect.pieces) == response.content == "Amber Fort opens at 8."
    (call,) = log.calls
    assert (call.node, call.kind, call.job_id, call.outcome) == (
        "assistant",
        "stream",
        "job-1",
        "ok",
    )


def test_the_client_records_a_failed_stream() -> None:
    log = MemoryCallLog()
    down = LlmError("llm_unavailable", "Unreachable.", "fake", 12.5)
    llm = LlmClient(FakeProvider([down]), log, clock=lambda: NOW)
    context = CallContext(node="assistant", kind="stream")
    with pytest.raises(LlmError):
        run(llm.stream_text(MESSAGES, OPTIONS, context=context, on_delta=Collect()))
    (call,) = log.calls
    assert (call.outcome, call.latency_ms) == ("llm_unavailable", 12.5)


def test_a_provider_that_cant_stream_is_refused() -> None:
    class JsonOnly:
        name = "json-only"
        model = "m"

        async def generate_structured(self, *_: Any, **__: Any) -> LlmResponse:
            usage = Usage(
                provider="json-only", model="m", input_tokens=None, output_tokens=None, latency_ms=0
            )
            return LlmResponse(content="{}", finish_reason="stop", usage=usage)

    llm = LlmClient(JsonOnly(), MemoryCallLog(), clock=lambda: NOW)
    with pytest.raises(LlmError) as raised:
        run(
            llm.stream_text(
                MESSAGES, OPTIONS, context=CallContext(node="assistant"), on_delta=Collect()
            )
        )
    assert raised.value.code == "llm_bad_request"

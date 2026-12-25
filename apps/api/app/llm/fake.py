"""A scripted provider for tests (T-117 check: "same test suite passes against a fake").

Give it the answers to return, in order; each is a string (the model's raw text) or an
`LlmError` to raise. It keeps every request, so tests can assert exactly what a node
sent. Graph and node tests (T-121 onward) use this instead of a real model.
"""

import re
from dataclasses import dataclass

from app.llm.base import (
    FinishReason,
    GenerateOptions,
    JsonSchema,
    LlmError,
    LlmResponse,
    Message,
    OnDelta,
    Usage,
)

NAME = "fake"


@dataclass(frozen=True)
class FakeReply:
    content: str
    finish_reason: FinishReason = "stop"


@dataclass(frozen=True)
class FakeRequest:
    messages: list[Message]
    output_schema: JsonSchema
    options: GenerateOptions | None


class FakeProvider:
    def __init__(
        self,
        replies: list[str | FakeReply | LlmError] | None = None,
        *,
        model: str = "fake-model",
        latency_ms: float = 1.0,
    ) -> None:
        self._replies = list(replies or [])
        self._model = model
        self._latency_ms = latency_ms
        self.requests: list[FakeRequest] = []

    @property
    def name(self) -> str:
        return NAME

    @property
    def model(self) -> str:
        return self._model

    def add(self, *replies: str | FakeReply | LlmError) -> None:
        self._replies.extend(replies)

    async def generate_structured(
        self,
        messages: list[Message],
        output_schema: JsonSchema,
        options: GenerateOptions | None = None,
    ) -> LlmResponse:
        return self._answer(messages, output_schema, options)

    async def stream_text(
        self, messages: list[Message], options: GenerateOptions | None, on_delta: OnDelta
    ) -> LlmResponse:
        """The next reply, sent to `on_delta` a word at a time (its spaces kept), then
        whole. A text request is recorded with an empty schema."""
        response = self._answer(messages, {}, options)
        for piece in re.findall(r"\S+\s*|\s+", response.content):
            await on_delta(piece)
        return response

    def _answer(
        self, messages: list[Message], output_schema: JsonSchema, options: GenerateOptions | None
    ) -> LlmResponse:
        self.requests.append(FakeRequest(list(messages), output_schema, options))
        if not self._replies:
            raise AssertionError("FakeProvider has no reply left; script one with add()")
        reply = self._replies.pop(0)
        if isinstance(reply, LlmError):
            raise reply
        if isinstance(reply, str):
            reply = FakeReply(reply)
        prompt_chars = sum(len(m.content) for m in messages)
        return LlmResponse(
            content=reply.content,
            finish_reason=reply.finish_reason,
            usage=Usage(
                provider=NAME,
                model=self._model,
                input_tokens=prompt_chars // 4,  # a stable stand-in, not a real count
                output_tokens=len(reply.content) // 4,
                latency_ms=self._latency_ms,
            ),
        )

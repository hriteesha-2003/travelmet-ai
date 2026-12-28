"""Ollama adapter: local models through `POST /api/chat` (§10.7, the default provider).

Output is constrained by passing the JSON schema as `format`, which Ollama enforces
while decoding. The assistant's plain-text answers stream as NDJSON lines (T-302).
`think: false` turns off the reasoning preamble of thinking models
such as qwen3, which would otherwise spend minutes of CPU time before the JSON
(spike A-08). Docs: https://github.com/ollama/ollama/blob/main/docs/api.md

Some models always reason: qwen3:4b's chat template opens a <think> block in the prompt
itself, so `think: false` can't stop it. A structured answer is unaffected, because
the schema makes the model write JSON at once. A streamed answer is not: the reasoning
and a closing </think> came first, and the traveller saw them. So a stream asks Ollama
once whether the model thinks (`/api/show`, its capabilities). If it does, the stream
sends `think: true`, Ollama returns the reasoning apart (`message.thinking`), and only
the answer is kept. The reasoning counts against `num_predict`, so it gets
THINKING_TOKENS more. A model that can also answer without reasoning reasons here too:
slower, never shown.

Every request names its context window (`num_ctx`, LLM_CONTEXT_TOKENS). Without it
Ollama uses its own default, 4096 tokens on a machine with no GPU, and a longer prompt
is cut to fit with only a warning in the server's log: the model then plans from part
of its instructions and part of the candidates (ADR 0070).
"""

import json
from typing import Any

from app.llm.base import (
    FinishReason,
    GenerateOptions,
    JsonSchema,
    LlmError,
    LlmResponse,
    Message,
    OnDelta,
    Transport,
    Usage,
    finish_reason,
    post_json,
    stream_lines,
    token_count,
)

NAME = "ollama"
THINKING_TOKENS = 1024  # added to a streamed answer's budget when the model reasons first


class OllamaProvider:
    def __init__(
        self, transport: Transport, *, base_url: str, model: str, context_tokens: int | None = None
    ) -> None:
        self._transport = transport
        self._url = f"{base_url.rstrip('/')}/api/chat"
        self._show_url = f"{base_url.rstrip('/')}/api/show"
        self._model = model
        self._context_tokens = context_tokens
        self._thinks: bool | None = None

    @property
    def name(self) -> str:
        return NAME

    @property
    def model(self) -> str:
        return self._model

    async def generate_structured(
        self,
        messages: list[Message],
        output_schema: JsonSchema,
        options: GenerateOptions | None = None,
    ) -> LlmResponse:
        body = {**self._body(messages, options), "format": output_schema, "stream": False}
        data, latency_ms = await post_json(self._transport, self._url, body, provider=NAME)

        message = data.get("message") if isinstance(data, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise LlmError("llm_bad_response", "Ollama sent no message content.", NAME, latency_ms)
        return LlmResponse(
            content=content,
            finish_reason=finish_reason(data.get("done_reason")),
            usage=Usage(
                provider=NAME,
                model=str(data.get("model") or self._model),
                input_tokens=token_count(data.get("prompt_eval_count")),
                output_tokens=token_count(data.get("eval_count")),
                latency_ms=latency_ms,
            ),
        )

    async def stream_text(
        self, messages: list[Message], options: GenerateOptions | None, on_delta: OnDelta
    ) -> LlmResponse:
        """Each line is a JSON object with the next piece in `message.content`; the
        last has `done: true`, the stop reason and the token counts."""
        parts: list[str] = []
        last: dict[str, Any] = {}

        async def on_line(line: str) -> bool:
            nonlocal last
            try:
                chunk = json.loads(line)
            except ValueError:
                raise LlmError(
                    "llm_bad_response", "Ollama sent a line that isn't JSON.", NAME
                ) from None
            if not isinstance(chunk, dict):
                raise LlmError("llm_bad_response", "Ollama sent an unexpected line.", NAME)
            message = chunk.get("message")
            piece = message.get("content") if isinstance(message, dict) else None
            if isinstance(piece, str) and piece:
                parts.append(piece)
                await on_delta(piece)
            if chunk.get("done"):
                last = chunk
                return False
            return True

        body = {**self._body(messages, options), "stream": True}
        if await self._model_thinks():
            body["think"] = True
            budget = body["options"].get("num_predict")
            if budget is not None:
                body["options"]["num_predict"] = budget + THINKING_TOKENS
        latency_ms = await stream_lines(
            self._transport, self._url, body, provider=NAME, on_line=on_line
        )
        reason: FinishReason = finish_reason(last.get("done_reason")) if last else "other"
        return LlmResponse(
            content="".join(parts),
            finish_reason=reason,
            usage=Usage(
                provider=NAME,
                model=str(last.get("model") or self._model),
                input_tokens=token_count(last.get("prompt_eval_count")),
                output_tokens=token_count(last.get("eval_count")),
                latency_ms=latency_ms,
            ),
        )

    async def _model_thinks(self) -> bool:
        """Whether the model reasons before it answers; asked once. If Ollama can't
        say, the answer streams as before."""
        if self._thinks is None:
            try:
                data, _ = await post_json(
                    self._transport, self._show_url, {"model": self._model}, provider=NAME
                )
            except LlmError:
                return False
            capabilities = data.get("capabilities") if isinstance(data, dict) else None
            self._thinks = isinstance(capabilities, list) and "thinking" in capabilities
        return self._thinks

    def _body(self, messages: list[Message], options: GenerateOptions | None) -> dict[str, Any]:
        opts = options or GenerateOptions()
        model_options: dict[str, Any] = {"temperature": opts.temperature}
        if opts.seed is not None:
            model_options["seed"] = opts.seed
        if opts.max_output_tokens is not None:
            model_options["num_predict"] = opts.max_output_tokens
        if self._context_tokens is not None:
            model_options["num_ctx"] = self._context_tokens
        return {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "think": False,
            "options": model_options,
        }

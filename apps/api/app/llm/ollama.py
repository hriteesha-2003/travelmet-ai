"""Ollama adapter: local models through `POST /api/chat` (§10.7, the default provider).

Output is constrained by passing the JSON schema as `format`, which Ollama enforces
while decoding. `think: false` turns off the reasoning preamble of thinking models
such as qwen3, which would otherwise spend minutes of CPU time before the JSON
(spike A-08). Docs: https://github.com/ollama/ollama/blob/main/docs/api.md
"""

from typing import Any

from app.llm.base import (
    GenerateOptions,
    JsonSchema,
    LlmError,
    LlmResponse,
    Message,
    Transport,
    Usage,
    finish_reason,
    post_json,
    token_count,
)

NAME = "ollama"


class OllamaProvider:
    def __init__(self, transport: Transport, *, base_url: str, model: str) -> None:
        self._transport = transport
        self._url = f"{base_url.rstrip('/')}/api/chat"
        self._model = model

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
        opts = options or GenerateOptions()
        model_options: dict[str, Any] = {"temperature": opts.temperature}
        if opts.seed is not None:
            model_options["seed"] = opts.seed
        if opts.max_output_tokens is not None:
            model_options["num_predict"] = opts.max_output_tokens
        body = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "format": output_schema,
            "stream": False,
            "think": False,
            "options": model_options,
        }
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

"""OpenAI-compatible adapter: `POST {base}/chat/completions` (§10.7, opt-in).

Works with OpenRouter (LLM_BASE_URL=https://openrouter.ai/api/v1) and local servers
that speak the same API (vLLM, LM Studio, llama.cpp server). The schema is sent as
`response_format: json_schema`; providers that ignore it still get validated output,
because T-118 checks every answer against the Pydantic model.

The assistant's plain-text answers stream as server-sent `data:` lines, ending with
`data: [DONE]` (T-302).

A hosted provider receives the Planner payload, so enable one only after checking its
data-retention terms (§16.6, §28). The API key is sent as a bearer token, never logged.
"""

import json
from typing import Any

from pydantic import SecretStr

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

NAME = "openai_compatible"


class OpenAICompatibleProvider:
    def __init__(
        self,
        transport: Transport,
        *,
        base_url: str,
        model: str,
        api_key: SecretStr | None = None,
        send_seed: bool = True,
        schema_constraints: bool = True,
    ) -> None:
        self._transport = transport
        self._send_seed = send_seed
        self._schema_constraints = schema_constraints
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._model = model
        self._api_key = api_key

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
        body = {
            **self._body(messages, opts),
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": opts.schema_name,
                    "schema": output_schema
                    if self._schema_constraints
                    else without_constraints(output_schema),
                },
            },
        }
        data, latency_ms = await post_json(
            self._transport, self._url, body, provider=NAME, headers=self._headers()
        )

        choice = _first_choice(data)
        message = choice.get("message") if choice else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise LlmError(
                "llm_bad_response", "The provider sent no message content.", NAME, latency_ms
            )
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        return LlmResponse(
            content=content,
            finish_reason=finish_reason(choice.get("finish_reason") if choice else None),
            usage=Usage(
                provider=NAME,
                model=str(data.get("model") or self._model),
                input_tokens=token_count(usage.get("prompt_tokens")),
                output_tokens=token_count(usage.get("completion_tokens")),
                latency_ms=latency_ms,
            ),
        )

    async def stream_text(
        self, messages: list[Message], options: GenerateOptions | None, on_delta: OnDelta
    ) -> LlmResponse:
        """Each `data:` line is a chunk with the next piece in `choices[0].delta`;
        `[DONE]` ends the answer. Token counts arrive only if the provider sends them."""
        parts: list[str] = []
        reason: FinishReason = "other"
        usage: dict[str, Any] = {}
        model = self._model

        async def on_line(line: str) -> bool:
            nonlocal reason, usage, model
            if not line.startswith("data:"):
                return True  # comments and other SSE fields
            data = line[len("data:") :].strip()
            if data == "[DONE]":
                return False
            try:
                chunk = json.loads(data)
            except ValueError:
                raise LlmError(
                    "llm_bad_response", "The provider sent a chunk that isn't JSON.", NAME
                ) from None
            if not isinstance(chunk, dict):
                return True
            model = str(chunk.get("model") or model)
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
            choice = _first_choice(chunk)
            delta = choice.get("delta") if choice else None
            piece = delta.get("content") if isinstance(delta, dict) else None
            if isinstance(piece, str) and piece:
                parts.append(piece)
                await on_delta(piece)
            if choice and choice.get("finish_reason"):
                reason = finish_reason(choice.get("finish_reason"))
            return True

        body = {**self._body(messages, options or GenerateOptions()), "stream": True}
        latency_ms = await stream_lines(
            self._transport,
            self._url,
            body,
            provider=NAME,
            on_line=on_line,
            headers=self._headers(),
        )
        return LlmResponse(
            content="".join(parts),
            finish_reason=reason,
            usage=Usage(
                provider=NAME,
                model=model,
                input_tokens=token_count(usage.get("prompt_tokens")),
                output_tokens=token_count(usage.get("completion_tokens")),
                latency_ms=latency_ms,
            ),
        )

    def _body(self, messages: list[Message], opts: GenerateOptions) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": opts.temperature,
        }
        if opts.seed is not None and self._send_seed:
            body["seed"] = opts.seed
        if opts.max_output_tokens is not None:
            body["max_tokens"] = opts.max_output_tokens
        return body

    def _headers(self) -> dict[str, str]:
        if self._api_key is None:
            return {}
        return {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}


# Gemini refuses a schema with these ("too many states for serving", ADR 0075). The answer
# is validated against the full model in code either way (app/llm/structured.py).
CONSTRAINTS = frozenset(
    {"maxLength", "minLength", "pattern", "maximum", "minimum", "exclusiveMaximum",
     "exclusiveMinimum", "maxItems", "minItems", "format"}
)  # fmt: skip


def without_constraints(schema: Any) -> Any:
    """The schema without length, range, pattern and count limits; enums and types stay."""
    if isinstance(schema, dict):
        return {k: without_constraints(v) for k, v in schema.items() if k not in CONSTRAINTS}
    if isinstance(schema, list):
        return [without_constraints(v) for v in schema]
    return schema


def _first_choice(data: Any) -> dict[str, Any] | None:
    choices = data.get("choices") if isinstance(data, dict) else None
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        first: dict[str, Any] = choices[0]
        return first
    return None

"""OpenAI-compatible adapter: `POST {base}/chat/completions` (§10.7, opt-in).

Works with OpenRouter (LLM_BASE_URL=https://openrouter.ai/api/v1) and local servers
that speak the same API (vLLM, LM Studio, llama.cpp server). The schema is sent as
`response_format: json_schema`; providers that ignore it still get validated output,
because T-118 checks every answer against the Pydantic model.

A hosted provider receives the Planner payload, so enable one only after checking its
data-retention terms (§16.6, §28). The API key is sent as a bearer token, never logged.
"""

from typing import Any

from pydantic import SecretStr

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

NAME = "openai_compatible"


class OpenAICompatibleProvider:
    def __init__(
        self,
        transport: Transport,
        *,
        base_url: str,
        model: str,
        api_key: SecretStr | None = None,
    ) -> None:
        self._transport = transport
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
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": opts.temperature,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": opts.schema_name, "schema": output_schema},
            },
        }
        if opts.seed is not None:
            body["seed"] = opts.seed
        if opts.max_output_tokens is not None:
            body["max_tokens"] = opts.max_output_tokens
        headers = {}
        if self._api_key is not None:
            headers["Authorization"] = f"Bearer {self._api_key.get_secret_value()}"

        data, latency_ms = await post_json(
            self._transport, self._url, body, provider=NAME, headers=headers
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


def _first_choice(data: Any) -> dict[str, Any] | None:
    choices = data.get("choices") if isinstance(data, dict) else None
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        first: dict[str, Any] = choices[0]
        return first
    return None

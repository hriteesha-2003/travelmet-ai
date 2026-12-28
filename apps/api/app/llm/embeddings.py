"""Text embeddings for semantic place ranking (ADR 0072): one vector per text.

The same providers as the Planner (PLAN-12), through the same transport, so timeouts,
retries and the API key behave alike:

- Ollama: `POST /api/embed` with `input` as a list; the answer's `embeddings` keep its
  order. Docs: https://github.com/ollama/ollama/blob/main/docs/api.md
- An OpenAI-compatible API: `POST /embeddings`; each item of `data` names its `index`.

EMBED_MODEL names the model (nomic-embed-text by default); unset, nothing is embedded
and places are ranked as before. Texts are never logged (§16.8).
"""

from typing import Any, Protocol

import httpx
from pydantic import SecretStr

from app.core.config import Settings
from app.llm.base import LlmError, Transport, post_json

Vector = list[float]


class EmbeddingProvider(Protocol):
    @property
    def model(self) -> str: ...

    async def embed(self, texts: list[str]) -> list[Vector]:
        """One vector per text, in the same order. Raises LlmError when it can't."""
        ...


def _vectors(items: Any, count: int, provider: str) -> list[Vector]:
    """Check what came back: as many vectors as texts, each a non-empty list of numbers,
    all the same length."""
    if not isinstance(items, list) or len(items) != count:
        raise LlmError(
            "llm_bad_response", "The embedding model sent the wrong number of vectors.", provider
        )
    vectors: list[Vector] = []
    for item in items:
        if (
            not isinstance(item, list)
            or not item
            or not all(isinstance(x, int | float) for x in item)
        ):
            raise LlmError(
                "llm_bad_response",
                "The embedding model sent a vector that isn't numbers.",
                provider,
            )
        vectors.append([float(x) for x in item])
    if len({len(v) for v in vectors}) > 1:
        raise LlmError(
            "llm_bad_response", "The embedding model's vectors differ in length.", provider
        )
    return vectors


class OllamaEmbeddings:
    def __init__(self, transport: Transport, *, base_url: str, model: str) -> None:
        self._transport = transport
        self._url = f"{base_url.rstrip('/')}/api/embed"
        self._model = model

    @property
    def model(self) -> str:
        return self._model

    async def embed(self, texts: list[str]) -> list[Vector]:
        if not texts:
            return []
        body = {"model": self._model, "input": texts, "truncate": True}
        data, _ = await post_json(self._transport, self._url, body, provider="ollama")
        items = data.get("embeddings") if isinstance(data, dict) else None
        return _vectors(items, len(texts), "ollama")


class OpenAICompatibleEmbeddings:
    def __init__(
        self, transport: Transport, *, base_url: str, model: str, api_key: SecretStr | None = None
    ) -> None:
        self._transport = transport
        self._url = f"{base_url.rstrip('/')}/embeddings"
        self._model = model
        self._api_key = api_key

    @property
    def model(self) -> str:
        return self._model

    async def embed(self, texts: list[str]) -> list[Vector]:
        if not texts:
            return []
        headers = (
            {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
            if self._api_key
            else None
        )
        body = {"model": self._model, "input": texts}
        provider = "openai_compatible"
        data, _ = await post_json(
            self._transport, self._url, body, provider=provider, headers=headers
        )
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise LlmError("llm_bad_response", "The embedding API sent no data.", provider)
        ordered = sorted(rows, key=lambda r: r.get("index", 0))
        return _vectors([r.get("embedding") for r in ordered], len(texts), provider)


def make_embedding_provider(
    settings: Settings, client: httpx.AsyncClient
) -> EmbeddingProvider | None:
    """The provider for EMBED_MODEL, on the Planner's provider and base URL; None when
    EMBED_MODEL is unset."""
    if not settings.embed_model:
        return None
    transport = Transport(
        client=client,
        timeout_s=settings.llm_timeout_s,
        retries=settings.llm_retries,
        backoff_s=settings.adapter_backoff_s,
    )
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleEmbeddings(
            transport,
            base_url=settings.llm_base_url,
            model=settings.embed_model,
            api_key=settings.llm_api_key,
        )
    return OllamaEmbeddings(transport, base_url=settings.llm_base_url, model=settings.embed_model)

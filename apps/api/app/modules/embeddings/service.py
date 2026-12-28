"""Semantic similarity between a trip and its candidate places (ADR 0072).

The trip is described as a search query (its style and interests), each place as a
document (its name, kind and what OpenStreetMap says of it). Both are embedded by
EMBED_MODEL; a place's similarity is the cosine of the two vectors. Vectors already
stored are reused; the rest are embedded in one batch and stored.

If the model can't answer, the answer is Unavailable and the caller ranks without
it: similarity is a ranking signal, never a fact shown to the traveller.
"""

import logging
import math
from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from app.integrations.base import Unavailable
from app.llm.base import LlmError
from app.llm.embeddings import EmbeddingProvider, Vector
from app.modules.embeddings.repository import vector_key

logger = logging.getLogger(__name__)

# nomic-embed-text is trained with a task prefix on each text, and works best with one.
PREFIXES: dict[str, tuple[str, str]] = {"nomic-embed-text": ("search_query: ", "search_document: ")}
BATCH = 64  # texts per embedding request


class VectorStore(Protocol):
    async def get_many(self, keys: list[str], *, now: datetime) -> dict[str, Vector]: ...
    async def put_many(self, vectors: dict[str, Vector], *, model: str, now: datetime) -> None: ...


def cosine(a: Vector, b: Vector) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class Embeddings:
    def __init__(
        self, provider: EmbeddingProvider, store: VectorStore, clock: Callable[[], datetime]
    ) -> None:
        self._provider = provider
        self._store = store
        self._clock = clock
        family = provider.model.split(":")[0]
        self._query_prefix, self._document_prefix = PREFIXES.get(family, ("", ""))

    @property
    def model(self) -> str:
        return self._provider.model

    async def similarity(
        self, query: str, documents: dict[str, str]
    ) -> dict[str, float] | Unavailable:
        """Each document's cosine similarity to the query, by the documents' keys."""
        texts = [self._query_prefix + query] + [
            self._document_prefix + d for d in documents.values()
        ]
        try:
            vectors = await self._vectors(texts)
        except LlmError as error:
            logger.warning(
                "embeddings_unavailable", extra={"code": error.code, "model": self.model}
            )
            return Unavailable(
                provider=error.provider,
                reason="embeddings_unavailable",
                message="The embedding model didn't answer.",
            )
        query_vector, *document_vectors = vectors
        return {
            key: round(cosine(query_vector, vector), 6)
            for key, vector in zip(documents, document_vectors, strict=True)
        }

    async def _vectors(self, texts: list[str]) -> list[Vector]:
        now = self._clock()
        model = self.model
        keys = [vector_key(model, t) for t in texts]
        found = await self._store.get_many(sorted(set(keys)), now=now)
        missing = list(dict.fromkeys(t for t, k in zip(texts, keys, strict=True) if k not in found))
        fresh: dict[str, Vector] = {}
        for start in range(0, len(missing), BATCH):
            batch = missing[start : start + BATCH]
            for text, vector in zip(batch, await self._provider.embed(batch), strict=True):
                fresh[vector_key(model, text)] = vector
        await self._store.put_many(fresh, model=model, now=now)
        vectors = {**found, **fresh}
        return [vectors[k] for k in keys]

"""ADR 0072: places ranked by meaning and notability, not only by tags and distance.

The embedding providers are mocked with respx in each API's own shape; the service is
tested with a fake provider that counts what it embeds; the research step with a fake
similarity service, so each signal can be moved alone.
"""

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from langgraph.runtime import Runtime
from pydantic import SecretStr

from app.core.config import Settings
from app.integrations.base import Unavailable
from app.llm.base import LlmError, Transport
from app.llm.embeddings import OllamaEmbeddings, OpenAICompatibleEmbeddings, make_embedding_provider
from app.modules.embeddings.repository import MemoryVectorStore, vector_key
from app.modules.embeddings.service import Embeddings, cosine
from app.planning.deps import PlanDeps
from app.planning.nodes.context import load_context
from app.planning.nodes.research import (
    described,
    doubtful,
    not_for_visitors,
    notability,
    place_text,
    research_places,
    trip_query,
)
from app.planning.rules import interests_of
from app.planning.state import PlanState
from tests.unit.planning_fakes import FakePlaces, World, filler, place, places_result

OLLAMA = "http://ollama.test"
HOSTED = "https://llm.test/api/v1"
NOW = datetime(2027, 1, 3, 10, 12, tzinfo=UTC)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def transport(client: httpx.AsyncClient) -> Transport:
    return Transport(client=client, timeout_s=5, retries=0, backoff_s=0)


@pytest.fixture
def client() -> Iterator[httpx.AsyncClient]:
    http = httpx.AsyncClient()
    yield http
    run(http.aclose())


# --- The providers ---------------------------------------------------------------------------


@respx.mock
def test_ollama_embeds_a_batch_in_order(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{OLLAMA}/api/embed").respond(json={"embeddings": [[1, 0], [0.5, 0.5]]})
    provider = OllamaEmbeddings(transport(client), base_url=f"{OLLAMA}/", model="nomic-embed-text")

    assert run(provider.embed(["a", "b"])) == [[1.0, 0.0], [0.5, 0.5]]
    sent = json.loads(route.calls.last.request.content)
    assert sent == {"model": "nomic-embed-text", "input": ["a", "b"], "truncate": True}


@respx.mock
def test_a_wrong_number_of_vectors_is_an_error(client: httpx.AsyncClient) -> None:
    respx.post(f"{OLLAMA}/api/embed").respond(json={"embeddings": [[1, 0]]})
    provider = OllamaEmbeddings(transport(client), base_url=OLLAMA, model="nomic-embed-text")
    with pytest.raises(LlmError) as caught:
        run(provider.embed(["a", "b"]))
    assert caught.value.code == "llm_bad_response"


@respx.mock
def test_an_openai_compatible_api_is_read_by_index(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{HOSTED}/embeddings").respond(
        json={"data": [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}]}
    )
    provider = OpenAICompatibleEmbeddings(
        transport(client), base_url=HOSTED, model="vendor/embed", api_key=SecretStr("sk-test")
    )

    assert run(provider.embed(["first", "second"])) == [[1.0, 0.0], [0.0, 1.0]]
    request = route.calls.last.request
    assert request.headers["authorization"] == "Bearer sk-test"
    assert json.loads(request.content) == {"model": "vendor/embed", "input": ["first", "second"]}


def test_no_embedding_model_means_no_provider(client: httpx.AsyncClient) -> None:
    assert make_embedding_provider(Settings(embed_model=""), client) is None
    assert isinstance(make_embedding_provider(Settings(), client), OllamaEmbeddings)


# --- The service -----------------------------------------------------------------------------


class CountingProvider:
    """Vectors from a table; counts every text it is asked to embed."""

    def __init__(self, table: dict[str, list[float]], model: str = "nomic-embed-text") -> None:
        self.table, self._model = table, model
        self.asked: list[str] = []

    @property
    def model(self) -> str:
        return self._model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.asked.extend(texts)
        return [self.table[t] for t in texts]


class FailingProvider(CountingProvider):
    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise LlmError("llm_unavailable", "connection refused", "ollama")


TABLE = {
    "search_query: history": [1.0, 0.0],
    "search_document: fort": [0.9, 0.1],
    "search_document: mall": [0.1, 0.9],
}


def test_similarity_is_the_cosine_with_nomic_task_prefixes() -> None:
    provider = CountingProvider(TABLE)
    service = Embeddings(provider, MemoryVectorStore(), lambda: NOW)

    found = run(service.similarity("history", {"a": "fort", "b": "mall"}))

    assert isinstance(found, dict)
    assert found["a"] == round(cosine([1.0, 0.0], [0.9, 0.1]), 6)
    assert found["a"] > found["b"]
    assert provider.asked == [
        "search_query: history",
        "search_document: fort",
        "search_document: mall",
    ]


def test_stored_vectors_are_not_embedded_again() -> None:
    provider, store = CountingProvider(TABLE), MemoryVectorStore()
    service = Embeddings(provider, store, lambda: NOW)
    run(service.similarity("history", {"a": "fort"}))
    provider.asked.clear()

    run(service.similarity("history", {"a": "fort", "b": "mall"}))

    assert provider.asked == ["search_document: mall"]  # only the new text
    assert vector_key("nomic-embed-text", "search_document: fort") in store.vectors


def test_a_model_that_does_not_answer_is_unavailable() -> None:
    service = Embeddings(FailingProvider({}), MemoryVectorStore(), lambda: NOW)
    found = run(service.similarity("history", {"a": "fort"}))
    assert isinstance(found, Unavailable)
    assert found.reason == "embeddings_unavailable"


# --- Ranking ---------------------------------------------------------------------------------


class FakeSimilarity:
    def __init__(self, scores: dict[str, float] | Unavailable) -> None:
        self.scores = scores
        self.asked: list[tuple[str, dict[str, str]]] = []

    async def similarity(
        self, query: str, documents: dict[str, str]
    ) -> dict[str, float] | Unavailable:
        self.asked.append((query, documents))
        if isinstance(self.scores, Unavailable):
            return self.scores
        return {key: self.scores.get(key, 0.0) for key in documents}


FORT = place("osm:way/10", "Old Fort", "attraction", tags={"description": "fort"})
STALL = place("osm:way/11", "Clock Lane", "attraction")


def world_with(*places: Any, similarity: Any = None) -> World:
    world = World(similarity=similarity)
    world.places = FakePlaces(
        places_result([*places, *filler("attraction", 30), *filler("food", 30, start=5000)])
    )
    return world


def candidates(world: World) -> dict[str, Any]:
    state: PlanState = {}
    runtime: Runtime[PlanDeps] = world.runtime()
    state.update(asyncio.run(load_context(state, runtime)))
    found = asyncio.run(research_places(state, runtime))["candidates"]
    return {c.name: c for c in found.attractions + found.food}


def test_meaning_lifts_the_place_closer_to_the_trip() -> None:
    plain = candidates(world_with(FORT, STALL))
    assert plain["Old Fort"].score == plain["Clock Lane"].score  # same tags, same spot

    similarity = FakeSimilarity({FORT.id: 0.8, STALL.id: 0.2})
    ranked = candidates(world_with(FORT, STALL, similarity=similarity))

    assert ranked["Old Fort"].score > ranked["Clock Lane"].score
    query, documents = similarity.asked[0]
    assert query == trip_query(_context(world_with()))
    assert documents[FORT.id] == "Old Fort. attraction. fort"


def _context(world: World) -> Any:
    state: PlanState = {}
    return asyncio.run(load_context(state, world.runtime()))["context"]


def test_a_place_with_a_wikipedia_entry_outranks_one_without() -> None:
    famous = place("osm:way/12", "Lion Gate", "attraction", tags={"wikidata": "Q1"})
    found = candidates(world_with(famous, STALL))
    assert found["Lion Gate"].score > found["Clock Lane"].score


def test_without_the_model_places_are_ranked_as_without_one() -> None:
    down = candidates(
        world_with(
            FORT,
            STALL,
            similarity=FakeSimilarity(Unavailable("ollama", "embeddings_unavailable", "down")),
        )
    )
    none = candidates(world_with(FORT, STALL))
    assert {n: c.score for n, c in down.items()} == {n: c.score for n, c in none.items()}


def test_the_query_never_holds_the_travellers_notes() -> None:
    world = world_with(FORT, STALL, similarity=FakeSimilarity({}))
    world.trip["notes"] = "my passport number is in my bag"
    candidates(world)
    query, documents = world.similarity.asked[0]
    assert "passport" not in query
    assert all("passport" not in text for text in documents.values())


def test_notability_and_place_text() -> None:
    assert notability({"wikipedia": "en:Hawa Mahal"}) == 1.0
    assert notability({"tourism": "attraction"}) == 0.5
    assert notability({"heritage": "2"}) == 0.5
    assert notability({"amenity": "marketplace"}) == 0.0
    assert place_text(
        place("osm:n/1", "Kalighat", "temple", tags={"building": "yes", "historic:en": "temple"})
    ) == ("Kalighat. temple")


# --- ADR 0079: well-known places, and names that aren't places --------------------------------


class FakeFame:
    def __init__(self, counts: dict[str, int]) -> None:
        self.counts = counts

    async def about(self, qid: str) -> None:
        return None

    async def fame(self, qids: list[str]) -> dict[str, int]:
        return {q: n for q, n in self.counts.items() if q in qids}


def test_the_more_widely_known_sight_ranks_first() -> None:
    known = place("osm:way/20", "Big Fort", "attraction", tags={"wikidata": "Q20"})
    minor = place("osm:way/21", "Little Fort", "attraction", tags={"wikidata": "Q21"})
    world = world_with(known, minor)
    world.wiki = FakeFame({"Q20": 40, "Q21": 1})
    found = candidates(world)
    assert found["Big Fort"].score > found["Little Fort"].score


def test_a_place_past_the_radius_is_left_out() -> None:
    # In the search square's corner, but about 12.7 km away: the search is 10 km.
    corner = place("osm:way/22", "Next Town Park", "attraction", lat=26.9124 + 0.0809,
                   lon=75.7873 + 0.0907, tags={"wikidata": "Q22"})  # fmt: skip
    assert "Next Town Park" not in candidates(world_with(corner))


@pytest.mark.parametrize(
    ("name", "poor"),
    [
        ("Local Tibetan BLIND DATE top fancy market", True),
        ("Riva restaurant (30-50 rupees for plate)", True),
        ("Food Stalls", True),
        ("Stunning views!", True),
        ("DVC Headquarters, Kolkata", True),
        ("Glenary's", False),
        ("Kunga restaurant", False),
        ("Topkapi Palace", False),
        ("Top Station", False),
        ("Himalayan Java Coffee", False),
        ("Клуб", False),
    ],
)
def test_names_that_name_no_place(name: str, poor: bool) -> None:
    assert doubtful(name) is poor


def test_offices_and_military_land_are_not_for_visitors() -> None:
    assert not_for_visitors({"historic": "fort", "landuse": "military"})
    assert not_for_visitors({"building": "office"})
    assert not not_for_visitors({"building": "yes", "tourism": "museum"})


def test_a_described_local_place_to_eat_beats_a_chain() -> None:
    tags = {"cuisine": "nepalese", "phone": "1", "website": "https://a.example"}
    assert described(tags) == 1.0
    assert described({**tags, "brand": "Subway"}) == 0.0
    assert described({}) == 0.0


def test_a_museum_with_no_subject_serves_history() -> None:
    assert "history" in interests_of("museum", {})
    assert "history" not in interests_of("museum", {"museum": "art"})
    assert "history" in interests_of("museum", {"museum": "art", "historic": "building"})


def test_a_name_can_only_lower_a_score() -> None:
    """Anyone can edit a name (§16.5): no wording may lift a place."""
    plain = candidates(world_with(place("osm:way/30", "Lake Park", "park")))["Lake Park"].score
    for name in ("Best park in town", "Famous UNESCO wonder", "Must see! 5 stars!"):
        assert candidates(world_with(place("osm:way/30", name, "park")))[name].score <= plain

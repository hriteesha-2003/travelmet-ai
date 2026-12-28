"""What the planning graph's nodes run with: LangGraph's runtime context (§10.6).

The context is not checkpointed: it holds connections and the job's ids, which the
worker builds again when it resumes a run. Nodes depend on these protocols, so their
unit tests run with fakes (tests/unit/planning_fakes.py); the real adapters and
repositories satisfy them.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from app.core.clock import Clock
from app.core.db import Document
from app.integrations.base import Unavailable
from app.integrations.fx import FxRate
from app.integrations.places import PlacesResult
from app.integrations.routing import Matrix, Point, Route
from app.integrations.weather import WeatherResult
from app.integrations.wiki import About
from app.llm.base import LlmError
from app.llm.calls import LlmClient
from app.modules.destinations.dataset import Dataset, Defaults
from app.modules.itinerary.repository import SavedVersion
from app.planning.web_prices import WebSearch
from app.planning.workflow import LLM_FAILURES, JobContext, PlanningFailed, llm_failure_code


class Trips(Protocol):
    async def get(self, *, user_id: str, trip_id: str) -> Document | None: ...
    async def set_current_version(
        self, *, user_id: str, trip_id: str, version_id: str, now: datetime, fresh: bool = False
    ) -> bool: ...
    async def set_review_outcome(
        self,
        *,
        user_id: str,
        trip_id: str,
        status: str,
        approved_version_id: str | None,
        now: datetime,
    ) -> bool: ...


class Versions(Protocol):
    async def save_generated(
        self, *, user_id: str, trip_id: str, job_id: str, build: Callable[[int], Document]
    ) -> SavedVersion: ...
    async def decide(
        self, *, user_id: str, version_id: str, review: Document, now: datetime
    ) -> Document | None: ...
    async def supersede_approved(
        self, *, user_id: str, trip_id: str, keep: str, now: datetime
    ) -> int: ...
    async def save_candidates(self, *, user_id: str, trip_id: str, pool: Document) -> None: ...
    async def get(self, *, user_id: str, version_id: str) -> Document | None: ...


class Datasets(Protocol):
    async def dataset(self, slug: str) -> Dataset | None: ...
    async def defaults(self) -> Defaults | None: ...


class Places(Protocol):
    async def around(
        self, lat: float, lon: float, *, radius_m: int | None = None
    ) -> PlacesResult | Unavailable: ...


class WeatherSource(Protocol):
    async def for_dates(
        self,
        lat: float,
        lon: float,
        *,
        tz: str | None,
        start: date,
        end: date,
        now: datetime | None = None,
    ) -> WeatherResult: ...


class Rates(Protocol):
    async def rate(self, base: str, quote: str) -> FxRate | Unavailable: ...


class Wiki(Protocol):
    async def about(self, qid: str) -> About | None: ...
    async def fame(self, qids: list[str]) -> dict[str, int]: ...


class Similarity(Protocol):
    """ADR 0072: how close each place's description is to the trip, by meaning
    (app/modules/embeddings/service.py)."""

    async def similarity(
        self, query: str, documents: dict[str, str]
    ) -> dict[str, float] | Unavailable: ...


class Ratings(Protocol):
    """The user's ratings (app/modules/feedback/repository.py), for PERS-02's signals."""

    async def find(
        self, *, user_id: str, trip_id: str | None, target_type: str | None, limit: int
    ) -> list[Document]: ...


class Routing(Protocol):
    async def matrix(self, points: list[Point]) -> Matrix: ...
    async def route(self, points: list[Point]) -> Route: ...


@dataclass(frozen=True)
class Services:
    """Built once per worker (app/workers/settings.py) and shared by every run."""

    trips: Trips
    versions: Versions  # itinerary versions (T-125)
    destinations: Datasets
    places: Places
    weather: WeatherSource
    rates: Rates
    routing: Routing
    llm: LlmClient  # the Planner's model; every call recorded in llm_calls (PLAT-04)
    clock: Clock
    default_radius_m: int  # PLACES_RADIUS_M: the search radius outside curated areas
    wiki: Wiki | None = None  # T-207: descriptions and photos; none in tests by default
    # T-307: the user's ratings, for what they've taught us (PERS-02). None plans without
    # them: evaluation runs and most tests.
    feedback: Ratings | None = None
    # ADR 0072: semantic ranking of places. None ranks by tags, notability and distance.
    similarity: Similarity | None = None
    # ADR 0078: prices from web pages where there is no price index. None: unavailable.
    web_search: WebSearch | None = None


@dataclass(frozen=True)
class PlanDeps:
    """One run's context: the shared services and the job being planned."""

    services: Services
    job: JobContext


FAILED = "This step ran into a problem."


@asynccontextmanager
async def step(deps: PlanDeps, node: str, started: str) -> AsyncIterator[None]:
    """Reports `node.started` now and `node.failed` if the step raises (§13.2).

    The node reports `node.completed` itself, with a message from its results.
    Cancellation is not a failure: a worker shutting down leaves the job for arq
    to run again, and the graph resumes from its last checkpoint (§13.3).
    """
    progress = deps.job.progress
    await progress.node("started", node, started)
    try:
        yield
    except PlanningFailed as failure:
        await progress.node("failed", node, failure.message, {"code": failure.code})
        raise
    except LlmError as error:  # the job runner maps it to the same code (§17)
        code = llm_failure_code(error.code)
        await progress.node("failed", node, LLM_FAILURES[code], {"code": code})
        raise
    except Exception:
        await progress.node("failed", node, FAILED, {"code": "internal_error"})
        raise

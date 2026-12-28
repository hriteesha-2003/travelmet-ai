"""arq worker configuration (blueprint §9: worker runs every LangGraph workflow).

Start a worker:   arq app.workers.settings.WorkerSettings
Health check:     arq --check app.workers.settings.WorkerSettings

Jobs: `ping` (queue check, T-002), `generate_trip` (one planning run, T-119), which
runs the planning graph (T-121) with its checkpoints in MongoDB, `resume_review`
(the user's decision, T-130), which resumes that graph, and `answer_question` (one
answer from the trip assistant, T-303), which runs the assistant's graph.
"""

from datetime import timedelta
from typing import Any, ClassVar

from arq.connections import RedisSettings

from app.assistant.graph import AssistantGraph
from app.assistant.tools import Tools
from app.core.clock import system_clock
from app.core.config import get_settings
from app.core.db import make_client
from app.core.logging import configure_logging
from app.integrations.base import make_http_client
from app.integrations.cache import MongoCache
from app.integrations.fx import FrankfurterRates
from app.integrations.places import OverpassPlaces
from app.integrations.routing import OsrmRouting
from app.integrations.weather import OpenMeteoWeather
from app.integrations.web_search import TavilySearch
from app.integrations.wiki import WikiSource
from app.llm.calls import LlmClient, MongoCallLog
from app.llm.embeddings import make_embedding_provider
from app.llm.factory import make_llm_provider
from app.modules.assistant.repository import ConversationRepository
from app.modules.destinations.repository import DestinationRepository
from app.modules.embeddings.repository import MongoVectorStore
from app.modules.embeddings.service import Embeddings
from app.modules.feedback.repository import FeedbackRepository
from app.modules.itinerary.repository import VersionRepository
from app.modules.jobs.events import EventStore, RedisDoorbell
from app.modules.jobs.repository import JobRepository
from app.modules.trips.repository import TripRepository
from app.modules.users.preferences_repository import PreferencesRepository
from app.planning.checkpointer import MongoCheckpointer
from app.planning.deps import Services
from app.planning.graph import GraphWorkflow
from app.workers.assistant import AssistantJobDeps, answer_question
from app.workers.generation import GenerationDeps, generate_trip, resume_review
from app.workers.jobs import ping


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(get_settings().redis_url)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    client = make_client(settings)
    db = client[settings.mongodb_db]
    ctx["mongo"] = client
    # One HTTP client per worker process, shared by every run's adapters. Each adapter
    # throttles itself per process (Overpass: one query per OVERPASS_MIN_INTERVAL_S).
    http = ctx["http"] = make_http_client(settings)
    cache = MongoCache(db)
    trips = TripRepository(db)
    versions = VersionRepository(db)
    # ADR 0072: places ranked by meaning too, when EMBED_MODEL names a model.
    embedder = make_embedding_provider(settings, http)
    vectors = MongoVectorStore(db, keep=timedelta(days=settings.embed_cache_days))
    services = Services(
        trips=trips,
        versions=versions,
        destinations=DestinationRepository(db),
        places=OverpassPlaces(client=http, cache=cache, settings=settings),
        weather=OpenMeteoWeather(client=http, cache=cache, settings=settings),
        rates=FrankfurterRates(client=http, cache=cache, settings=settings),
        routing=OsrmRouting(client=http, cache=cache, settings=settings),
        llm=LlmClient(make_llm_provider(settings, http), MongoCallLog(db)),
        clock=system_clock,
        default_radius_m=settings.places_radius_m,
        wiki=WikiSource(client=http, cache=cache, settings=settings),
        feedback=FeedbackRepository(db),  # T-307: learned signals (PERS-02)
        web_search=(
            TavilySearch(client=http, cache=cache, settings=settings, api_key=key)
            if (key := settings.tavily_api_key)
            else None
        ),
        similarity=Embeddings(embedder, vectors, system_clock) if embedder else None,
    )
    jobs = JobRepository(db)
    # Rings go out on the worker's own Redis connection; only the API listens.
    events = EventStore(db, RedisDoorbell(ctx["redis"]))
    ctx["generation"] = GenerationDeps(
        jobs=jobs,
        trips=trips,
        events=events,
        workflow=GraphWorkflow(services, MongoCheckpointer(db)),
        clock=system_clock,
        timeout_s=settings.job_timeout_s,
    )
    # The assistant looks things up with the planner's adapters, so their caches serve both.
    ctx["assistant"] = AssistantJobDeps(
        jobs=jobs,
        trips=trips,
        versions=versions,
        preferences=PreferencesRepository(db),
        conversations=ConversationRepository(db),
        events=events,
        graph=AssistantGraph(),
        llm=services.llm,
        tools=Tools(
            places=services.places,
            weather=services.weather,
            datasets=services.destinations,
            default_radius_m=settings.places_radius_m,
            clock=system_clock,
        ),
        clock=system_clock,
        timeout_s=settings.job_timeout_s,
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["http"].aclose()
    await ctx["mongo"].close()


class WorkerSettings:
    functions: ClassVar[list[Any]] = [ping, generate_trip, resume_review, answer_question]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = redis_settings()
    # A crashed worker's job runs once more (§13.3: "arq retries the job once").
    max_tries = 2
    # Backstop only: the job enforces JOB_TIMEOUT_S itself and records job_timeout.
    job_timeout = int(get_settings().job_timeout_s) + 60
    max_jobs = get_settings().worker_max_jobs
    health_check_interval = 10

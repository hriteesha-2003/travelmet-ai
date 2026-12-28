"""FastAPI entry point.

Run from apps/api:  .venv\\Scripts\\python -m uvicorn app.main:app --reload
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from arq.connections import ArqRedis
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pymongo import IndexModel
from redis.asyncio import ConnectionPool

from app.core import health
from app.core.config import Settings, get_settings
from app.core.db import ensure_indexes, make_client
from app.core.errors import ErrorEnvelope, register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.integrations import cache
from app.integrations.base import Throttle, make_http_client
from app.llm import calls as llm_calls
from app.modules.assistant import repository as conversations_repository
from app.modules.assistant import router as assistant
from app.modules.auth import repository as users_repository
from app.modules.auth import resets_repository, sessions_repository
from app.modules.auth import router as auth
from app.modules.destinations import repository as destinations_repository
from app.modules.destinations import router as destinations
from app.modules.embeddings import repository as embeddings_repository
from app.modules.feedback import repository as feedback_repository
from app.modules.feedback import router as feedback
from app.modules.itinerary import repository as versions_repository
from app.modules.itinerary import router as versions
from app.modules.jobs import events as job_events
from app.modules.jobs import repository as jobs_repository
from app.modules.jobs import router as jobs
from app.modules.sharing import repository as shares_repository
from app.modules.sharing import router as sharing
from app.modules.trips import repository as trips_repository
from app.modules.trips import router as trips
from app.modules.users import preferences_repository
from app.modules.users import router as users
from app.planning import checkpointer

# Every collection's indexes, created at startup. Add each new module's here.
INDEXES: dict[str, list[IndexModel]] = {
    users_repository.COLLECTION: users_repository.INDEXES,
    sessions_repository.COLLECTION: sessions_repository.INDEXES,
    resets_repository.COLLECTION: resets_repository.INDEXES,  # P1 (T-309)
    cache.COLLECTION: cache.INDEXES,
    destinations_repository.COLLECTION: destinations_repository.INDEXES,
    trips_repository.COLLECTION: trips_repository.INDEXES,
    versions_repository.COLLECTION: versions_repository.INDEXES,  # the worker writes (T-125)
    versions_repository.CANDIDATES: versions_repository.CANDIDATE_INDEXES,  # T-204
    llm_calls.COLLECTION: llm_calls.INDEXES,
    jobs_repository.COLLECTION: jobs_repository.INDEXES,
    job_events.COLLECTION: job_events.INDEXES,
    preferences_repository.COLLECTION: preferences_repository.INDEXES,  # P1 (T-105)
    conversations_repository.COLLECTION: conversations_repository.INDEXES,  # P1 (T-301)
    feedback_repository.COLLECTION: feedback_repository.INDEXES,  # P1 (T-306)
    shares_repository.COLLECTION: shares_repository.INDEXES,  # P2 (T-408)
    embeddings_repository.COLLECTION: embeddings_repository.INDEXES,  # ADR 0072; the worker writes
    **checkpointer.INDEXES,  # the planning graph's checkpoints (T-121); the worker writes them
}

# All API routes live under /api/v1 (§16.1 scopes the refresh cookie to
# /api/v1/auth). The browser, Vite and nginx all use the same paths.
API_PREFIX = "/api/v1"
# What the web app sends cross-origin (§16.7): the methods its routes use, and its headers.
CORS_METHODS = ["GET", "POST"]
CORS_HEADERS = [
    "Authorization",
    "Content-Type",
    "Last-Event-ID",
    "X-Request-ID",
    "X-Travelmet-CSRF",
]


def create_app(
    settings: Settings | None = None,
    indexes: dict[str, list[IndexModel]] | None = None,
) -> FastAPI:
    """Build the app. A factory (not a module-level app) lets tests make fresh instances."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Startup: connect and make sure indexes exist. Fails fast if MongoDB is unreachable.
        client = make_client(settings)
        app.state.db = client[settings.mongodb_db]
        await ensure_indexes(app.state.db, INDEXES if indexes is None else indexes)
        # One HTTP client and one Photon throttle per process, shared by every request.
        app.state.http = make_http_client(settings)
        app.state.photon_throttle = Throttle(settings.photon_min_interval_s)
        app.state.overpass_throttle = Throttle(settings.overpass_min_interval_s)
        app.state.osrm_throttle = Throttle(settings.osrm_min_interval_s)
        # Redis: the job queue and rate-limit counters. It connects on first use, so the
        # API starts (and everything but generation works) even while Redis is down.
        app.state.redis = ArqRedis(ConnectionPool.from_url(settings.redis_url))
        # One Redis subscription wakes every open event stream in this process (T-120).
        # It retries in the background while Redis is down; streams poll MongoDB meanwhile.
        app.state.doorbell = job_events.RedisDoorbell(app.state.redis)
        app.state.doorbell.start()
        app.state.events = job_events.EventStore(app.state.db, app.state.doorbell)
        yield
        # Shutdown.
        await app.state.doorbell.stop()
        await app.state.redis.aclose(close_connection_pool=True)
        await app.state.http.aclose()
        await client.close()

    app = FastAPI(
        title="Travelmet AI API",
        version="0.1.0",
        lifespan=lifespan,
        # Document the error envelope on every route in the OpenAPI spec (used by T-008).
        responses={"default": {"model": ErrorEnvelope, "description": "Error"}},
    )
    app.state.settings = settings

    register_error_handlers(app)
    app.add_middleware(RequestContextMiddleware)
    # §16.7: CORS for the configured web origins only, with credentials, never "*".
    # The web app itself is same-origin (Vite's proxy, nginx), so it doesn't need this;
    # a web app hosted on its own origin does. Any other site gets no CORS headers, so
    # browsers keep it from reading responses. Added last, so it runs first.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.web_origins,
        allow_credentials=True,
        allow_methods=CORS_METHODS,
        allow_headers=CORS_HEADERS,
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    # §16.7, T-412: outermost, so preflights, errors and the 500 envelope carry them too.
    app.add_middleware(SecurityHeadersMiddleware, api_prefix=API_PREFIX)
    api = APIRouter(prefix=API_PREFIX)
    api.include_router(health.router)
    api.include_router(auth.router)
    api.include_router(destinations.router)
    api.include_router(trips.router)
    api.include_router(jobs.router)
    api.include_router(versions.router)
    api.include_router(users.router)
    api.include_router(assistant.router)
    api.include_router(feedback.router)
    api.include_router(sharing.router)
    app.include_router(api)
    # Plain /health as well, for container health checks and quick curl checks.
    app.include_router(health.router, include_in_schema=False)

    return app


app = create_app()

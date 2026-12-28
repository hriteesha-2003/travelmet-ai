"""Settings read from environment variables (PLAT-05, blueprint §20.3).

Every variable is documented in the repository's `.env.example`. Values come
from the process environment or a local, git-ignored `.env` file.
"""

import re
import secrets
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Depends, Request
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.modules.trips.options import MAX_DAYS, P0_MAX_DAYS

# A results file's name (app/evaluation/results.py): a full run, or one suite or chosen
# cases, e.g. 2027-01-05-abc1234-long.json (T-414).
_RESULTS_NAME = re.compile(
    r"\d{4}-\d{2}-\d{2}-[0-9a-f]{7,40}(-(quality|robustness|long|added|cases))?\.json"
)
# An origin as browsers send it: scheme, host, optional port; no path, no trailing slash.
_ORIGIN = re.compile(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    mongodb_url: str = "mongodb://localhost:27017"
    mongodb_db: str = "travelmet"
    # How long to wait for MongoDB before giving up (startup, health check, queries).
    mongodb_timeout_ms: int = 5000

    # Host port 6380 maps to the compose Redis (see docker-compose.yml).
    redis_url: str = "redis://localhost:6380/0"

    # LLM provider (blueprint §10.7, T-117: app/llm/). Local Ollama is the default; a
    # hosted OpenAI-compatible provider is opt-in and its data terms must be checked
    # first (§16.6). For OpenRouter: LLM_BASE_URL=https://openrouter.ai/api/v1.
    llm_provider: Literal["ollama", "openai_compatible"] = "ollama"
    # Spike result (A-08/A-09): qwen3:4b is ~205 s per Planner call on this CPU,
    # qwen3:8b ~325 s. The default dev model is still to be confirmed.
    llm_model: str = "qwen3:4b"
    llm_base_url: str = "http://localhost:11434"
    # Ollama only: the context window asked for (`num_ctx`), the prompt and the reply
    # together. Without it, Ollama's default (4096 tokens with no GPU) cut 4,445- and
    # 6,258-token Planner prompts without an error (ADR 0070). Unset: the server's
    # default (OLLAMA_CONTEXT_LENGTH).
    llm_context_tokens: int | None = Field(default=16384, ge=2048)
    llm_timeout_s: float = 300.0
    llm_api_key: SecretStr | None = None  # hosted providers only; never logged
    # Some OpenAI-compatible APIs reject `seed` (Gemini: "Unknown name seed"): false leaves
    # it out of every request (ADR 0075).
    llm_send_seed: bool = True
    # Gemini refuses schemas with length, range or pattern limits ("too many states"):
    # false sends the schema without them; answers are still validated in full in code.
    llm_schema_constraints: bool = True
    # Connection errors, 429 and 5xx are retried (§13.3: 2 transport retries). A timeout
    # is not: a local model that ran out of time would only time out again.
    llm_retries: int = 2
    # ADR 0072: the embedding model that ranks places by meaning, on the same provider
    # and base URL. Unset (empty): places are ranked by tags, notability and distance.
    embed_model: str | None = "nomic-embed-text"
    # How long a place's vector is kept in MongoDB before it is embedded again.
    embed_cache_days: int = Field(default=180, ge=1)

    # --- Generation jobs (T-119, §13, §16.3) ---
    job_timeout_s: float = 600.0  # whole job (§13.3); the job then fails job_timeout
    generation_limit: int = 5  # generations per user per window (PLAT-06)
    generation_window_s: int = 3600
    # The whole server's cap on plans in any 24 hours, across every user (§20.3, K11).
    # Unset: no cap (local development). 0: planning is off, as on the public demo by
    # default (§20.1). N: set it with a hosted LLM, below its spend cap.
    llm_daily_generation_cap: int | None = Field(default=None, ge=0)
    # Destination autocomplete (§16.3, T-404): searches per user per window. The web app
    # waits for a pause in typing, so a person typing normally stays well under it.
    autocomplete_limit: int = 60
    autocomplete_window_s: int = 60
    # The trip assistant (T-303, PLAT-09): questions per user per window, every trip.
    chat_limit: int = 30
    chat_window_s: int = 3600
    # The demo account may start generations only when this is on (§16.2, §20).
    # Off by default: the public demo shows seeded trips and calls no LLM (AC-13).
    demo_live_generation: bool = False
    # TRIP-10 (T-215): 8–14 day trips. On only with LONG_TRIPS_EVALUATION, the results
    # file (eval/results/<date>-<commit>-long.json for a run of that suite) of the
    # documented run that showed they plan well enough; CI checks the run and its
    # report exist (ADR 0055).
    long_trips_enabled: bool = False
    long_trips_evaluation: str | None = None
    # Jobs one worker runs at once. Low because a local CPU model serves one plan at a time.
    worker_max_jobs: int = 2
    # Event stream (T-120): how often an open stream re-reads MongoDB when the Redis
    # doorbell is quiet, and how often a quiet stream sends a keepalive comment.
    sse_poll_s: float = 2.0
    sse_keepalive_s: float = 15.0

    # --- Auth (§16.1) ---
    # HS256 signing key for access tokens: at least 32 random bytes. Required in
    # production. In development and test, a random key is made per process if
    # unset (everyone is signed out when the API restarts).
    # Generate one with:  python -c "import secrets; print(secrets.token_urlsafe(48))"
    jwt_secret: SecretStr | None = None
    access_token_ttl_s: int = 15 * 60
    refresh_token_ttl_days: int = 7
    # The web app's origins (§16.1, §16.7): the only ones CORS allows, and the only ones
    # the cookie-bearing endpoints accept (CSRF check). Exact origins, never "*".
    # Env var takes a JSON list: WEB_ORIGINS='["https://travelmet.example"]'
    web_origins: list[str] = ["http://localhost:5173", "http://localhost:8080"]
    # Secure cookies work on http://localhost too (browsers treat it as secure).
    cookie_secure: bool = True

    # --- External data adapters (§8.3, §13.3, DATA-08, DATA-12) ---
    # Sent in every adapter's User-Agent so providers can reach the operator.
    # Public services ask for this; set it before any shared deployment.
    contact_email: str | None = None
    adapter_retries: int = 2  # retries after the first attempt
    adapter_backoff_s: float = 0.5  # first retry waits this long, then doubles
    # Geocoding: Photon's public instance allows "very occasional searches".
    photon_base_url: str = "https://photon.komoot.io"
    photon_timeout_s: float = 8.0
    photon_min_interval_s: float = 1.0  # at most one request a second per process
    geocoding_cache_ttl_days: int = 30
    # ADR 0074: when Photon fails, search Open-Meteo's geocoding API instead.
    geocoding_fallback: bool = True
    # Places: Overpass (T-113). overpass-api.de is a community service: about 10,000
    # requests and 1 GB a day per user, and apps that only read OSM data are discouraged
    # there, so this is for a low-traffic demo (§21). Point it at a self-hosted or
    # commercial instance for anything more.
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    # ADR 0076: tried in order when the first fails or can't finish (overpass-api.de
    # refuses some hosts' shared addresses, as Photon does).
    overpass_fallback_urls: list[str] = ["https://overpass.private.coffee/api/interpreter"]
    overpass_timeout_s: float = 30.0  # §13.3; the query itself asks the server for 25 s
    overpass_min_interval_s: float = 5.0  # one batched query per destination anyway
    places_radius_m: int = 10_000  # §8.4: a destination's search radius defaults to 10 km
    places_cache_ttl_days: int = 7  # §11.1
    # Routes: the OSRM demo server has no SLA and serves car routes only, whatever
    # profile is asked for (A-03, ADR 0007). For development and a low-traffic demo.
    osrm_base_url: str = "https://router.project-osrm.org"
    osrm_timeout_s: float = 10.0  # §13.3
    osrm_min_interval_s: float = 1.0
    routing_cache_ttl_days: int = 7  # §11.1
    # Weather: Open-Meteo. Free API is for non-commercial use, under 10,000 calls a day;
    # data CC BY 4.0, credited "Weather data by Open-Meteo.com" (ADR 0008).
    open_meteo_forecast_url: str = "https://api.open-meteo.com/v1/forecast"
    open_meteo_archive_url: str = "https://archive-api.open-meteo.com/v1/archive"
    open_meteo_timeout_s: float = 8.0  # §13.3
    forecast_cache_ttl_hours: int = 3  # §11.1
    climate_cache_ttl_days: int = 30  # past years do not change
    # Exchange rates: Frankfurter (ECB reference rates, working days only).
    frankfurter_base_url: str = "https://api.frankfurter.dev/v1"
    frankfurter_timeout_s: float = 8.0  # §13.3
    fx_cache_ttl_hours: int = 12  # §11.1
    # Web prices (ADR 0078): with a Tavily key, destinations with no price index get
    # estimates read from web pages. Unset: their prices are unavailable. About 8 searches
    # a new destination; the free plan has 1,000 a month.
    tavily_api_key: SecretStr | None = None  # never logged
    tavily_base_url: str = "https://api.tavily.com"
    tavily_timeout_s: float = 20.0
    web_prices_cache_days: int = Field(default=7, ge=1)

    @field_validator("jwt_secret", "llm_daily_generation_cap", "tavily_api_key", mode="before")
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        # JWT_SECRET= (empty, as docker compose passes it through) means "not set".
        return None if value == "" else value

    @field_validator("web_origins")
    @classmethod
    def _exact_origins(cls, origins: list[str]) -> list[str]:
        # Browsers send "scheme://host[:port]", nothing more; anything else would match
        # no request (and "*" would let any site call the API with the user's cookie).
        for origin in origins:
            if not _ORIGIN.fullmatch(origin):
                raise ValueError(f"WEB_ORIGINS: {origin!r} is not an exact origin")
        return origins

    @model_validator(mode="after")
    def _jwt_secret_ready(self) -> "Settings":
        if self.jwt_secret is None:
            if self.app_env == "production":
                raise ValueError("JWT_SECRET must be set in production")
            self.jwt_secret = SecretStr(secrets.token_urlsafe(48))
        if len(self.jwt_secret.get_secret_value().encode()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 bytes")
        return self

    @model_validator(mode="after")
    def _production_is_https(self) -> "Settings":
        # §16.1, §16.7, T-412: a deployment's web app is served over https, so its
        # origins are https and the refresh cookie is Secure. The local defaults
        # (http://localhost) would let the CSRF check and CORS accept the wrong origin.
        if self.app_env == "production":
            plain = [origin for origin in self.web_origins if not origin.startswith("https://")]
            if plain:
                raise ValueError(f"WEB_ORIGINS must be https in production, not {plain}")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
        return self

    @model_validator(mode="after")
    def _long_trips_documented(self) -> "Settings":
        if self.long_trips_enabled and not (
            self.long_trips_evaluation and _RESULTS_NAME.fullmatch(self.long_trips_evaluation)
        ):
            raise ValueError(
                "LONG_TRIPS_ENABLED needs LONG_TRIPS_EVALUATION: the documented evaluation "
                "run's results file, e.g. 2027-01-05-abc1234-long.json (TRIP-10)"
            )
        return self

    @property
    def max_trip_days(self) -> int:
        """The longest trip this server plans (D-24, TRIP-10)."""
        return MAX_DAYS if self.long_trips_enabled else P0_MAX_DAYS

    @property
    def jwt_key(self) -> str:
        assert self.jwt_secret is not None  # set by the validator above
        return self.jwt_secret.get_secret_value()


@lru_cache
def get_settings() -> Settings:
    """One Settings instance per process; tests pass their own to create_app()."""
    return Settings()


def get_app_settings(request: Request) -> Settings:
    """FastAPI dependency: the Settings the running app was created with."""
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]

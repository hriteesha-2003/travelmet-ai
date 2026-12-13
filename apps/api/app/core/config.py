"""Settings read from environment variables (PLAT-05, blueprint §20.3).

Every variable is documented in the repository's `.env.example`. Values come
from the process environment or a local, git-ignored `.env` file.
"""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # LLM provider (blueprint §10.7). The adapter itself arrives in T-117.
    llm_provider: Literal["ollama", "openai_compatible"] = "ollama"
    # Spike result (A-08/A-09): qwen3:4b is ~205 s per Planner call on this CPU,
    # qwen3:8b ~325 s. The default dev model is still to be confirmed.
    llm_model: str = "qwen3:4b"
    llm_base_url: str = "http://localhost:11434"
    llm_timeout_s: float = 300.0


@lru_cache
def get_settings() -> Settings:
    """One Settings instance per process; tests pass their own to create_app()."""
    return Settings()

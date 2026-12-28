"""Choose the provider from configuration (PLAN-12): LLM_PROVIDER, LLM_MODEL,
LLM_BASE_URL, LLM_API_KEY, LLM_TIMEOUT_S, LLM_RETRIES, and for Ollama
LLM_CONTEXT_TOKENS.
"""

import httpx

from app.core.config import Settings
from app.llm.base import LlmProvider, Transport
from app.llm.ollama import OllamaProvider
from app.llm.openai_compatible import OpenAICompatibleProvider


def make_llm_provider(settings: Settings, client: httpx.AsyncClient) -> LlmProvider:
    transport = Transport(
        client=client,
        timeout_s=settings.llm_timeout_s,
        retries=settings.llm_retries,
        backoff_s=settings.adapter_backoff_s,
    )
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleProvider(
            transport,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            send_seed=settings.llm_send_seed,
            schema_constraints=settings.llm_schema_constraints,
        )
    return OllamaProvider(
        transport,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        context_tokens=settings.llm_context_tokens,
    )

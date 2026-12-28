"""T-002 check: a test prompt returns from the configured LLM.

Goes through the app's own provider adapter (T-117, app/llm/) with the same settings
(LLM_PROVIDER, LLM_BASE_URL, LLM_MODEL, LLM_TIMEOUT_S), so it verifies the exact
connection the worker will use, from wherever it runs:

    local:   .venv\\Scripts\\python scripts/check_ollama.py
    docker:  docker compose exec api python scripts/check_ollama.py
"""

import asyncio
import sys

from app.core.config import get_settings
from app.integrations.base import make_http_client
from app.llm.base import GenerateOptions, LlmError, Message
from app.llm.calls import CallContext, LlmClient, MemoryCallLog
from app.llm.factory import make_llm_provider

SCHEMA = {
    "type": "object",
    "properties": {"reply": {"type": "string"}},
    "required": ["reply"],
}


async def check() -> int:
    settings = get_settings()
    async with make_http_client(settings) as client:
        provider = make_llm_provider(settings, client)
        print(f"{provider.name} at {settings.llm_base_url}, model {provider.model}")
        log = MemoryCallLog()
        llm = LlmClient(provider, log)
        try:
            response = await llm.generate_structured(
                [Message("user", "Reply with the single word: ready")],
                SCHEMA,
                GenerateOptions(temperature=0),
                context=CallContext(node="check_ollama"),
            )
        except LlmError as error:
            print(f"FAILED ({error.code}): {error.message}")
            return 1

    usage = response.usage
    print(
        f"OK in {usage.latency_ms / 1000:.1f} s: {response.content}\n"
        f"   tokens in/out: {usage.input_tokens}/{usage.output_tokens}, "
        f"finish: {response.finish_reason}, recorded outcome: {log.calls[0].outcome}"
    )
    return 0


def main() -> int:
    return asyncio.run(check())


if __name__ == "__main__":
    sys.exit(main())

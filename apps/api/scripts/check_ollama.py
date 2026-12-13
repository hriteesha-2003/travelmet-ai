"""T-002 check: a test prompt returns from Ollama.

Uses the same settings as the app (LLM_BASE_URL, LLM_MODEL, LLM_TIMEOUT_S), so it
verifies the exact connection the API will use, from wherever it runs:

    local:   .venv\\Scripts\\python scripts/check_ollama.py
    docker:  docker compose exec api python scripts/check_ollama.py
"""

import json
import sys
import time
import urllib.error
import urllib.request

from app.core.config import get_settings


def main() -> int:
    settings = get_settings()
    base = settings.llm_base_url.rstrip("/")
    print(f"Ollama at {base}, model {settings.llm_model}")

    body = {
        "model": settings.llm_model,
        "stream": False,
        "think": False,
        "messages": [{"role": "user", "content": "Reply with the single word: ready"}],
        "format": {
            "type": "object",
            "properties": {"reply": {"type": "string"}},
            "required": ["reply"],
        },
        "options": {"temperature": 0},
    }
    request = urllib.request.Request(
        f"{base}/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=settings.llm_timeout_s) as response:
            data = json.load(response)
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"FAILED: could not reach Ollama: {exc}")
        return 1

    seconds = time.perf_counter() - started
    print(f"OK in {seconds:.1f} s: {data['message']['content']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

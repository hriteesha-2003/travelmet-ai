"""Structured JSON logging (PLAT-08, blueprint §16.8).

One JSON object per line. Every record gets the current `request_id`.
Never log passwords, tokens, cookies, email addresses or note text.

The code must not pass them in the first place: the tests read every record the
auth, trip and LLM paths write. The formatter is the second line (T-412). It masks
what slips through, in the message, in every extra field and in stack traces:
- fields named like a secret, whatever they hold;
- email addresses;
- JWTs and bearer tokens;
- the input Pydantic echoes in a validation error, which may be a note or a
  password.
"""

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.request_context import get_request_id

# Attributes every LogRecord has; anything else was passed via `extra=` and is emitted.
_STANDARD_ATTRS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "taskName"}
# Extras to drop: uvicorn's terminal-colour copy of each message.
_SKIP_ATTRS = _STANDARD_ATTRS | {"color_message"}

_factory_installed = False

# Extra fields that are never written, whatever they hold.
SECRET_KEYS = frozenset(
    {
        "password",
        "token",
        "access_token",
        "refresh_token",
        "cookie",
        "cookies",
        "authorization",
        "email",
        "notes",
        "prompt",
        "messages",
        "api_key",
        "jwt_secret",
    }
)
REDACTED = "[redacted]"
_PYDANTIC_INPUT = re.compile(r"input_value=.*?(?=, input_type=)")
_JWT = re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+")  # header.payload.signature
_BEARER = re.compile(r"(?i)\bbearer\s+[\w.~+/-]+=*")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def scrub_text(text: str) -> str:
    text = _PYDANTIC_INPUT.sub(f"input_value={REDACTED}", text)
    text = _JWT.sub("[token]", text)
    text = _BEARER.sub("Bearer [token]", text)
    return _EMAIL.sub("[email]", text)


def scrub(value: Any) -> Any:
    """`value` as it may be written: secret-named fields dropped, text masked."""
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {
            k: REDACTED if str(k).lower() in SECRET_KEYS else scrub(v) for k, v in value.items()
        }
    if isinstance(value, list | tuple | set | frozenset):
        return [scrub(v) for v in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return scrub_text(str(value))


def _install_record_factory() -> None:
    """Stamp request_id on every record at creation, so it is present for any handler."""
    global _factory_installed
    if _factory_installed:
        return
    original = logging.getLogRecordFactory()

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = original(*args, **kwargs)
        record.request_id = get_request_id()
        return record

    logging.setLogRecordFactory(factory)
    _factory_installed = True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
        }
        for key, value in record.__dict__.items():
            if key not in _SKIP_ATTRS and key not in payload:
                payload[key] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)  # server-side only
        return json.dumps(scrub(payload), default=str)


def configure_logging(level: str = "INFO") -> None:
    _install_record_factory()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    # Route uvicorn's own logs through the JSON handler. Its access log is replaced
    # by the one RequestContextMiddleware writes (with request_id, route and duration).
    # arq's CLI installs its own plain-text handler; drop it so worker logs are JSON only.
    for name in ("uvicorn", "uvicorn.error", "arq"):
        uv = logging.getLogger(name)
        uv.handlers = []
        uv.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers = []
    access.propagate = False

"""Uniform error envelope (PLAT-03, blueprint §12.1 and §17).

Every error response looks like:
    {"error": {"code": "trip_not_found", "message": "...", "details": {}, "request_id": "..."}}
Codes are stable strings, messages are human-readable, and no stack trace is ever sent.
Unexpected exceptions are turned into a 500 envelope by RequestContextMiddleware.
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_context import get_request_id


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    request_id: str | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody


class AppError(Exception):
    """Raise from services for any expected failure, e.g. AppError(404, "trip_not_found", ...)."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}
        self.headers = headers


class DependencyDown(Exception):
    """A service the request needs (Redis: queue, rate limits) could not be reached.

    Raised by adapters; services decide whether to fail with `service_unavailable()` or
    carry on without it.
    """


def service_unavailable() -> AppError:
    """§17: a dependency is down → 503 `service_unavailable`."""
    return AppError(503, "service_unavailable", "Service temporarily unavailable.")


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorEnvelope(
        error=ErrorBody(
            code=code, message=message, details=details or {}, request_id=get_request_id()
        )
    )
    return JSONResponse(status_code=status_code, content=body.model_dump(), headers=headers)


# Codes for errors raised by the framework itself (unknown route, wrong method, ...).
_HTTP_CODES = {
    400: ("bad_request", "The request was not understood."),
    401: ("auth_required", "Please sign in."),
    404: ("not_found", "Not found."),
    405: ("method_not_allowed", "That method is not allowed here."),
}


async def _app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return error_response(exc.status_code, exc.code, exc.message, exc.details, exc.headers)


async def _http_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code, message = _HTTP_CODES.get(exc.status_code, ("http_error", "The request failed."))
    headers = dict(exc.headers) if exc.headers else None
    return error_response(exc.status_code, code, message, headers=headers)


def _clean_msg(msg: str) -> str:
    # Our own validators raise ValueError("Use at least 8 characters."); Pydantic
    # prefixes that with "Value error, ", which the UI should not show.
    return msg.removeprefix("Value error, ")


async def _validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Keep only where and what. Pydantic's "input" echoes the user's data, which may be
    # personal, and "ctx" can hold objects that are not JSON-serialisable.
    fields = [
        {
            "loc": [str(part) for part in err["loc"]],
            "msg": _clean_msg(err["msg"]),
            "type": err["type"],
        }
        for err in exc.errors()
    ]
    return error_response(
        422, "validation_error", "Some fields are invalid.", details={"fields": fields}
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)

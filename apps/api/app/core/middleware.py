"""Request-ID and access-log middleware (PLAT-03, PLAT-08).

For every HTTP request this:
1. takes a safe incoming X-Request-ID or makes a new one, and stores it for logs and errors;
2. adds X-Request-ID to the response;
3. turns any unexpected exception into a 500 error envelope (trace logged server-side only);
4. writes one access log line: method, route, status, duration_ms.

It is plain ASGI rather than BaseHTTPMiddleware so the request ID is still set
while an unexpected exception is being handled.
"""

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response
from app.core.request_context import new_request_id, reset_request_id, set_request_id

logger = logging.getLogger("app.request")


def route_template(scope: Scope) -> str:
    """The matched route's full template, e.g. /api/v1/trips/{trip_id}.

    A route inside nested routers only knows its own part ("/trips/{trip_id}").
    Router prefixes are fixed text, so the missing front part is the same number
    of leading segments of the real path. Unmatched requests (404) log the path.
    """
    path: str = scope["path"]
    own = getattr(scope.get("route"), "path", None)
    if not own:
        return path
    missing = path.rstrip("/").count("/") - own.rstrip("/").count("/")
    if missing <= 0:
        return str(own)
    prefix = "/".join(path.split("/")[: missing + 1])
    return f"{prefix}{own}"


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        request_id = new_request_id(incoming)
        token = set_request_id(request_id)
        started = time.perf_counter()
        status = 500
        response_started = False

        async def send_with_id(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                message.setdefault("headers", [])
                message["headers"].append((b"x-request-id", request_id.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            logger.exception("unhandled_error")
            if response_started:
                raise  # headers already sent; nothing safe left to send
            response = error_response(500, "internal_error", "Something went wrong on our side.")
            await response(scope, receive, send_with_id)
        finally:
            logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    # Route template (e.g. /api/v1/trips/{trip_id}), never the query string.
                    "route": route_template(scope),
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            reset_request_id(token)

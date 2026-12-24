"""Security headers on every API response (§16.7, T-412).

The web image sends the app's own headers (apps/web/security-headers.conf). API
responses pass through nginx unchanged, and the API can also be reached directly, so
it sets these itself:

- `X-Content-Type-Options: nosniff`: a JSON body is never run as a script or a page.
- `Referrer-Policy: strict-origin-when-cross-origin`, the same as the web app.
- Under /api/ only:
  - `Cache-Control: no-store`, unless the route chose its own (the event stream
    says `no-cache`). Answers hold tokens and trips, so no browser or shared cache
    keeps them.
  - `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`. A JSON
    answer loads nothing, and no page may frame it.

  Not on /docs, whose page loads Swagger UI from a CDN.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

EVERY_RESPONSE = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}
API_RESPONSES = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}
API_CACHE = "no-store"


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, api_prefix: str) -> None:
        self.app = app
        self.api_prefix = api_prefix.rstrip("/") + "/"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        api = scope["path"].startswith(self.api_prefix)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in {**EVERY_RESPONSE, **(API_RESPONSES if api else {})}.items():
                    headers[name] = value
                if api and "cache-control" not in headers:
                    headers["Cache-Control"] = API_CACHE
            await send(message)

        await self.app(scope, receive, send_with_headers)

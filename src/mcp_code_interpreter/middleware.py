"""ASGI middleware that enforces a backend shared-secret header.

When the server is fronted by an API gateway (Azure APIM, Cloudflare,
Kong, etc.) the gateway injects an ``X-Backend-Auth`` header carrying a
secret known only to the gateway and the server. Any request that
reaches the server without the correct value is rejected with HTTP
403, preventing callers from bypassing the gateway by hitting the
container's public FQDN directly.

The middleware is a no-op when no token is configured, so the same
binary keeps working for local development and gateway-less
deployments.
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable

ASGIApp = Callable[[dict, Callable[[], Awaitable[dict]], Callable[[dict], Awaitable[None]]], Awaitable[None]]

_BYPASS_PATHS: tuple[bytes, ...] = (b"/healthz",)


class BackendAuthMiddleware:
    """Reject HTTP requests that lack the configured backend secret."""

    def __init__(self, app: ASGIApp, expected_token: str | None) -> None:
        self._app = app
        self._token = (expected_token or "").strip()

    async def __call__(self, scope: dict, receive, send) -> None:
        if not self._token or scope.get("type") != "http":
            await self._app(scope, receive, send)
            return

        raw_path: bytes = scope.get("raw_path") or scope.get("path", "").encode("ascii")
        if any(raw_path == bypass or raw_path.startswith(bypass + b"/") for bypass in _BYPASS_PATHS):
            await self._app(scope, receive, send)
            return

        provided = b""
        for name, value in scope.get("headers", []):
            if name == b"x-backend-auth":
                provided = value
                break

        if not hmac.compare_digest(provided, self._token.encode("utf-8")):
            await _send_forbidden(send)
            return

        await self._app(scope, receive, send)


async def _send_forbidden(send) -> None:
    body = b'{"error":"forbidden","detail":"missing or invalid X-Backend-Auth"}'
    await send(
        {
            "type": "http.response.start",
            "status": 403,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})

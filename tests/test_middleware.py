"""Tests for the backend-auth ASGI middleware."""

from __future__ import annotations

from typing import Any

import pytest

from mcp_code_interpreter.middleware import BackendAuthMiddleware


class _CapturingSend:
    """Async callable that records every ASGI event it receives."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)


async def _noop_receive() -> dict[str, Any]:
    return {"type": "http.disconnect"}


async def _passthrough_app(scope, receive, send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok", "more_body": False})


def _scope(path: str, headers: list[tuple[bytes, bytes]] | None = None) -> dict[str, Any]:
    return {
        "type": "http",
        "method": "GET",
        "path": path,
        "raw_path": path.encode("ascii"),
        "headers": headers or [],
    }


@pytest.mark.asyncio
async def test_noop_when_token_unset() -> None:
    mw = BackendAuthMiddleware(_passthrough_app, expected_token=None)
    send = _CapturingSend()
    await mw(_scope("/mcp"), _noop_receive, send)
    assert send.events[0]["status"] == 200


@pytest.mark.asyncio
async def test_rejects_missing_header() -> None:
    mw = BackendAuthMiddleware(_passthrough_app, expected_token="s3cret")
    send = _CapturingSend()
    await mw(_scope("/mcp"), _noop_receive, send)
    assert send.events[0]["status"] == 403


@pytest.mark.asyncio
async def test_rejects_wrong_value() -> None:
    mw = BackendAuthMiddleware(_passthrough_app, expected_token="s3cret")
    send = _CapturingSend()
    headers = [(b"x-backend-auth", b"nope")]
    await mw(_scope("/mcp", headers), _noop_receive, send)
    assert send.events[0]["status"] == 403


@pytest.mark.asyncio
async def test_accepts_correct_value() -> None:
    mw = BackendAuthMiddleware(_passthrough_app, expected_token="s3cret")
    send = _CapturingSend()
    headers = [(b"x-backend-auth", b"s3cret")]
    await mw(_scope("/mcp", headers), _noop_receive, send)
    assert send.events[0]["status"] == 200


@pytest.mark.asyncio
async def test_healthz_always_bypasses_auth() -> None:
    mw = BackendAuthMiddleware(_passthrough_app, expected_token="s3cret")
    send = _CapturingSend()
    await mw(_scope("/healthz"), _noop_receive, send)
    assert send.events[0]["status"] == 200


@pytest.mark.asyncio
async def test_non_http_scope_is_passthrough() -> None:
    mw = BackendAuthMiddleware(_passthrough_app, expected_token="s3cret")
    send = _CapturingSend()
    await mw({"type": "lifespan"}, _noop_receive, send)
    # passthrough app emits start+body
    assert len(send.events) == 2

"""ASGI middleware behaviour tests.

We hand-roll a minimal ASGI client (rather than depending on Starlette's
TestClient) so the middleware can be exercised in isolation. The
``recorder`` fixture intercepts httpx, so we can assert exactly which
endpoints the middleware POSTs to.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

import agent_on_call
from agent_on_call.asgi import AgentOnCallASGIMiddleware


async def _drive(app, *, method: str = "GET", path: str = "/", route_template: str | None = None) -> dict[str, Any]:
    """Drive a single ASGI HTTP request end-to-end against ``app``.

    Captures the start-line + body the app emits and returns them.
    """
    sent: dict[str, Any] = {"status": None, "body": b""}

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            sent["status"] = message["status"]
        elif message["type"] == "http.response.body":
            sent["body"] += message.get("body", b"")

    scope: dict[str, Any] = {
        "type": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "headers": [(b"x-request-id", b"req-xyz")],
        "query_string": b"",
        "scheme": "http",
        "client": ("127.0.0.1", 0),
        "server": ("testserver", 80),
    }
    if route_template is not None:
        class _FakeRoute:
            path = route_template

        scope["route"] = _FakeRoute()

    await app(scope, receive, send)
    return sent


@pytest.mark.asyncio
async def test_clean_response_emits_nothing(recorder):
    """Successful requests produce zero network traffic.

    Server traffic is not the SDK's concern — proper APM tools cover
    that. We're invisible until something breaks.
    """
    agent_on_call.init(
        service="svc",
        framework="fastapi",
        ingest_key="aoc_srv_t",
        backend_url="http://backend",
        environment="dev",
    )

    async def inner_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    wrapped = AgentOnCallASGIMiddleware(inner_app)
    out = await _drive(wrapped, path="/users/42", route_template="/users/{user_id}")
    assert out["status"] == 200
    assert out["body"] == b"ok"

    # Two event-loop yields would be enough to surface any deferred POST.
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    assert recorder.calls == []


@pytest.mark.asyncio
async def test_exception_emits_crash_bundle_then_reraises(recorder):
    agent_on_call.init(
        service="svc",
        ingest_key="aoc_srv_t",
        backend_url="http://backend",
    )

    async def inner_app(scope, receive, send):
        raise RuntimeError("kaboom")

    wrapped = AgentOnCallASGIMiddleware(inner_app)

    with pytest.raises(RuntimeError, match="kaboom"):
        await _drive(wrapped, path="/explode")

    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["url"].endswith("/api/v1/reports")
    bundle = call["json"]
    assert bundle["crash"]["signal"] == "server_exception"
    assert "RuntimeError" in bundle["crash"]["reason"]
    # The originating request is preserved as the single network event.
    assert bundle["network"][0]["type"] == "server_request"
    # The middleware should record the response status it saw (none was sent
    # before the throw), so it falls back to 500 on the network event.
    assert bundle["network"][0]["status"] == 500


@pytest.mark.asyncio
async def test_middleware_is_passthrough_when_init_skipped(recorder):
    # No init() call — middleware should silently no-op and forward.
    async def inner_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    wrapped = AgentOnCallASGIMiddleware(inner_app)
    out = await _drive(wrapped, path="/")
    assert out["status"] == 204
    assert recorder.calls == []


@pytest.mark.asyncio
async def test_websocket_scope_is_passed_through_untouched(recorder):
    agent_on_call.init(service="svc", ingest_key="aoc_srv_t", backend_url="http://backend")

    saw: dict[str, bool] = {"ran": False}

    async def inner_app(scope, receive, send):
        saw["ran"] = True
        assert scope["type"] == "websocket"

    wrapped = AgentOnCallASGIMiddleware(inner_app)
    await wrapped({"type": "websocket", "path": "/ws"}, lambda: None, lambda m: None)  # type: ignore[arg-type]
    assert saw["ran"] is True
    assert recorder.calls == []

"""ASGI middleware that turns every *failing* HTTP request into one
Agent On-Call crash bundle.

Behaviour per request:

* Clean response (any status, no unhandled exception): **no network
  traffic**. The browser SDK sends a session-end bundle on tab close to
  preserve pre-crash activity; on a server there's no analogous
  "session" to close, and high-RPS services would otherwise emit
  thousands of empty bundles per second. We're invisible until something
  breaks.

* Unhandled exception bubbles up to the middleware: ``await`` a POST to
  ``/api/v1/reports`` so the crash bundle lands before the worker
  process potentially dies, **then re-raise** the exception so the host
  framework's normal error handling continues.

This is an "outer" middleware — install it as the outermost layer (last
``app.add_middleware`` call) so it sees exceptions from inner middlewares
and route handlers, and so its session boundary matches the host's
request boundary.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

from . import _bundle, _client

logger = logging.getLogger("agent_on_call.asgi")

ASGIApp = Callable[[dict[str, Any], Callable[[], Awaitable[dict[str, Any]]], Callable[[dict[str, Any]], Awaitable[None]]], Awaitable[None]]


class AgentOnCallASGIMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[[], Awaitable[dict[str, Any]]],
        send: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        cfg = _client.get_config()
        if cfg is None:
            # SDK not initialised — pass through silently. Avoids hard
            # failures if someone forgets to call init() in tests.
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET")
        path = scope.get("path", "/")
        route = _extract_route_template(scope) or path

        session = _bundle.build_session(
            service=cfg.service,
            environment=cfg.environment,
            release=cfg.release,
            route=route,
            method=method,
            request_path=path,
            framework=cfg.framework,
        )

        started_ms = int(time.time() * 1000)
        status_holder: dict[str, int] = {}

        async def wrapped_send(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                status_holder["status"] = message.get("status", 0)
            await send(message)

        correlation_ids = _allowed_correlation_headers(scope.get("headers") or [])

        try:
            await self.app(scope, receive, wrapped_send)
        except BaseException as exc:  # re-raise after capture
            ended_ms = int(time.time() * 1000)
            request_event = _bundle.build_request_network_event(
                session_id=session["id"],
                method=method,
                request_path=path,
                status=status_holder.get("status") or 500,
                started_ms=started_ms,
                ended_ms=ended_ms,
                correlation_ids=correlation_ids,
                failure_reason=f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__,
            )
            crash_bundle = _bundle.build_crash_bundle(
                session=session,
                exc=exc if isinstance(exc, BaseException) else RuntimeError(str(exc)),
                request_event=request_event,
                route=route,
            )
            # await synchronously: we'd rather delay the 500 response a
            # beat than risk the worker dying before the POST completes.
            try:
                await _client.post_crash_async(crash_bundle)
            except Exception:  # pragma: no cover — defensive
                logger.exception("agent-on-call crash dispatch failed")
            raise

        # Clean exit — nothing to send. The browser SDK's session-end
        # path doesn't apply to per-request server work; see module
        # docstring.
        return


def _extract_route_template(scope: dict[str, Any]) -> str | None:
    """Best-effort lookup of the matched route template.

    Starlette/FastAPI stash the matched route on the scope. The exact key
    depends on the framework version, so we try the common ones.
    """
    route = scope.get("route")
    if route is not None:
        path = getattr(route, "path", None)
        if isinstance(path, str):
            return path
    # FastAPI ≥ 0.108 exposes the matched APIRoute via scope["endpoint"]
    # plus scope["route"]; older versions only set the path on the route
    # object. If we can't find a template, the caller will fall back to
    # the request path.
    return None


_ALLOWED_CORRELATION_HEADERS = frozenset(
    h.lower()
    for h in (
        "x-request-id",
        "x-correlation-id",
        "x-trace-id",
        "x-amzn-trace-id",
        "traceparent",
        "tracestate",
    )
)


def _allowed_correlation_headers(raw_headers: list[tuple[bytes, bytes]]) -> dict[str, str]:
    """Pluck allowlisted trace/request-id headers; everything else is dropped.

    The browser SDK's network capture is metadata-only and uses an
    allowlist; we mirror that policy. Authorization/Cookie are never
    captured here, even though redaction would catch them downstream.
    """
    out: dict[str, str] = {}
    for raw_name, raw_value in raw_headers:
        try:
            name = raw_name.decode("latin-1").lower()
        except UnicodeDecodeError:
            continue
        if name not in _ALLOWED_CORRELATION_HEADERS:
            continue
        try:
            value = raw_value.decode("latin-1")
        except UnicodeDecodeError:
            continue
        out[name] = value[:200]
    return out

"""Agent On-Call Python SDK — public surface.

Usage:

    import agent_on_call

    agent_on_call.init(
        service="billing-api",
        framework="fastapi",
        ingest_key="aoc_srv_...",
        backend_url="https://agent-on-call.example.com",
        environment="production",
        release="2026-05-23-abcd",
    )

    # FastAPI / Starlette:
    from agent_on_call import AgentOnCallASGIMiddleware
    app.add_middleware(AgentOnCallASGIMiddleware)

    # Anywhere else:
    try:
        risky()
    except Exception as exc:
        agent_on_call.capture_exception(exc, context={"job_id": job.id})
        raise
"""

from __future__ import annotations

from typing import Any

from . import _bundle, _client
from .asgi import AgentOnCallASGIMiddleware

__all__ = ["init", "capture_exception", "AgentOnCallASGIMiddleware"]

__version__ = "0.1.0"


def init(
    *,
    service: str,
    ingest_key: str,
    backend_url: str,
    environment: str = "production",
    release: str | None = None,
    framework: str = "other",
    debug: bool = False,
) -> None:
    """Configure the SDK for this process.

    Args:
        service: Service identifier — populates ``session.appId`` on the
            wire (e.g. ``"billing-api"``). Display-only; the backend
            resolves the *Service entity* from ``ingest_key``.
        ingest_key: The plaintext token shown once when the Service was
            minted in the dashboard. Sent as
            ``Authorization: Bearer <ingest_key>`` on every POST.
        backend_url: Base URL of the Agent On-Call deployment (no
            trailing slash needed).
        environment: Environment tag (``"production"``, ``"staging"``,
            etc.). Propagated to every bundle.
        release: Optional release identifier — populates
            ``session.release``.
        framework: Web framework hint for the dashboard (``"fastapi"``,
            ``"starlette"``, ``"django"``, ``"flask"``, ``"other"``).
            Sent in ``session.runtime.framework``; the dashboard pairs
            this with the Service's registered framework for display.
        debug: If True, log successful POSTs at INFO level. Failures are
            always logged at WARNING.
    """
    _client.configure(
        service=service,
        ingest_key=ingest_key,
        backend_url=backend_url,
        environment=environment,
        release=release,
        framework=framework,
        debug=debug,
    )


def capture_exception(
    exc: BaseException,
    *,
    context: dict[str, Any] | None = None,
    route: str | None = None,
) -> None:
    """Synchronously send a crash bundle for an arbitrary exception.

    Works outside an ASGI request (background jobs, scripts, CLI tools).
    Uses the synchronous HTTP client; blocks the caller until the POST
    completes or times out.
    """
    cfg = _client.get_config()
    if cfg is None:
        return
    session = _bundle.build_session(
        service=cfg.service,
        environment=cfg.environment,
        release=cfg.release,
        route=route,
        method="",
        request_path=route or "/",
        framework=cfg.framework,
    )
    bundle = _bundle.build_crash_bundle(
        session=session,
        exc=exc,
        request_event=None,
        route=route,
        extra_context=context,
    )
    _client.post_crash_sync(bundle)

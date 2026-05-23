"""HTTP transport + global config singleton.

The SDK is configured once via ``init()`` (process-wide); the resulting
config is consumed by the ASGI middleware and ``capture_exception``. There
is no per-request client; we share one ``httpx.Client``/``AsyncClient`` for
the process lifetime.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger("agent_on_call")

DEFAULT_TIMEOUT_S = 5.0


@dataclass
class _SdkConfig:
    service: str
    ingest_key: str
    backend_url: str
    environment: str
    release: str | None = None
    framework: str = "other"
    debug: bool = False


_CONFIG: _SdkConfig | None = None
_SYNC_CLIENT: httpx.Client | None = None
_ASYNC_CLIENT: httpx.AsyncClient | None = None


def configure(
    *,
    service: str,
    ingest_key: str,
    backend_url: str,
    environment: str = "production",
    release: str | None = None,
    framework: str = "other",
    debug: bool = False,
) -> None:
    """Set the process-wide SDK config.

    Repeated calls overwrite the previous config — useful in tests but not
    something application code should do.
    """
    global _CONFIG, _SYNC_CLIENT, _ASYNC_CLIENT
    # Close any previously-allocated clients so a re-init in tests doesn't
    # leak sockets.
    if _SYNC_CLIENT is not None:
        _SYNC_CLIENT.close()
        _SYNC_CLIENT = None
    if _ASYNC_CLIENT is not None:
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(_ASYNC_CLIENT.aclose())
            else:
                loop.run_until_complete(_ASYNC_CLIENT.aclose())
        except RuntimeError:
            pass
        _ASYNC_CLIENT = None

    _CONFIG = _SdkConfig(
        service=service,
        ingest_key=ingest_key,
        backend_url=backend_url.rstrip("/"),
        environment=environment,
        release=release,
        framework=framework,
        debug=debug,
    )


def get_config() -> _SdkConfig | None:
    return _CONFIG


def _ensure_sync_client() -> httpx.Client:
    global _SYNC_CLIENT
    if _SYNC_CLIENT is None:
        _SYNC_CLIENT = httpx.Client(timeout=DEFAULT_TIMEOUT_S)
    return _SYNC_CLIENT


def _ensure_async_client() -> httpx.AsyncClient:
    global _ASYNC_CLIENT
    if _ASYNC_CLIENT is None:
        _ASYNC_CLIENT = httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_S)
    return _ASYNC_CLIENT


def _headers(cfg: _SdkConfig) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {cfg.ingest_key}",
        "Content-Type": "application/json",
        "User-Agent": "agent-on-call-python/0.1.0",
    }


# NOTE: we deliberately do *not* run a whole-bundle redaction pass here —
# the redaction key-denylist includes "session" / "auth" / etc., which
# would match the bundle's own structural keys and wipe out the payload.
# Each user-supplied field (signal.metadata.context, traceback text,
# correlation header values) is scrubbed at construction time in
# `_bundle.py` instead. The backend re-applies the same rules, so it
# remains the source of truth.


def post_crash_sync(bundle: dict[str, Any]) -> None:
    cfg = _CONFIG
    if cfg is None:
        logger.warning("agent_on_call.capture_exception called before init(); dropping")
        return
    url = f"{cfg.backend_url}/api/v1/reports"
    try:
        resp = _ensure_sync_client().post(url, headers=_headers(cfg), json=bundle)
        if resp.status_code >= 400:
            logger.warning("agent-on-call crash POST failed: %s %s", resp.status_code, resp.text[:300])
        elif cfg.debug:
            logger.info("agent-on-call crash POST ok (%s)", resp.status_code)
    except httpx.HTTPError as exc:
        logger.warning("agent-on-call crash POST raised: %r", exc)


async def post_crash_async(bundle: dict[str, Any]) -> None:
    cfg = _CONFIG
    if cfg is None:
        logger.warning("agent_on_call: middleware fired before init(); dropping crash")
        return
    url = f"{cfg.backend_url}/api/v1/reports"
    try:
        resp = await _ensure_async_client().post(url, headers=_headers(cfg), json=bundle)
        if resp.status_code >= 400:
            logger.warning("agent-on-call crash POST failed: %s %s", resp.status_code, resp.text[:300])
        elif cfg.debug:
            logger.info("agent-on-call crash POST ok (%s)", resp.status_code)
    except httpx.HTTPError as exc:
        logger.warning("agent-on-call crash POST raised: %r", exc)


async def post_session_end_async(bundle: dict[str, Any]) -> None:
    cfg = _CONFIG
    if cfg is None:
        return
    url = f"{cfg.backend_url}/api/v1/session-end"
    try:
        resp = await _ensure_async_client().post(url, headers=_headers(cfg), json=bundle)
        if resp.status_code >= 400 and cfg.debug:
            logger.info(
                "agent-on-call session-end POST returned %s: %s",
                resp.status_code,
                resp.text[:300],
            )
    except httpx.HTTPError as exc:
        if cfg.debug:
            logger.info("agent-on-call session-end POST raised: %r", exc)

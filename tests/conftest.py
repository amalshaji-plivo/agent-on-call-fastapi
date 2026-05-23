"""Shared pytest fixtures.

We replace the SDK's real ``httpx.Client`` / ``httpx.AsyncClient`` with
in-memory clients backed by ``httpx.MockTransport`` so tests never touch
the network. Each fixture exposes a ``calls`` list that records every
intercepted POST as ``(url, headers, json)`` tuples — tests assert on the
contents.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from agent_on_call import _client


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.next_status: int = 201
        self.next_body: dict[str, Any] = {"ok": True}

    def handle(self, request: httpx.Request) -> httpx.Response:
        try:
            body = request.read()
            payload = httpx.Response(200, content=body).json() if body else {}
        except Exception:
            payload = {}
        self.calls.append(
            {
                "url": str(request.url),
                "headers": dict(request.headers),
                "json": payload,
                "method": request.method,
            }
        )
        return httpx.Response(self.next_status, json=self.next_body)


@pytest.fixture(autouse=True)
def reset_sdk_state(monkeypatch: pytest.MonkeyPatch):
    """Reset module-level singletons between tests."""
    monkeypatch.setattr(_client, "_CONFIG", None)
    monkeypatch.setattr(_client, "_SYNC_CLIENT", None)
    monkeypatch.setattr(_client, "_ASYNC_CLIENT", None)
    yield
    monkeypatch.setattr(_client, "_CONFIG", None)


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    """Install fake sync + async clients on the SDK's transport layer."""
    rec = _Recorder()
    transport = httpx.MockTransport(rec.handle)
    monkeypatch.setattr(
        _client,
        "_ensure_sync_client",
        lambda: httpx.Client(transport=transport),
    )
    monkeypatch.setattr(
        _client,
        "_ensure_async_client",
        lambda: httpx.AsyncClient(transport=transport),
    )
    return rec

"""Tests for the public ``init()`` / ``capture_exception()`` surface.

Uses the ``recorder`` fixture from conftest.py to intercept the SDK's
HTTP layer with httpx.MockTransport so no real network calls happen.
"""

from __future__ import annotations

import agent_on_call


def test_init_then_capture_exception_posts_bearer_auth_to_reports(recorder):
    agent_on_call.init(
        service="billing-api",
        framework="fastapi",
        ingest_key="aoc_srv_test_key_1234567890abcd",
        backend_url="https://example.test/",
        environment="staging",
        release="rel-1",
    )
    try:
        1 / 0
    except ZeroDivisionError as exc:
        agent_on_call.capture_exception(exc, context={"job_id": "j-42"})

    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["url"] == "https://example.test/api/v1/reports"
    assert call["method"] == "POST"
    assert call["headers"]["authorization"] == "Bearer aoc_srv_test_key_1234567890abcd"

    bundle = call["json"]
    assert bundle["crash"]["signal"] == "server_exception"
    assert bundle["session"]["appId"] == "billing-api"
    assert bundle["session"]["environment"] == "staging"
    assert bundle["session"]["runtime"]["framework"] == "fastapi"
    # Context is captured and redacted (the value here has no sensitive
    # markers, so it passes through verbatim).
    crash_meta = bundle["crash"]["metadata"]
    assert crash_meta["context"] == {"job_id": "j-42"}


def test_capture_exception_before_init_is_silent(recorder):
    # We haven't called init() — should not raise, should not POST.
    try:
        raise ValueError("nope")
    except ValueError as exc:
        agent_on_call.capture_exception(exc)
    assert recorder.calls == []


def test_capture_exception_redacts_bearer_tokens_in_context(recorder):
    agent_on_call.init(
        service="svc",
        ingest_key="aoc_srv_x",
        backend_url="http://localhost",
    )
    try:
        raise RuntimeError("boom")
    except RuntimeError as exc:
        agent_on_call.capture_exception(
            exc,
            context={"upstream_auth": "Bearer real.secret.token-xyz"},
        )
    bundle = recorder.calls[0]["json"]
    ctx = bundle["crash"]["metadata"]["context"]
    # "upstream_auth" matches the sensitive-key denylist -> whole value redacted.
    assert ctx == {"upstream_auth": "[redacted]"}

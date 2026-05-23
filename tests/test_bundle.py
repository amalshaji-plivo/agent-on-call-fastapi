"""Bundle builder shape tests.

We don't pin every field — just the contract the dashboard relies on:
session has appId/runtime/sdkVersion, request events use the
``server_request`` type, crash signals use ``server_exception``, and
exception frames are parsed into structured rows.
"""

from __future__ import annotations

from agent_on_call import _bundle


def _raise(make_exc):
    try:
        make_exc()
    except BaseException as exc:  # noqa: BLE001 — re-raised for the test
        return exc


def test_build_session_includes_runtime_and_framework() -> None:
    session = _bundle.build_session(
        service="billing-api",
        environment="staging",
        release="rel-1",
        route="/users/{id}",
        method="GET",
        request_path="/users/42",
        framework="fastapi",
    )
    assert session["appId"] == "billing-api"
    assert session["environment"] == "staging"
    assert session["release"] == "rel-1"
    assert session["route"] == "/users/{id}"
    assert session["sdkVersion"].endswith("-py")
    runtime = session["runtime"]
    assert runtime["language"] == "python"
    assert runtime["framework"] == "fastapi"
    assert "languageVersion" in runtime
    assert "platform" in runtime


def test_request_network_event_uses_server_request_type() -> None:
    event = _bundle.build_request_network_event(
        session_id="sess_x",
        method="post",
        request_path="/items",
        status=201,
        started_ms=1000,
        ended_ms=1050,
    )
    assert event["type"] == _bundle.SERVER_REQUEST_TYPE == "server_request"
    assert event["method"] == "POST"
    assert event["status"] == 201
    assert event["durationMs"] == 50


def test_exception_signal_has_frames_and_innermost_location() -> None:
    def inner():
        return 1 / 0

    def outer():
        return inner()

    exc = _raise(outer)
    assert exc is not None
    sig = _bundle.build_exception_signal(session_id="sess_x", exc=exc)

    assert sig["kind"] == _bundle.SERVER_EXCEPTION_KIND
    assert "ZeroDivisionError" in sig["reason"]
    meta = sig["metadata"]
    assert meta["exceptionType"] == "ZeroDivisionError"
    frames = meta["frames"]
    assert isinstance(frames, list) and len(frames) >= 2
    innermost = frames[-1]
    assert innermost["function"] == "inner"
    assert innermost["lineno"] > 0
    # Pinned at the innermost frame for top-level metadata too
    assert meta["function"] == "inner"
    # Raw traceback is preserved (truncated) for copy/paste.
    assert "ZeroDivisionError" in meta["traceback"]


def test_crash_bundle_carries_session_signal_and_request_event() -> None:
    session = _bundle.build_session(
        service="svc",
        environment="dev",
        release=None,
        route="/x",
        method="GET",
        request_path="/x",
    )
    request_event = _bundle.build_request_network_event(
        session_id=session["id"],
        method="GET",
        request_path="/x",
        status=500,
        started_ms=1,
        ended_ms=2,
    )
    exc = _raise(lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    bundle = _bundle.build_crash_bundle(
        session=session,
        exc=exc,
        request_event=request_event,
        route="/x",
    )
    assert bundle["session"] is session
    assert bundle["replay"] == {"chunks": []}
    assert bundle["signals"][0]["kind"] == "server_exception"
    assert bundle["network"][0]["type"] == "server_request"
    assert bundle["crash"]["signal"] == "server_exception"
    assert bundle["userReviewed"] is False


def test_session_end_bundle_builder_still_emits_expected_shape() -> None:
    """The middleware no longer emits session-end on clean responses, but
    the builder stays public for backend tests / future use (e.g. an
    opt-in sampling mode)."""
    session = _bundle.build_session(
        service="svc",
        environment="dev",
        release=None,
        route=None,
        method="GET",
        request_path="/",
    )
    end = _bundle.build_session_end_bundle(session=session, request_event=None)
    assert end["reason"] == "stop"
    assert end["signals"] == []
    assert end["network"] == []

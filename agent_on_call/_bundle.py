"""Builders that compose a Python runtime's view of a request into the
``CrashBundle`` / ``SessionEndBundle`` shapes the backend already consumes.

Server-side fields that don't apply (rrweb chunks, browser UA, OS) are
filled with empty/synthetic values rather than omitted, because the
dashboard's TypeScript types still mark several of them as required. The
dashboard then renders a ``server`` source pill based on the
``runtime`` field, which only the Python SDK emits.
"""

from __future__ import annotations

import platform
import traceback
import uuid
from datetime import datetime, timezone
from typing import Any

from ._redaction import redact_string, to_redacted_json_safe
from ._types import (
    ConsoleEvent,
    CrashBundle,
    CrashSignal,
    NetworkEvent,
    SessionEndBundle,
    SessionMetadata,
)

SDK_VERSION = "0.1.0-py"
REDACTION_POLICY_VERSION = "1.0"
EXTENSION_VERSION = "n/a-server"
SERVER_REQUEST_TYPE = "server_request"  # extension to NetworkEvent.type union
SERVER_EXCEPTION_KIND = "server_exception"  # extension to CrashSignalKind union


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _runtime_block(framework: str | None) -> dict[str, Any]:
    block: dict[str, Any] = {
        "language": "python",
        "languageVersion": platform.python_version(),
        "platform": f"{platform.system()} {platform.release()}".strip(),
        "implementation": platform.python_implementation(),
        "sdkVersion": SDK_VERSION,
    }
    if framework:
        block["framework"] = framework
    return block


def build_session(
    *,
    service: str,
    environment: str,
    release: str | None,
    route: str | None,
    method: str,
    request_path: str,
    framework: str | None = None,
    started_at: str | None = None,
    user_hash: str | None = None,
    tenant_hash: str | None = None,
) -> SessionMetadata:
    started = started_at or _now_iso()
    # Synthetic url/origin: the backend's token-auth ingest path doesn't
    # enforce them, but `url`/`origin` are non-optional on the wire type.
    synthetic_origin = "server://local"
    synthetic_url = f"{synthetic_origin}{request_path}"
    metadata: SessionMetadata = {
        "id": f"sess_{uuid.uuid4().hex}",
        "appId": service,
        "environment": environment,
        "url": synthetic_url,
        "origin": synthetic_origin,
        "browser": f"Python/{platform.python_version()}",
        "os": f"{platform.system()} {platform.release()}".strip() or "unknown",
        "extensionVersion": EXTENSION_VERSION,
        "sdkVersion": SDK_VERSION,
        "startedAt": started,
        "lastSeenAt": started,
        "redactionPolicyVersion": REDACTION_POLICY_VERSION,
        "runtime": _runtime_block(framework),
    }
    if release:
        metadata["release"] = release
    if route:
        metadata["route"] = route
    if user_hash:
        metadata["userHash"] = user_hash
    if tenant_hash:
        metadata["tenantHash"] = tenant_hash
    return metadata


def build_request_network_event(
    *,
    session_id: str,
    method: str,
    request_path: str,
    status: int | None,
    started_ms: int,
    ended_ms: int | None,
    correlation_ids: dict[str, str] | None = None,
    failure_reason: str | None = None,
) -> NetworkEvent:
    event: NetworkEvent = {
        "id": f"net_{uuid.uuid4().hex}",
        "sessionId": session_id,
        "method": method.upper(),
        "urlPath": request_path,
        "origin": "server://local",
        "queryKeys": [],
        "type": SERVER_REQUEST_TYPE,
        "startTime": started_ms,
        "correlationIds": correlation_ids or {},
        "createdAt": _now_iso(),
    }
    if status is not None:
        event["status"] = status
    if ended_ms is not None:
        event["endTime"] = ended_ms
        event["durationMs"] = max(0, ended_ms - started_ms)
    if failure_reason:
        event["failureReason"] = redact_string(failure_reason)
    return event


def _walk_frames(exc: BaseException) -> list[dict[str, Any]]:
    """Walk an exception's __traceback__ into a list of structured frames.

    Returned outer→inner (matches Python's natural traceback order). Each
    frame includes file/function/lineno plus, if we can read it, the
    single source line at the failing position — handy for a dashboard
    stack-trace renderer that doesn't have access to the source repo.
    """
    frames: list[dict[str, Any]] = []
    tb = exc.__traceback__
    while tb is not None:
        code = tb.tb_frame.f_code
        frame_info: dict[str, Any] = {
            "file": code.co_filename,
            "function": code.co_name,
            "lineno": tb.tb_lineno,
        }
        try:
            import linecache

            line = linecache.getline(code.co_filename, tb.tb_lineno).strip()
            if line:
                frame_info["sourceLine"] = redact_string(line, max_length=200)
        except Exception:  # noqa: BLE001 — source read is strictly best-effort
            pass
        frames.append(frame_info)
        tb = tb.tb_next
    return frames


def build_exception_signal(
    *,
    session_id: str,
    exc: BaseException,
    extra_context: dict[str, Any] | None = None,
) -> CrashSignal:
    tb_lines = traceback.format_exception(type(exc), exc, exc.__traceback__)
    frames = _walk_frames(exc)
    metadata: dict[str, Any] = {
        "exceptionType": type(exc).__name__,
        "exceptionModule": type(exc).__module__,
        "frames": frames,
    }
    if frames:
        innermost = frames[-1]
        metadata["function"] = innermost.get("function")
        metadata["file"] = innermost.get("file")
        metadata["lineno"] = innermost.get("lineno")
    if extra_context:
        metadata["context"] = to_redacted_json_safe(extra_context)
    metadata["traceback"] = redact_string("".join(tb_lines), max_length=4000)

    return {
        "id": f"sig_{uuid.uuid4().hex}",
        "sessionId": session_id,
        "kind": SERVER_EXCEPTION_KIND,
        "reason": f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__,
        "confidence": 1.0,
        "timestamp": _now_ms(),
        "metadata": metadata,
        "createdAt": _now_iso(),
    }


def build_crash_bundle(
    *,
    session: SessionMetadata,
    exc: BaseException,
    request_event: NetworkEvent | None,
    route: str | None,
    extra_context: dict[str, Any] | None = None,
    console_events: list[ConsoleEvent] | None = None,
) -> CrashBundle:
    session_id = session["id"]
    signal = build_exception_signal(
        session_id=session_id,
        exc=exc,
        extra_context=extra_context,
    )
    crash_header = {
        "reason": signal["reason"],
        "signal": SERVER_EXCEPTION_KIND,
        "occurredAt": _now_iso(),
    }
    if route:
        crash_header["route"] = route
    crash_header["metadata"] = signal["metadata"]

    return {
        "session": session,
        "replay": {"chunks": []},
        "console": console_events or [],
        "network": [request_event] if request_event else [],
        "signals": [signal],
        "crash": crash_header,
        "userReviewed": False,
    }


def build_session_end_bundle(
    *,
    session: SessionMetadata,
    request_event: NetworkEvent | None,
    console_events: list[ConsoleEvent] | None = None,
) -> SessionEndBundle:
    return {
        "session": session,
        "replay": {"chunks": []},
        "console": console_events or [],
        "network": [request_event] if request_event else [],
        "signals": [],
        "endedAt": _now_iso(),
        # The browser SDK's reason union doesn't include a server-side
        # value yet; "stop" is the closest neutral semantic ("the SDK was
        # asked to end the session"). When the backend widens the union,
        # the SDK can switch to "request_finished" without other changes.
        "reason": "stop",
    }

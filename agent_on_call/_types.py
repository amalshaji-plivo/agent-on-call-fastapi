"""TypedDicts mirroring the backend wire shapes in ``src/common/types.ts``.

These are intentionally narrow — only the fields the SDK actually emits.
Optional fields the browser SDK fills (tabId, featureFlags, queryKeys, …)
are kept optional so a server-side caller can omit them.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict


class SessionMetadata(TypedDict, total=False):
    id: str
    appId: str
    environment: str
    release: str
    url: str
    origin: str
    route: str
    userHash: str
    tenantHash: str
    featureFlags: dict[str, Any]
    browser: str
    os: str
    extensionVersion: str
    sdkVersion: str
    startedAt: str
    lastSeenAt: str
    redactionPolicyVersion: str
    # Server-only extension. The backend dashboard treats this as a hint that
    # the bundle came from a non-browser runtime; replay-tab fallbacks key
    # on it.
    runtime: dict[str, Any]


class ReplayChunk(TypedDict):
    id: str
    sessionId: str
    sequence: int
    events: list[Any]
    eventCount: int
    fromTs: int
    toTs: int
    createdAt: str


class ConsoleEvent(TypedDict, total=False):
    id: str
    sessionId: str
    level: Literal["debug", "info", "log", "warn", "error"]
    message: str
    args: list[Any]
    stack: str
    source: str
    timestamp: int
    createdAt: str


class NetworkEvent(TypedDict, total=False):
    id: str
    sessionId: str
    method: str
    urlPath: str
    origin: str
    queryKeys: list[str]
    status: int
    type: str  # "fetch" | "xhr" | "navigation" | "resource" | "server_request"
    startTime: int
    endTime: int
    durationMs: int
    failureReason: str
    correlationIds: dict[str, str]
    createdAt: str


class CrashSignal(TypedDict, total=False):
    id: str
    sessionId: str
    kind: str  # CrashSignalKind on the backend; "server_exception" once we ship
    reason: str
    confidence: float
    timestamp: int
    metadata: dict[str, Any]
    createdAt: str


class CrashHeader(TypedDict, total=False):
    reason: str
    signal: str
    occurredAt: str
    route: str
    metadata: dict[str, Any]


class CrashBundle(TypedDict, total=False):
    session: SessionMetadata
    replay: dict[str, list[ReplayChunk]]
    console: list[ConsoleEvent]
    network: list[NetworkEvent]
    signals: list[CrashSignal]
    crash: CrashHeader
    userReviewed: bool


class SessionEndBundle(TypedDict, total=False):
    session: SessionMetadata
    replay: dict[str, list[ReplayChunk]]
    console: list[ConsoleEvent]
    network: list[NetworkEvent]
    signals: list[CrashSignal]
    endedAt: str
    reason: str  # "visibility_hidden" | "pagehide" | "stop" | "max_session"

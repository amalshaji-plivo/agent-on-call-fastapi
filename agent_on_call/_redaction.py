"""Redaction utilities — Python port of ``src/common/redaction.ts``.

The backend re-applies the same rules on every inbound bundle (server is the
source of truth), so this module's job is only to keep secrets out of the
payload before it leaves the host process — useful for debugging, for
operator trust, and as a defence in depth.
"""

from __future__ import annotations

import re
from typing import Any

SENSITIVE_KEY_PATTERN = re.compile(
    r"authorization|cookie|token|secret|password|passwd|api[_-]?key|session|credential|auth",
    re.IGNORECASE,
)
BEARER_PATTERN = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
TOKEN_LIKE_PATTERN = re.compile(r"\b(?:sk|pk|rk|MA|auth|token)[_-]?[A-Za-z0-9]{16,}\b")

_DEFAULT_MAX_STRING = 2000
_DEFAULT_MAX_ARRAY = 20
_DEFAULT_MAX_DEPTH = 4


def redact_string(value: str, max_length: int = _DEFAULT_MAX_STRING) -> str:
    """Scrub obvious bearer tokens and token-shaped secrets, then truncate."""
    redacted = BEARER_PATTERN.sub("Bearer [redacted]", value)
    redacted = TOKEN_LIKE_PATTERN.sub("[redacted]", redacted)
    if len(redacted) > max_length:
        return f"{redacted[:max_length]}...[truncated]"
    return redacted


def to_redacted_json_safe(
    value: Any,
    *,
    max_string_length: int = _DEFAULT_MAX_STRING,
    max_array_length: int = _DEFAULT_MAX_ARRAY,
    max_depth: int = _DEFAULT_MAX_DEPTH,
) -> Any:
    """Walk a Python value into JSON-safe form, redacting sensitive fields.

    Mirrors ``toRedactedJSONSafe`` from ``src/common/redaction.ts``:
    sensitive *keys* (anywhere in the tree) are dropped entirely; string
    values are scrubbed of bearer/token-shaped substrings; recursion is
    bounded by depth, array length, and string length.
    """
    seen: set[int] = set()

    def walk(node: Any, depth: int, key: str | None = None) -> Any:
        if key is not None and SENSITIVE_KEY_PATTERN.search(key):
            return "[redacted]"
        if node is None:
            return None
        if isinstance(node, str):
            return redact_string(node, max_string_length)
        if isinstance(node, bool):
            return node
        if isinstance(node, (int, float)):
            return node
        if isinstance(node, BaseException):
            return {
                "name": type(node).__name__,
                "message": redact_string(str(node), max_string_length),
            }
        if depth >= max_depth:
            return "[max-depth]"
        node_id = id(node)
        if node_id in seen:
            return "[circular]"
        if isinstance(node, dict):
            seen.add(node_id)
            return {
                str(k): walk(v, depth + 1, str(k))
                for k, v in list(node.items())
            }
        if isinstance(node, (list, tuple, set, frozenset)):
            seen.add(node_id)
            items = list(node)[:max_array_length]
            return [walk(item, depth + 1) for item in items]
        if isinstance(node, bytes):
            return redact_string(node.decode("utf-8", errors="replace"), max_string_length)
        return str(node)

    return walk(value, 0)

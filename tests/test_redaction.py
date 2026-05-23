"""Redaction behaviour — mirrors the rules in ``src/common/redaction.ts``.

Each test pins one of: the key denylist, the bearer scrubber, the
token-shape scrubber, the depth cap, the array cap, the string truncation.
"""

from __future__ import annotations

from agent_on_call._redaction import redact_string, to_redacted_json_safe


class TestRedactString:
    def test_bearer_token_in_a_string_is_scrubbed(self) -> None:
        out = redact_string("Authorization: Bearer abc.def-123_XYZ=")
        assert out == "Authorization: Bearer [redacted]"

    def test_token_shaped_secret_is_scrubbed(self) -> None:
        # Stripe-style key: ``sk`` + optional ``_`` + 16+ alnum (the
        # backend regex doesn't allow underscores inside the tail).
        out = redact_string("key=sk_abcdefghijklmnop1234567890")
        assert "[redacted]" in out
        assert "abcdefghijklmnop1234567890" not in out

    def test_short_strings_pass_through(self) -> None:
        assert redact_string("hello world") == "hello world"

    def test_long_strings_are_truncated_with_marker(self) -> None:
        long = "x" * 3000
        out = redact_string(long, max_length=100)
        assert out.endswith("...[truncated]")
        assert len(out) <= 100 + len("...[truncated]")


class TestToRedactedJsonSafe:
    def test_sensitive_keys_are_dropped(self) -> None:
        out = to_redacted_json_safe(
            {
                "user": "alice",
                "authorization": "Bearer xxx",
                "cookie": "sess=1",
                "nested": {"api_key": "deadbeef" * 4, "ok": True},
            }
        )
        assert out == {
            "user": "alice",
            "authorization": "[redacted]",
            "cookie": "[redacted]",
            "nested": {"api_key": "[redacted]", "ok": True},
        }

    def test_arrays_are_capped(self) -> None:
        out = to_redacted_json_safe(list(range(100)), max_array_length=5)
        assert out == [0, 1, 2, 3, 4]

    def test_depth_is_capped(self) -> None:
        nested: dict = {"d": 0}
        cur = nested
        for i in range(1, 10):
            cur["next"] = {"d": i}
            cur = cur["next"]
        out = to_redacted_json_safe(nested, max_depth=3)
        # Walk down 3 levels: at the 4th, we hit "[max-depth]".
        first = out["next"]["next"]["next"]
        assert first == "[max-depth]"

    def test_exceptions_become_name_and_message(self) -> None:
        try:
            raise ValueError("bad input")
        except ValueError as exc:
            out = to_redacted_json_safe(exc)
        assert out == {"name": "ValueError", "message": "bad input"}

    def test_circular_dict_is_marked_not_infinite(self) -> None:
        a: dict = {"name": "a"}
        a["self"] = a
        out = to_redacted_json_safe(a)
        # Either the second reference is marked circular, or it's dropped
        # by max-depth. Both are fine — we just must not recurse forever.
        assert isinstance(out, dict)

    def test_bytes_are_decoded_and_scrubbed(self) -> None:
        out = to_redacted_json_safe(b"Bearer xyz.abc-123")
        assert out == "Bearer [redacted]"

"""Tests for Phase C — conversation tail compression.

Covers:
  - keep_recent=0 disables compression (no-op).
  - When messages contain ≤ keep_recent tool_result blocks, no-op.
  - When messages contain > keep_recent, the OLDER tool_results get
    truncated; the LAST keep_recent stay intact.
  - String-form and list-of-blocks tool_result content are both handled.
  - Idempotent: re-running compression on already-truncated messages
    doesn't double-truncate.
  - Tool_use blocks (assistant turns) are never touched.
  - The marker text is appended so the LA can see the truncation flag.
  - Total chars-saved counter is accurate.
"""
from __future__ import annotations

from app.integrations.openai_llm import _compress_old_tool_results


def _user_with_tool_result(tool_use_id: str, content: str) -> dict:
    return {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": tool_use_id, "content": content}
        ],
    }


def _assistant_with_tool_use(name: str, inp: dict) -> dict:
    return {
        "role": "assistant",
        "content": [
            {"type": "tool_use", "id": "abc", "name": name, "input": inp}
        ],
    }


def _big_content(n_chars: int = 2000) -> str:
    return "X" * n_chars


def test_keep_recent_zero_disables_compression():
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "init"}]},
        _user_with_tool_result("a", _big_content()),
        _user_with_tool_result("b", _big_content()),
    ]
    saved = _compress_old_tool_results(messages, keep_recent=0, keep_chars=800)
    assert saved == 0
    # Both messages still carry full content
    for m in messages[1:]:
        assert len(m["content"][0]["content"]) == 2000


def test_when_few_messages_no_compression():
    """Only 2 tool_results in messages, keep_recent=3 → no-op."""
    messages = [
        _user_with_tool_result("a", _big_content()),
        _user_with_tool_result("b", _big_content()),
    ]
    saved = _compress_old_tool_results(messages, keep_recent=3, keep_chars=800)
    assert saved == 0


def test_compresses_only_old_tool_results():
    """5 tool_results, keep_recent=2 → first 3 compressed, last 2 intact."""
    messages = [
        _user_with_tool_result("t1", _big_content()),  # OLD
        _user_with_tool_result("t2", _big_content()),  # OLD
        _user_with_tool_result("t3", _big_content()),  # OLD
        _user_with_tool_result("t4", _big_content()),  # KEEP
        _user_with_tool_result("t5", _big_content()),  # KEEP
    ]
    saved = _compress_old_tool_results(messages, keep_recent=2, keep_chars=800)
    # Each old block: 2000 → 800 + " [...truncated for context economy]" (35 chars)
    # = 835 chars; 1165 saved × 3 = 3495 saved
    assert saved == 3 * (2000 - (800 + 1 + len("[...truncated for context economy]")))
    # First 3 truncated
    for i in (0, 1, 2):
        c = messages[i]["content"][0]["content"]
        assert len(c) < 1000
        assert "[...truncated for context economy]" in c
    # Last 2 untouched
    for i in (3, 4):
        c = messages[i]["content"][0]["content"]
        assert len(c) == 2000
        assert "[...truncated for context economy]" not in c


def test_compression_is_idempotent():
    """Running compression twice doesn't double-truncate."""
    messages = [
        _user_with_tool_result("t1", _big_content()),
        _user_with_tool_result("t2", _big_content()),
        _user_with_tool_result("t3", _big_content()),
    ]
    saved1 = _compress_old_tool_results(messages, keep_recent=1, keep_chars=800)
    assert saved1 > 0
    # Snapshot the truncated form
    snapshot = [m["content"][0]["content"] for m in messages]
    saved2 = _compress_old_tool_results(messages, keep_recent=1, keep_chars=800)
    assert saved2 == 0  # no further bytes to remove
    after = [m["content"][0]["content"] for m in messages]
    assert snapshot == after  # bytes unchanged


def test_handles_list_content_form():
    """Anthropic SDK accepts list-of-blocks form for tool_result.content."""
    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "t1",
                    "content": [
                        {"type": "text", "text": _big_content()},
                    ],
                }
            ],
        },
        # Two recent results to keep
        _user_with_tool_result("t2", "small"),
        _user_with_tool_result("t3", "small"),
    ]
    saved = _compress_old_tool_results(messages, keep_recent=2, keep_chars=800)
    assert saved > 0
    truncated_inner = messages[0]["content"][0]["content"][0]["text"]
    assert "[...truncated for context economy]" in truncated_inner
    assert len(truncated_inner) < 1000


def test_assistant_tool_use_blocks_untouched():
    """tool_use blocks (assistant role) are never touched."""
    big_input = {"text": _big_content()}
    messages = [
        _assistant_with_tool_use("run_custom_dcf", big_input),
        _user_with_tool_result("t1", _big_content()),
        _user_with_tool_result("t2", "small"),
    ]
    _compress_old_tool_results(messages, keep_recent=1, keep_chars=800)
    # Assistant turn intact
    assert messages[0]["content"][0]["input"]["text"] == _big_content()


def test_marker_appears_in_truncated_content():
    messages = [
        _user_with_tool_result("t1", _big_content()),
        _user_with_tool_result("t2", "small"),
    ]
    _compress_old_tool_results(messages, keep_recent=1, keep_chars=800)
    assert "[...truncated for context economy]" in messages[0]["content"][0]["content"]


def test_short_content_not_truncated():
    """Tool_results already smaller than keep_chars stay intact."""
    short = "small result"
    messages = [
        _user_with_tool_result("t1", short),
        _user_with_tool_result("t2", _big_content()),
        _user_with_tool_result("t3", _big_content()),
    ]
    saved = _compress_old_tool_results(messages, keep_recent=2, keep_chars=800)
    # t1 is short → no compression even though it's "old"
    assert messages[0]["content"][0]["content"] == short
    # t2 and t3 are the most-recent two → also untouched
    for i in (1, 2):
        assert "[...truncated" not in messages[i]["content"][0]["content"]
    assert saved == 0


def test_keep_chars_clamped_to_minimum():
    """keep_chars < 200 is clamped to 200 to avoid degenerate truncation."""
    messages = [
        _user_with_tool_result("t1", _big_content()),
        _user_with_tool_result("t2", _big_content()),
    ]
    _compress_old_tool_results(messages, keep_recent=1, keep_chars=50)
    truncated = messages[0]["content"][0]["content"]
    # First 200 + " " + marker (35 chars) = 236 chars total
    assert len(truncated) == 200 + 1 + len("[...truncated for context economy]")

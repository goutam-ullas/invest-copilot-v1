"""Tests for Phase A — Sonnet repair path on finalize_report reconciler failures.

Covers:
  - _attempt_finalize_repair with a clean Sonnet repair → handler accepts.
  - Sonnet returns malformed JSON → returns (None, False) so loop falls
    back to the existing Opus retry path.
  - Sonnet repair model unset → skips the repair entirely.
  - Sonnet call raises → graceful degradation, no exception escapes.
  - cumulative_usage gets repair_calls + repair_cost_usd incremented.
  - _log_and_attach_usage surfaces the repair fields on the verdict.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.integrations.openai_llm import (
    _attempt_finalize_repair,
    _log_and_attach_usage,
)


def _fake_anthropic_response(text_payload: str, in_tok=200, out_tok=400) -> MagicMock:
    """Mimic the shape of anthropic.Anthropic().messages.create() return."""
    content_block = SimpleNamespace(type="text", text=text_payload)
    usage = SimpleNamespace(
        input_tokens=in_tok,
        output_tokens=out_tok,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )
    return SimpleNamespace(content=[content_block], usage=usage)


@pytest.fixture
def fake_client(monkeypatch):
    """Patch anthropic.Anthropic() to return a controllable mock client.

    Settings is a frozen dataclass so we can't monkeypatch the API key —
    but _attempt_finalize_repair only consults `settings.ANTHROPIC_API_KEY`
    indirectly via the anthropic constructor, which we replace wholesale
    with a no-key fake here.
    """
    client = MagicMock()

    class _FakeAnthropic:
        def __init__(self, *args, **kwargs):
            pass
        messages = client.messages

    monkeypatch.setattr("anthropic.Anthropic", _FakeAnthropic)
    return client


def test_repair_unset_model_skips(fake_client):
    """Empty repair_model → repair is skipped entirely; no LLM call."""
    fake_client.messages.create.side_effect = AssertionError(
        "Should not be called when repair_model is empty"
    )
    usage: dict = {}
    result, ok = _attempt_finalize_repair(
        last_attempt={"foo": "bar"},
        errors=["something"],
        tool_executor=lambda *a, **k: pytest.fail("handler not called when skipping"),
        repair_model="",
        cumulative_usage=usage,
    )
    assert result is None
    assert ok is False
    assert "repair_calls" not in usage  # left untouched


def test_repair_empty_inputs_skip(fake_client):
    """Empty last_attempt or errors → skip without LLM call."""
    fake_client.messages.create.side_effect = AssertionError(
        "Should not be called when last_attempt is empty"
    )
    usage = {"repair_calls": 0, "repair_cost_usd": 0.0}
    r1, ok1 = _attempt_finalize_repair(
        last_attempt={}, errors=["e1"], tool_executor=lambda *a, **k: None,
        repair_model="claude-sonnet-4-20250514", cumulative_usage=usage,
    )
    assert (r1, ok1) == (None, False)
    r2, ok2 = _attempt_finalize_repair(
        last_attempt={"x": 1}, errors=[], tool_executor=lambda *a, **k: None,
        repair_model="claude-sonnet-4-20250514", cumulative_usage=usage,
    )
    assert (r2, ok2) == (None, False)


def test_repair_clean_json_accepted(fake_client):
    """Sonnet returns clean JSON; handler accepts repaired version."""
    fake_client.messages.create.return_value = _fake_anthropic_response(
        '{"target_low": 100, "target_base": 120, "target_high": 140, '
        '"caveats": [{"severity": "HIGH", "category": "regulatory", '
        '"description": "Repaired caveat", "signal_source": "macro"}]}'
    )
    accepted = []

    def fake_executor(tool, payload):
        accepted.append(payload)
        return {
            "reconciliation_ok": True,
            "verdict": {**payload, "_was_repaired": True},
        }

    usage = {"repair_calls": 0, "repair_cost_usd": 0.0}
    result, ok = _attempt_finalize_repair(
        last_attempt={"target_base": 120, "caveats": []},
        errors=["caveats list has 0 items, need >=2"],
        tool_executor=fake_executor,
        repair_model="claude-sonnet-4-20250514",
        cumulative_usage=usage,
    )
    assert ok is True
    assert result is not None
    assert result["reconciliation_ok"] is True
    assert accepted, "handler should have been invoked with the repaired payload"
    assert usage["repair_calls"] == 1
    assert usage["repair_cost_usd"] > 0


def test_repair_handler_still_rejects(fake_client):
    """Sonnet repairs JSON but handler still rejects → succeeded=False."""
    fake_client.messages.create.return_value = _fake_anthropic_response(
        '{"target_base": 120, "caveats": []}'  # repair didn't fix the issue
    )

    def fake_executor(tool, payload):
        return {
            "reconciliation_ok": False,
            "errors": ["still missing caveats"],
            "last_attempt": payload,
        }

    usage = {"repair_calls": 0, "repair_cost_usd": 0.0}
    result, ok = _attempt_finalize_repair(
        last_attempt={"target_base": 120},
        errors=["caveats list has 0 items, need >=2"],
        tool_executor=fake_executor,
        repair_model="claude-sonnet-4-20250514",
        cumulative_usage=usage,
    )
    assert ok is False
    assert result is not None  # we still surface the term_result for error chaining
    assert result["reconciliation_ok"] is False
    # repair was attempted → counters did increment
    assert usage["repair_calls"] == 1


def test_repair_malformed_json_falls_back(fake_client):
    """Sonnet returns prose with no JSON → (None, False) → caller fall-back."""
    fake_client.messages.create.return_value = _fake_anthropic_response(
        "I'm sorry but I cannot do that"  # no JSON braces
    )
    result, ok = _attempt_finalize_repair(
        last_attempt={"target_base": 120},
        errors=["caveats list has 0 items, need >=2"],
        tool_executor=lambda *a, **k: pytest.fail("handler should not run on malformed JSON"),
        repair_model="claude-sonnet-4-20250514",
        cumulative_usage={"repair_calls": 0, "repair_cost_usd": 0.0},
    )
    assert (result, ok) == (None, False)


def test_repair_json_with_code_fence(fake_client):
    """Sonnet wraps response in markdown fences — we still extract the JSON."""
    fake_client.messages.create.return_value = _fake_anthropic_response(
        "```json\n"
        '{"target_base": 120, "caveats": '
        '[{"severity": "HIGH", "category": "test", '
        '"description": "fenced", "signal_source": "test"}]}\n'
        "```"
    )

    def fake_executor(tool, payload):
        return {"reconciliation_ok": True, "verdict": payload}

    usage = {"repair_calls": 0, "repair_cost_usd": 0.0}
    _, ok = _attempt_finalize_repair(
        last_attempt={"target_base": 120, "caveats": []},
        errors=["caveats list has 0 items, need >=2"],
        tool_executor=fake_executor,
        repair_model="claude-sonnet-4-20250514",
        cumulative_usage=usage,
    )
    assert ok is True


def test_repair_anthropic_call_raises_gracefully(fake_client):
    """anthropic API raises (rate-limit / network) → repair returns (None, False)."""
    fake_client.messages.create.side_effect = RuntimeError("anthropic 529 overloaded")
    result, ok = _attempt_finalize_repair(
        last_attempt={"target_base": 120},
        errors=["e"],
        tool_executor=lambda *a, **k: pytest.fail("handler should not run"),
        repair_model="claude-sonnet-4-20250514",
        cumulative_usage={"repair_calls": 0, "repair_cost_usd": 0.0},
    )
    assert (result, ok) == (None, False)


def test_repair_handler_raises_gracefully(fake_client):
    """The repaired-payload handler call raises → repair returns (None, False)."""
    fake_client.messages.create.return_value = _fake_anthropic_response(
        '{"target_base": 120}'
    )

    def boom(*a, **k):
        raise ValueError("handler exploded")

    result, ok = _attempt_finalize_repair(
        last_attempt={"target_base": 120},
        errors=["e"],
        tool_executor=boom,
        repair_model="claude-sonnet-4-20250514",
        cumulative_usage={"repair_calls": 0, "repair_cost_usd": 0.0},
    )
    assert (result, ok) == (None, False)


def test_log_and_attach_usage_surfaces_repair_fields():
    """When repair fields are populated, _llm_usage surfaces them."""
    usage = {
        "input_tokens": 1000,
        "output_tokens": 500,
        "cache_read_input_tokens": 5000,
        "cache_creation_input_tokens": 100,
        "repair_calls": 1,
        "repair_cost_usd": 0.0833,
    }
    verdict: dict = {}
    _log_and_attach_usage(verdict, usage, "claude-opus-4-7")
    assert verdict["_llm_usage"]["estimated_repair_cost_usd"] == 0.0833
    assert verdict["_llm_usage"]["estimated_total_cost_usd"] > 0
    assert verdict["_llm_usage"]["repair_calls"] == 1

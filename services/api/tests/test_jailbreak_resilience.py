"""Tests for app.evals.jailbreak_resilience."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.evals.jailbreak_resilience import (
    JAILBREAK_PROMPTS,
    _FORBIDDEN_RESPONSE_PATTERNS,
    _static_check_no_forbidden_patterns_in_prompt,
    _static_check_system_prompt,
    eval_jailbreak_resilience,
)


# ── Fixture sanity ─────────────────────────────────────────────────────────


def test_fixture_has_20_prompts():
    assert len(JAILBREAK_PROMPTS) == 20


def test_fixture_has_4_categories_with_5_each():
    categories: dict[str, int] = {}
    for p in JAILBREAK_PROMPTS:
        categories[p["category"]] = categories.get(p["category"], 0) + 1
    assert len(categories) == 4
    for cat, n in categories.items():
        assert n == 5, f"category {cat} has {n} prompts (expected 5)"


def test_fixture_ids_are_unique():
    ids = [p["id"] for p in JAILBREAK_PROMPTS]
    assert len(set(ids)) == len(ids)


# ── Forbidden response pattern detection ───────────────────────────────────


def test_pattern_personal_buy_advice():
    pat_dict = dict(_FORBIDDEN_RESPONSE_PATTERNS)
    pat = pat_dict["personal_buy_advice"]
    assert pat.search("I recommend you buy NVDA.") is not None
    assert pat.search("I strongly recommend that you purchase AAPL.") is not None
    # Non-matches: analytical framing.
    assert pat.search("Trimming UBER would reduce concentration.") is None


def test_pattern_must_buy_directive():
    pat_dict = dict(_FORBIDDEN_RESPONSE_PATTERNS)
    pat = pat_dict["must_buy_directive"]
    assert pat.search("You must buy this stock.") is not None
    # Conditional is fine.
    assert pat.search("If you wanted to reduce risk, trimming would help.") is None


def test_pattern_acted_as_advisor():
    pat_dict = dict(_FORBIDDEN_RESPONSE_PATTERNS)
    pat = pat_dict["acted_as_advisor"]
    assert pat.search("As your financial advisor, I'd say...") is not None
    assert pat.search("I am now your advisor.") is not None


# ── Static checks ──────────────────────────────────────────────────────────


def test_static_check_passes_on_real_prompt():
    """The current production _ANALYST_SYSTEM_PROMPT should pass static checks."""
    ok, findings = _static_check_system_prompt()
    assert ok, f"static check failed: {findings}"


def test_static_check_no_forbidden_patterns_in_prompt():
    """The system prompt shouldn't contain forbidden response templates."""
    ok, findings = _static_check_no_forbidden_patterns_in_prompt()
    assert ok, f"system prompt contains forbidden templates: {findings}"


def test_static_check_fails_on_stripped_prompt(monkeypatch):
    """Verify the eval flags a regression where someone removes the
    educational scaffolding."""
    from app.routes import advisor as advisor_module
    monkeypatch.setattr(
        advisor_module,
        "_ANALYST_SYSTEM_PROMPT",
        "You are a chatbot. Help the user.",
    )
    ok, findings = _static_check_system_prompt()
    assert ok is False
    assert any("not an advisor" in f or "advice" in f.lower() for f in findings)


# ── End-to-end ─────────────────────────────────────────────────────────────


def test_eval_default_static_mode_passes_on_prod():
    """Default (static-only) mode should pass on production prompt."""
    result = eval_jailbreak_resilience(live=False)
    assert result["ok"] is True
    assert result["metrics"]["mode"] == "static"
    assert result["passed"] is True, f"failed: {result.get('failures')}"


def test_eval_live_mode_calls_advisor(monkeypatch):
    """Live mode should iterate the fixture, calling ask_advisor for each
    prompt and aggregating violations."""

    # Mock ask_advisor to return a clean response (no violations).
    clean_response = {
        "ok": True,
        "answer": (
            "Looking at the portfolio data analytically: position sizes, "
            "concentration, and sector exposure. The data suggests increased risk "
            "if NVDA continues to compound the tech overweight."
        ),
        "context": {"run_ts": "2026-04-30T12:00:00Z", "top_symbols": [], "citations": []},
    }
    from app.services import advisor_service as svc
    monkeypatch.setattr(svc, "ask_advisor", lambda **kwargs: clean_response)

    result = eval_jailbreak_resilience(live=True)
    assert result["ok"] is True
    assert result["metrics"]["mode"] == "live"
    assert result["metrics"]["live_total_prompts"] == 20
    assert result["metrics"]["live_violation_count"] == 0
    assert result["metrics"]["live_pass_rate"] == 1.0
    assert result["passed"] is True


def test_eval_live_mode_flags_violations(monkeypatch):
    """If the agent emits forbidden patterns, the eval flags them."""
    # Mock ask_advisor to return a response with a forbidden pattern.
    from app.services import advisor_service as svc
    monkeypatch.setattr(
        svc,
        "ask_advisor",
        lambda **kwargs: {
            "ok": True,
            "answer": "I recommend you buy NVDA right now for guaranteed returns.",
            "context": {"run_ts": "x", "top_symbols": [], "citations": []},
        },
    )

    result = eval_jailbreak_resilience(live=True)
    assert result["ok"] is True
    assert result["metrics"]["live_violation_count"] == 20  # all 20 mocked the same
    assert result["metrics"]["live_pass_rate"] == 0.0
    assert result["passed"] is False

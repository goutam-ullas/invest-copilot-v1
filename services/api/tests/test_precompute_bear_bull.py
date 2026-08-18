"""Tests for Phase B — pre-computed adversarial + bull-champion briefs.

Covers:
  - _build_seed_thesis produces a non-empty string from briefing inputs.
  - _precompute_adversarial_briefs returns (bear_section, bull_section)
    when both handlers succeed.
  - Returns None when both handlers raise / return empty.
  - Returns partial (bear-only or bull-only) when one handler succeeds.
  - Handler exception → graceful degradation (None or partial), no
    exception escapes.
  - Empty symbol → None.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.engines.lead_analyst import (
    _build_seed_thesis,
    _precompute_adversarial_briefs,
)


def test_seed_thesis_includes_symbol_and_price():
    s = _build_seed_thesis(
        "AAPL", "Technology", 250.5,
        "Sample briefing content with PT $300...",
    )
    assert "AAPL" in s
    assert "Technology" in s
    assert "$250.50" in s
    assert "Sample briefing" in s


def test_seed_thesis_handles_missing_inputs():
    s = _build_seed_thesis("AAPL", None, None, "")
    assert "AAPL" in s
    assert "Unknown sector" in s
    assert "current price" in s


def test_precompute_empty_symbol_returns_none():
    assert _precompute_adversarial_briefs("", None, None, "") is None
    assert _precompute_adversarial_briefs(None, None, None, "") is None  # type: ignore[arg-type]


def test_precompute_both_handlers_succeed():
    """Both Haiku endpoints return rich content → both sections rendered."""
    bear_payload = {
        "thesis_challenge": "Strong tariff exposure",
        "strongest_bear_case": "Q4 GM compression risk from new 30% tariff",
        "rebuttals": [
            {"description": "Apple Intelligence has not produced ARPU lift in 4 quarters"},
            {"description": "Services growth decelerating to 10% YoY from peak 15%"},
        ],
        "secular_shifts": [
            {"description": "Generative AI may displace iPhone refresh cycle"},
        ],
        "items": [
            {"title": "Tariff escalation", "body": "Section 232 semis tariff at 30% ..."},
            {"title": "China share loss", "body": "Local OEM share +800bps over 18 months"},
        ],
    }
    bull_payload = {
        "strongest_bull_case": "Services + buyback compounding through cycle",
        "reinforcements": [
            {"description": "Cash returns absorbing 5% of float annually"},
            {"description": "Services margin expansion to 75% from 73%"},
        ],
        "secular_tailwinds": [
            {"description": "AI Foundry monetization untapped by consensus"},
        ],
        "items": [
            {"title": "Services growth", "body": "Mix shift to 30%+ of revenue ..."},
            {"title": "Capital return", "body": "Aggressive buyback at attractive prices"},
        ],
    }

    with patch(
        "app.engines.analyst_tools._handle_adversarial_challenge",
        return_value=bear_payload,
    ), patch(
        "app.engines.analyst_tools._handle_bull_champion",
        return_value=bull_payload,
    ):
        capture = {}
        result = _precompute_adversarial_briefs(
            "AAPL", "Technology", 250.0, "Sample briefing", capture=capture,
        )

    assert result is not None
    bear, bull = result
    assert "PRE-COMPUTED BEAR CHALLENGE" in bear
    assert "Strongest bear case" in bear
    assert "Apple Intelligence" in bear
    assert "Tariff escalation" in bear
    assert "USE THIS" in bear  # the LA instruction line

    assert "PRE-COMPUTED BULL CASE" in bull
    assert "Strongest bull case" in bull
    assert capture["bull_champion"] == bull_payload
    assert capture["adversarial_challenge"] == bear_payload
    assert "Services growth" in bull
    assert "USE THIS" in bull


def test_precompute_bear_only_when_bull_returns_empty():
    """Bull handler returns empty/None → bear section still rendered."""
    bear_payload = {
        "strongest_bear_case": "test bear",
        "rebuttals": [{"description": "concrete bear rebuttal"}],
        "items": [],
    }

    with patch(
        "app.engines.analyst_tools._handle_adversarial_challenge",
        return_value=bear_payload,
    ), patch(
        "app.engines.analyst_tools._handle_bull_champion",
        return_value=None,  # no bull
    ):
        result = _precompute_adversarial_briefs(
            "AAPL", "Technology", 250.0, "Sample"
        )

    assert result is not None
    bear, bull = result
    assert "PRE-COMPUTED BEAR" in bear
    assert "concrete bear rebuttal" in bear
    assert bull == ""  # no bull section when bull handler returns None


def test_precompute_both_handlers_raise_returns_none():
    """Both Haiku endpoints raise → graceful None (caller falls back to mid-loop)."""

    def boom(*a, **k):
        raise RuntimeError("haiku 529")

    with patch(
        "app.engines.analyst_tools._handle_adversarial_challenge",
        side_effect=boom,
    ), patch(
        "app.engines.analyst_tools._handle_bull_champion",
        side_effect=boom,
    ):
        result = _precompute_adversarial_briefs(
            "AAPL", "Technology", 250.0, "Sample"
        )

    assert result is None


def test_precompute_one_raises_one_succeeds_returns_partial():
    """Bear handler raises but bull succeeds → partial (bull-only) result."""

    def boom(*a, **k):
        raise RuntimeError("bear haiku 529")

    bull_payload = {
        "strongest_bull_case": "test bull",
        "reinforcements": [{"description": "bull point"}],
    }
    with patch(
        "app.engines.analyst_tools._handle_adversarial_challenge",
        side_effect=boom,
    ), patch(
        "app.engines.analyst_tools._handle_bull_champion",
        return_value=bull_payload,
    ):
        result = _precompute_adversarial_briefs(
            "AAPL", "Technology", 250.0, "Sample"
        )

    assert result is not None
    bear, bull = result
    assert bear == ""  # bear failed → empty
    assert "PRE-COMPUTED BULL CASE" in bull
    assert "test bull" in bull


def test_precompute_handlers_return_empty_dicts_returns_none():
    """Both handlers return dicts with no content → None."""
    with patch(
        "app.engines.analyst_tools._handle_adversarial_challenge",
        return_value={},
    ), patch(
        "app.engines.analyst_tools._handle_bull_champion",
        return_value={},
    ):
        result = _precompute_adversarial_briefs(
            "AAPL", "Technology", 250.0, "Sample"
        )

    # Both sections will be empty strings → caller sees (None or two empty
    # strings). The implementation collapses (empty, empty) → None.
    assert result is None or (result == ("", ""))


def test_precompute_passes_seed_thesis_to_handlers():
    """The thesis we pass into both handlers should contain symbol + briefing extract."""
    captured = {}

    def capture_bear(params, **kwargs):
        captured["bear"] = params.get("current_thesis", "")
        return {"strongest_bear_case": "t", "items": [{"title": "t", "body": "b"}]}

    def capture_bull(params, **kwargs):
        captured["bull"] = params.get("current_thesis", "")
        return {"strongest_bull_case": "t", "items": [{"title": "t", "body": "b"}]}

    with patch(
        "app.engines.analyst_tools._handle_adversarial_challenge",
        side_effect=capture_bear,
    ), patch(
        "app.engines.analyst_tools._handle_bull_champion",
        side_effect=capture_bull,
    ):
        _precompute_adversarial_briefs(
            "NVDA", "Technology", 100.0, "Briefing about NVDA AI growth..."
        )

    assert "NVDA" in captured["bear"]
    assert "NVDA" in captured["bull"]
    assert "AI growth" in captured["bear"]
    assert "AI growth" in captured["bull"]

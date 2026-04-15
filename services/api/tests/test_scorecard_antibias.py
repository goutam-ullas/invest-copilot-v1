"""Deterministic eval: Scorecard anti-bias gate.

Tests that the scorecard handler correctly prevents NEUTRAL pileup by
mapping dimensional votes to directional suggested views.

Usage:
    PYTHONPATH=. pytest tests/test_scorecard_antibias.py -v
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.eval


# ---------------------------------------------------------------------------
# Tests — all deterministic, no LLM calls
# ---------------------------------------------------------------------------

def test_scorecard_all_positive_suggests_positive():
    """5/5 POSITIVE dimensions should suggest POSITIVE with rank >= 70."""
    from app.engines.analyst_tools import _handle_submit_valuation_scorecard

    result = _handle_submit_valuation_scorecard({
        "valuation": "POSITIVE",
        "quality": "POSITIVE",
        "momentum": "POSITIVE",
        "consensus": "POSITIVE",
        "risk": "POSITIVE",
    })
    assert result["suggested_view"] == "POSITIVE"
    rank_low = int(result["suggested_rank_range"].split("-")[0])
    assert rank_low >= 70, f"Rank range {result['suggested_rank_range']} should start >= 70"
    assert "High conviction" in result["conviction_guidance"]


def test_scorecard_all_negative_suggests_negative():
    """5/5 NEGATIVE dimensions should suggest NEGATIVE with rank <= 30."""
    from app.engines.analyst_tools import _handle_submit_valuation_scorecard

    result = _handle_submit_valuation_scorecard({
        "valuation": "NEGATIVE",
        "quality": "NEGATIVE",
        "momentum": "NEGATIVE",
        "consensus": "NEGATIVE",
        "risk": "NEGATIVE",
    })
    assert result["suggested_view"] == "NEGATIVE"
    rank_high = int(result["suggested_rank_range"].split("-")[1])
    assert rank_high <= 30, f"Rank range {result['suggested_rank_range']} should end <= 30"
    assert "High conviction" in result["conviction_guidance"]


def test_scorecard_mixed_suggests_neutral():
    """2 POSITIVE, 2 NEGATIVE, 1 NEUTRAL should suggest NEUTRAL."""
    from app.engines.analyst_tools import _handle_submit_valuation_scorecard

    result = _handle_submit_valuation_scorecard({
        "valuation": "POSITIVE",
        "quality": "POSITIVE",
        "momentum": "NEGATIVE",
        "consensus": "NEGATIVE",
        "risk": "NEUTRAL",
    })
    assert result["suggested_view"] == "NEUTRAL", \
        f"Expected NEUTRAL for 2P/2N/1U, got {result['suggested_view']}"


def test_scorecard_3_positive_overrides_neutral():
    """3 POSITIVE + 2 NEUTRAL should still suggest POSITIVE, not NEUTRAL."""
    from app.engines.analyst_tools import _handle_submit_valuation_scorecard

    result = _handle_submit_valuation_scorecard({
        "valuation": "POSITIVE",
        "quality": "POSITIVE",
        "momentum": "POSITIVE",
        "consensus": "NEUTRAL",
        "risk": "NEUTRAL",
    })
    assert result["suggested_view"] == "POSITIVE", \
        f"3 POSITIVE + 2 NEUTRAL should suggest POSITIVE, got {result['suggested_view']}"


def test_scorecard_3_negative_overrides_neutral():
    """3 NEGATIVE + 2 NEUTRAL should suggest NEGATIVE."""
    from app.engines.analyst_tools import _handle_submit_valuation_scorecard

    result = _handle_submit_valuation_scorecard({
        "valuation": "NEGATIVE",
        "quality": "NEGATIVE",
        "momentum": "NEGATIVE",
        "consensus": "NEUTRAL",
        "risk": "NEUTRAL",
    })
    assert result["suggested_view"] == "NEGATIVE", \
        f"3 NEGATIVE + 2 NEUTRAL should suggest NEGATIVE, got {result['suggested_view']}"


def test_scorecard_2_positive_0_negative_suggests_positive():
    """2 POSITIVE + 0 NEGATIVE + 3 NEUTRAL should suggest POSITIVE."""
    from app.engines.analyst_tools import _handle_submit_valuation_scorecard

    result = _handle_submit_valuation_scorecard({
        "valuation": "POSITIVE",
        "quality": "POSITIVE",
        "momentum": "NEUTRAL",
        "consensus": "NEUTRAL",
        "risk": "NEUTRAL",
    })
    assert result["suggested_view"] == "POSITIVE", \
        f"2P/0N/3U should suggest POSITIVE, got {result['suggested_view']}"


def test_scorecard_invalid_values_default_neutral():
    """Invalid dimension values should default to NEUTRAL."""
    from app.engines.analyst_tools import _handle_submit_valuation_scorecard

    result = _handle_submit_valuation_scorecard({
        "valuation": "BULLISH",  # invalid
        "quality": "POSITIVE",
        "momentum": "BEARISH",  # invalid
        "consensus": "POSITIVE",
        "risk": "",             # invalid
    })
    # 2 POSITIVE + 3 NEUTRAL (defaulted), 0 NEGATIVE → POSITIVE
    assert result["suggested_view"] == "POSITIVE"


def test_scorecard_vote_summary_format():
    """vote_summary should contain counts in expected format."""
    from app.engines.analyst_tools import _handle_submit_valuation_scorecard

    result = _handle_submit_valuation_scorecard({
        "valuation": "POSITIVE",
        "quality": "NEUTRAL",
        "momentum": "NEGATIVE",
        "consensus": "POSITIVE",
        "risk": "NEUTRAL",
    })
    summary = result["vote_summary"]
    assert "2 POSITIVE" in summary
    assert "2 NEUTRAL" in summary
    assert "1 NEGATIVE" in summary

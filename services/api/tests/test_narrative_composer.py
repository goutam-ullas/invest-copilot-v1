"""Tests for Phase 7.23 narrative_composer.

Verifies that post-reconciliation narrative regeneration:
  1. Replaces agent's stale prose with LLM-generated prose grounded in
     the reconciled numbers.
  2. Falls back cleanly when the LLM call errors.
  3. Rejects LLM output that cites dollar figures inconsistent with the
     reconciled targets (tolerance ±5%).
  4. Rejects LLM output containing forbidden BUY/SELL/HOLD keywords.
  5. Respects the NARRATIVE_COMPOSER_ENABLED kill-switch.
  6. Pinned regression: PYPL-shaped drift → regenerated prose never
     contains the stale $104 figure.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.engines import narrative_composer
from app.engines.narrative_composer import (
    _extract_dollar_figures,
    _within_tolerance,
    _validate_narrative,
    NarrativeValidationError,
    generate_final_narrative,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def reconciled_pypl_verdict():
    """A reconciled verdict shaped like prod PYPL 2026-04-19 drift case.

    Agent originally drafted thesis citing $72/$104/+79-158%, but
    reconciliation locked target_base=$49.33, upside_pct=0.2244, view=POSITIVE.
    """
    return {
        "symbol": "PYPL",
        "view": "POSITIVE",
        "conviction_score": 62,
        "target_low": 28.86,
        "target_base": 49.33,
        "target_high": 60.55,
        "expected_price": 49.27,
        "scenario_probabilities": {"bull": 0.25, "base": 0.55, "bear": 0.20},
        "per_scenario_assumptions": {
            "bull": {"catalyst": "Venmo monetization accelerates", "growth_cagr": 0.12},
            "base": {"catalyst": "Stable branded checkout share", "growth_cagr": 0.07},
            "bear": {"catalyst": "Unbranded margin compression", "growth_cagr": 0.03},
        },
        "per_scenario_blended_prices": {"bull": 60.55, "base": 49.33, "bear": 28.86},
        "risk_reward_ratio": 0.98,
        "time_to_catalyst_days": 42,
        "catalysts": ["Q1 earnings 2026-04-29", "Venmo in-store rollout"],
        "caveats": ["DCF sensitivity to terminal growth elevated"],
        "bull_cases": ["Piotroski 8/9", "26% ROE", "15% FCF yield"],
        "bear_cases": ["Persistent negative momentum", "Branded share loss"],
        "methodology_used": ["DCF", "Forward P/E", "Peer multiples"],
        # The agent's pre-reconciliation draft — the bug we're fixing.
        "thesis": (
            "PayPal is significantly undervalued at $40.29, trading at 9.6x "
            "forward P/E. The DCF analysis yields a $72 intrinsic value with "
            "blended target of $104, representing 79-158% upside potential."
        ),
        # thesis_canonical: deterministic fallback attached by
        # _handle_finalize_report.
        "thesis_canonical": (
            "POSITIVE — our probability-weighted expected price of $49.27 "
            "(+21.6% vs $40.54) indicates attractively valued relative to "
            "fundamentals."
        ),
    }


@pytest.fixture
def llm_success_output():
    """A well-formed narrative output from the LLM, consistent with
    the reconciled PYPL verdict (uses $49 / $28 / $60 anchors, POSITIVE
    language, no forbidden keywords)."""
    return {
        "thesis": (
            "PYPL screens POSITIVE with a probability-weighted expected "
            "price of $49.27, implying roughly 22% upside from current "
            "levels. Our base case targets $49.33 anchored by stable "
            "branded checkout share, while the bull case reaches $60.55 "
            "if Venmo monetization accelerates. The bear scenario at "
            "$28.86 reflects unbranded margin compression. Forensics "
            "remain clean (Piotroski 8/9, 26% ROE, 15% FCF yield), but "
            "persistent negative momentum is the primary drag on near-term "
            "conviction."
        ),
        "explanation_short": (
            "POSITIVE: $49.27 expected vs $40 current (+22%) on stable "
            "branded checkout + clean forensics."
        ),
        "why_now": (
            "Q1 earnings 2026-04-29 (42 days out) + Venmo in-store rollout "
            "could re-rate the branded monetization multiple."
        ),
        "primary_risk": (
            "Persistent negative momentum could compress the multiple "
            "further before branded checkout catalysts land."
        ),
        "variant_perception": (
            "The Street treats PYPL as structurally challenged; our scenarios "
            "show Venmo monetization and stable branded-checkout share both "
            "underwriting durable mid-teens upside that consensus does not "
            "model."
        ),
    }


# ---------------------------------------------------------------------------
# Unit tests — helpers
# ---------------------------------------------------------------------------


def test_extract_dollar_figures_simple():
    text = "Target is $49.33 with bull at $60.55 and bear at $28.86."
    assert _extract_dollar_figures(text) == [49.33, 60.55, 28.86]


def test_extract_dollar_figures_with_commas():
    text = "Market cap $1,234.5B, small figure $4.20, and $12,345 elsewhere."
    figs = _extract_dollar_figures(text)
    assert 1234.5 in figs
    assert 4.20 in figs
    assert 12345.0 in figs


def test_extract_dollar_figures_none():
    assert _extract_dollar_figures("No dollar figures here") == []
    assert _extract_dollar_figures("") == []


def test_within_tolerance_basic():
    anchors = [49.33, 60.55, 28.86]
    assert _within_tolerance(49.33, anchors, 0.05)
    assert _within_tolerance(50.0, anchors, 0.05)  # within 5% of 49.33
    assert _within_tolerance(60.0, anchors, 0.05)  # within 5% of 60.55
    assert not _within_tolerance(104.0, anchors, 0.05)  # far from any anchor
    assert not _within_tolerance(72.0, anchors, 0.05)


def test_within_tolerance_handles_zero_anchor():
    assert not _within_tolerance(10.0, [0, 0, 0], 0.05)
    assert _within_tolerance(10.0, [0, 10.2], 0.05)


# ---------------------------------------------------------------------------
# Unit tests — validator
# ---------------------------------------------------------------------------


def test_validator_accepts_consistent_narrative(
    reconciled_pypl_verdict, llm_success_output
):
    # Should not raise
    _validate_narrative(
        llm_success_output, reconciled_pypl_verdict, "PYPL", current_price=40.29
    )


def test_validator_rejects_stale_dollar_figure(reconciled_pypl_verdict):
    """The PYPL-shaped bug: prose cites $104 but reconciled target_base is $49.33."""
    bad = {
        "thesis": (
            "PYPL is undervalued at $40.29; blended target of $104 implies "
            "significant upside. Bull $60.55, base $49.33, bear $28.86 — "
            "the $104 figure is the smoking gun."
        ),
        "explanation_short": "POSITIVE: major upside",
        "why_now": "Catalyst landing soon",
        "primary_risk": "Execution risk",
        "variant_perception": (
            "Street misses that branded checkout and Venmo both have "
            "durable monetization paths that underwrite the upside."
        ),
    }
    with pytest.raises(NarrativeValidationError, match="104"):
        _validate_narrative(
            bad, reconciled_pypl_verdict, "PYPL", current_price=40.29
        )


def test_validator_rejects_forbidden_buy_keyword(
    reconciled_pypl_verdict, llm_success_output
):
    out = dict(llm_success_output)
    out["thesis"] = out["thesis"] + " BUY at current levels."
    with pytest.raises(NarrativeValidationError, match="BUY"):
        _validate_narrative(out, reconciled_pypl_verdict, "PYPL", current_price=40.29)


def test_validator_rejects_forbidden_sell_keyword(
    reconciled_pypl_verdict, llm_success_output
):
    out = dict(llm_success_output)
    out["thesis"] = out["thesis"] + " SELL-side consensus. Consider SELL."
    with pytest.raises(NarrativeValidationError, match="SELL"):
        _validate_narrative(out, reconciled_pypl_verdict, "PYPL", current_price=40.29)


def test_validator_allows_sell_side_jargon(
    reconciled_pypl_verdict, llm_success_output
):
    """'Sell-side' is legitimate analyst jargon; shouldn't trip the BUY/SELL guard."""
    out = dict(llm_success_output)
    out["thesis"] = out["thesis"] + " Sell-side consensus sits near $50."
    # Should not raise
    _validate_narrative(out, reconciled_pypl_verdict, "PYPL", current_price=40.29)


def test_validator_rejects_short_thesis(
    reconciled_pypl_verdict, llm_success_output
):
    out = dict(llm_success_output)
    out["thesis"] = "Too short."
    with pytest.raises(NarrativeValidationError, match="thesis too short"):
        _validate_narrative(out, reconciled_pypl_verdict, "PYPL", current_price=40.29)


def test_validator_rejects_short_variant(
    reconciled_pypl_verdict, llm_success_output
):
    out = dict(llm_success_output)
    out["variant_perception"] = "Too short."
    with pytest.raises(NarrativeValidationError, match="variant_perception too short"):
        _validate_narrative(out, reconciled_pypl_verdict, "PYPL", current_price=40.29)


# ---------------------------------------------------------------------------
# Integration tests — generate_final_narrative
# ---------------------------------------------------------------------------


def test_generate_final_narrative_success(
    reconciled_pypl_verdict, llm_success_output
):
    """Happy path — LLM call succeeds, validation passes, returns OK envelope."""
    with patch(
        "app.engines.narrative_composer._call_claude",
        return_value=llm_success_output,
    ), patch.object(narrative_composer, "settings", SimpleNamespace(ANTHROPIC_API_KEY="test-key", OPENAI_API_KEY=None)):
        result = generate_final_narrative(
            verdict=reconciled_pypl_verdict,
            symbol="PYPL",
            current_price=40.29,
            sector="Financial Services",
        )

    assert result["_narrative_ok"] is True
    assert result["_narrative_model"] == narrative_composer.NARRATIVE_MODEL
    assert result["thesis"].startswith("PYPL screens POSITIVE")
    # Critical assertion: the stale $104 / $72 figures from the agent's
    # draft must NOT appear in the regenerated prose.
    assert "$104" not in result["thesis"]
    assert "$72" not in result["thesis"]
    # But the reconciled anchors should be present.
    assert "$49" in result["thesis"] or "49.27" in result["thesis"] or "49.33" in result["thesis"]


def test_generate_final_narrative_falls_back_on_llm_error(
    reconciled_pypl_verdict,
):
    """LLM raises → composer returns _narrative_ok=False with reason."""
    from app.integrations.openai_llm import LLMError

    with patch(
        "app.engines.narrative_composer._call_claude",
        side_effect=LLMError("simulated API outage"),
    ), patch.object(narrative_composer, "settings", SimpleNamespace(ANTHROPIC_API_KEY="test-key", OPENAI_API_KEY=None)):
        result = generate_final_narrative(
            verdict=reconciled_pypl_verdict,
            symbol="PYPL",
            current_price=40.29,
        )

    assert result["_narrative_ok"] is False
    assert "llm_error" in result["_fallback_reason"]


def test_generate_final_narrative_falls_back_on_stale_dollar_figure(
    reconciled_pypl_verdict,
):
    """LLM hallucinates a stale dollar figure → composer rejects + falls back."""
    stale_output = {
        "thesis": (
            "PYPL is undervalued at $40.29 with blended target of $104 "
            "representing major upside versus current. Base case delivers "
            "$49.33 anchored on stable branded share, while bear is $28.86."
        ),
        "explanation_short": "POSITIVE",
        "why_now": "Near-term catalyst",
        "primary_risk": "Momentum drag",
        "variant_perception": (
            "Street underprices branded checkout optionality and Venmo "
            "monetization pathway, both of which underwrite the base case."
        ),
    }
    with patch(
        "app.engines.narrative_composer._call_claude",
        return_value=stale_output,
    ), patch.object(narrative_composer, "settings", SimpleNamespace(ANTHROPIC_API_KEY="test-key", OPENAI_API_KEY=None)):
        result = generate_final_narrative(
            verdict=reconciled_pypl_verdict,
            symbol="PYPL",
            current_price=40.29,
        )

    assert result["_narrative_ok"] is False
    assert "validation_failed" in result["_fallback_reason"]


def test_generate_final_narrative_falls_back_on_forbidden_keyword(
    reconciled_pypl_verdict, llm_success_output
):
    """LLM returns BUY/SELL keyword → composer rejects."""
    bad_output = dict(llm_success_output)
    bad_output["thesis"] = bad_output["thesis"] + " Strong BUY at $49."
    with patch(
        "app.engines.narrative_composer._call_claude",
        return_value=bad_output,
    ), patch.object(narrative_composer, "settings", SimpleNamespace(ANTHROPIC_API_KEY="test-key", OPENAI_API_KEY=None)):
        result = generate_final_narrative(
            verdict=reconciled_pypl_verdict,
            symbol="PYPL",
            current_price=40.29,
        )

    assert result["_narrative_ok"] is False
    assert "validation_failed" in result["_fallback_reason"]


def test_generate_final_narrative_respects_kill_switch(reconciled_pypl_verdict):
    """NARRATIVE_COMPOSER_ENABLED=0 → immediate fallback without LLM call."""
    with patch.object(narrative_composer, "NARRATIVE_COMPOSER_ENABLED", False):
        result = generate_final_narrative(
            verdict=reconciled_pypl_verdict,
            symbol="PYPL",
            current_price=40.29,
        )
    assert result["_narrative_ok"] is False
    assert result["_fallback_reason"] == "composer_disabled"


def test_generate_final_narrative_pinned_pypl_regression(
    reconciled_pypl_verdict, llm_success_output
):
    """Regression: PYPL drift case. Given agent's draft cites $72/$104 and
    reconciled target_base=$49.33, the composer's output must never
    contain the stale figures regardless of what the LLM produces — either
    the validator rejects $104 or the success path's output must not
    carry those strings."""
    with patch(
        "app.engines.narrative_composer._call_claude",
        return_value=llm_success_output,
    ), patch.object(narrative_composer, "settings", SimpleNamespace(ANTHROPIC_API_KEY="test-key", OPENAI_API_KEY=None)):
        result = generate_final_narrative(
            verdict=reconciled_pypl_verdict,
            symbol="PYPL",
            current_price=40.29,
            sector="Financial Services",
        )

    assert result["_narrative_ok"] is True
    combined = " ".join(
        str(result.get(k) or "")
        for k in ("thesis", "explanation_short", "why_now", "primary_risk", "variant_perception")
    )
    # The stale figures must not appear anywhere.
    assert "$104" not in combined
    assert "$72" not in combined
    assert "79-158" not in combined
    # And the reconciled target_base must be cited.
    assert "$49" in combined or "49.27" in combined or "49.33" in combined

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
            "The Street treats PYPL as structurally challenged[^1]; our scenarios "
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
    """Comma-separated numbers (e.g. $12,345) extract correctly, but
    aggregate suffixes (B/M/billion/million) are EXCLUDED — those are
    revenue/market cap references, not per-share targets."""
    text = "Market cap $1,234.5B, small figure $4.20, and $12,345 elsewhere."
    figs = _extract_dollar_figures(text)
    # $1,234.5B is now correctly excluded (aggregate market cap).
    assert 1234.5 not in figs
    assert 4.20 in figs
    assert 12345.0 in figs


def test_extract_dollar_figures_excludes_aggregates_and_units():
    """$N B/M/billion/million → excluded (aggregate). $N/bbl /oz → excluded
    (commodity per-unit). $N range-aggregate ($N-N B) → excluded."""
    cases = [
        ("Revenue grew to $25B last quarter", []),
        ("Buyback authorization of $4.5 billion approved", []),
        ("Q2 booking guidance $56.25-57.75B above consensus", []),
        ("Brent firms at $85/bbl on supply tightness", []),
        ("Gold trades $1,500/oz", []),
        # Per-share targets pass through.
        ("Bull case $654 vs base $382", [654.0, 382.0]),
        # Mixed — only per-share figures kept.
        ("Target $420 vs $40B revenue base", [420.0]),
    ]
    for text, expected in cases:
        result = _extract_dollar_figures(text)
        assert result == expected, f"input={text!r} expected={expected} got={result}"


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


def test_validator_anchors_on_sell_side_pt(reconciled_pypl_verdict):
    """A legitimate Street-PT citation must validate when the sell-side PT is
    an anchor — the ENOV $36 (=PT-low) drift fix. Covers BOTH the LA's mean
    key `sell_side_pt` and the canonical `sell_side_pt_*` keys."""
    import copy
    narr = {
        "thesis": (
            "PYPL base case is $49.33 with bull $60.55 and bear $28.86; we frame "
            "it constructively. Street's high target of $58 sits between our base "
            "and bull cases."
        ),
        "explanation_short": "POSITIVE",
        "why_now": "Catalyst landing soon",
        "primary_risk": "Execution risk",
        "variant_perception": (
            "Street misses that branded checkout and Venmo both have durable "
            "monetization paths that underwrite the base case."
        ),
    }
    # Without the PT as an anchor, the $58 Street target is rejected.
    with pytest.raises(NarrativeValidationError, match="58"):
        _validate_narrative(
            narr, copy.deepcopy(reconciled_pypl_verdict), "PYPL", current_price=40.29
        )
    # With the PT present under the LA mean key `sell_side_pt`, the $58
    # dollar-anchor rejection must NOT fire (other unrelated checks aside).
    v = copy.deepcopy(reconciled_pypl_verdict)
    v["sell_side_pt"] = 58.0
    try:
        _validate_narrative(narr, v, "PYPL", current_price=40.29)
    except NarrativeValidationError as e:
        assert "58" not in str(e), f"sell_side_pt not honored as anchor: {e}"
    # And under the canonical high key.
    v2 = copy.deepcopy(reconciled_pypl_verdict)
    v2["sell_side_pt_high"] = 58.0
    try:
        _validate_narrative(narr, v2, "PYPL", current_price=40.29)
    except NarrativeValidationError as e:
        assert "58" not in str(e), f"sell_side_pt_high not honored as anchor: {e}"


def test_validator_rejects_forbidden_buy_keyword(
    reconciled_pypl_verdict, llm_success_output
):
    out = dict(llm_success_output)
    out["thesis"] = out["thesis"] + " BUY at current levels."
    with pytest.raises(NarrativeValidationError, match="BUY"):
        _validate_narrative(out, reconciled_pypl_verdict, "PYPL", current_price=40.29)


def test_validator_rejects_drifted_upside_percent(reconciled_pypl_verdict):
    """Phase CC W2 fix (c): NVDA-shaped drift — thesis cites +64% upside
    but the reconciled current_price implies +22%. Validator should reject.

    Use the PYPL verdict (target_base=$49.33, current=$40.29 -> ~+22%
    upside). A prose claim of "+64% upside" is genuine drift — flagged.
    """
    bad = {
        "thesis": (
            "PYPL is undervalued at $40.29 with our base case at $49.33; "
            "this implies +64% upside which would re-rate the multiple."
        ),
        "explanation_short": "POSITIVE",
        "why_now": "Catalyst landing soon",
        "primary_risk": "Execution risk",
        "variant_perception": (
            "The Street treats PYPL as challenged but Venmo and branded "
            "checkout both offer durable monetization."
        ),
    }
    with pytest.raises(NarrativeValidationError, match="upside/return"):
        _validate_narrative(bad, reconciled_pypl_verdict, "PYPL", current_price=40.29)


def test_validator_accepts_yields_and_margins_unchecked(reconciled_pypl_verdict):
    """FCF yield / ROE / margin percentages should NOT be flagged as drift —
    they're legitimate fundamentals citations, not upside claims."""
    out = {
        "thesis": (
            "PYPL screens POSITIVE with expected price $49.27 implying +22% "
            "upside. Forensics clean (Piotroski 8/9, 26% ROE, 15% FCF yield). "
            "Operating margin compressed to 18% but cash conversion remains "
            "above 1.0. Bull case at $60.55 reaches +50% return."
        ),
        "explanation_short": "POSITIVE: $49.27 expected vs $40 current.",
        "why_now": "Q1 earnings 2026-04-29 (42 days out).",
        "primary_risk": "Persistent negative momentum.",
        "variant_perception": (
            "Street treats PYPL as challenged[^1]; our scenarios show Venmo "
            "monetization and stable branded-checkout share both underwrite "
            "durable mid-teens upside that consensus does not model."
        ),
    }
    # Should not raise — 26% ROE / 15% FCF yield / 18% margin are not
    # upside-context percentages.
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


def test_validator_requires_variant_citation_coverage(
    reconciled_pypl_verdict, llm_success_output
):
    """A non-trivial variant_perception with no [^N] marker is rejected when a
    source pool exists — the 'where we differ' claim must be backed."""
    pool = [{"id": 1, "kind": "sell_side_consensus"}, {"id": 2, "kind": "filing_bull"}]
    out = dict(llm_success_output)
    out["variant_perception"] = (
        "The Street treats this name as structurally challenged while our scenarios "
        "show durable mid-teens upside that consensus does not model anywhere."
    )  # ≥80 chars, no [^N]
    with pytest.raises(NarrativeValidationError, match="no .* citation"):
        _validate_narrative(out, reconciled_pypl_verdict, "PYPL", current_price=40.29, source_pool=pool)
    # With a valid marker it passes the coverage gate.
    out["variant_perception"] += " [^1]"
    _validate_narrative(out, reconciled_pypl_verdict, "PYPL", current_price=40.29, source_pool=pool)


# ---------------------------------------------------------------------------
# Phase HH1 — commodity-spot leak guard (CDE-class)
# ---------------------------------------------------------------------------


@pytest.fixture
def reconciled_cde_verdict():
    """A reconciled verdict shaped like the prod CDE 2026-05-26 drift case.

    Coeur Mining, a ~$17.63/share silver/gold miner. Reconciled scenario
    anchors are sane ($14.63 / $25.72 / $38.71) but the agent's thesis
    cited "$2,800" — the gold spot price per ounce — as a per-share anchor.
    """
    return {
        "symbol": "CDE",
        "view": "POSITIVE",
        "conviction_score": 58,
        "target_low": 14.63,
        "target_base": 25.72,
        "target_high": 38.71,
        "expected_price": 24.50,
        "scenario_probabilities": {"bull": 0.30, "base": 0.50, "bear": 0.20},
        "per_scenario_assumptions": {
            "bull": {"catalyst": "Rochester ramp + gold strength", "growth_cagr": 0.18},
            "base": {"catalyst": "Production guidance met", "growth_cagr": 0.10},
            "bear": {"catalyst": "Cost inflation + grade decline", "growth_cagr": 0.02},
        },
    }


def test_spot_guard_rejects_commodity_spot_as_per_share(reconciled_cde_verdict):
    """CDE-shaped bug: thesis cites a bare $2,800 (gold spot/oz) as a
    per-share anchor on a ~$17.63 stock (159×). The spot guard rejects it
    regardless of which reconciled anchor it is closest to."""
    bad = {
        "thesis": (
            "Coeur Mining screens POSITIVE with expected price $24.50. With "
            "gold at $2,800 the base case targets $25.72 anchored by the "
            "Rochester ramp, while the bull case reaches $38.71 on sustained "
            "metal strength. The bear case at $14.63 reflects cost inflation."
        ),
        "explanation_short": "POSITIVE: $24.50 expected on gold strength.",
        "why_now": "Rochester ramp + gold strength near term.",
        "primary_risk": "Cost inflation compresses margins.",
        "variant_perception": (
            "The Street underweights Rochester's ramp and the operating "
            "leverage Coeur has to sustained gold strength versus its "
            "production-guidance base case."
        ),
    }
    with pytest.raises(NarrativeValidationError, match="implausible as a per-share"):
        _validate_narrative(bad, reconciled_cde_verdict, "CDE", current_price=17.63)


def test_spot_guard_runs_without_anchors():
    """A commodity name with NO per-share anchors must still reject a
    spot-price token — the guard runs independent of the anchor list."""
    verdict_no_anchors = {"symbol": "CDE", "view": "NEUTRAL"}
    bad = {
        "thesis": (
            "Coeur Mining is fairly valued. With gold trading at $2,800 the "
            "miner enjoys operating leverage, but cost inflation offsets much "
            "of the upside and leaves the risk/reward balanced near term."
        ),
        "explanation_short": "NEUTRAL miner on gold leverage.",
        "why_now": "Gold near record levels.",
        "primary_risk": "Cost inflation.",
        "variant_perception": (
            "The Street underweights Rochester's ramp and the operating "
            "leverage Coeur has to sustained gold strength versus a flat "
            "production base case."
        ),
    }
    with pytest.raises(NarrativeValidationError, match="implausible as a per-share"):
        _validate_narrative(
            bad, verdict_no_anchors, "CDE", current_price=17.63
        )


def test_spot_guard_allows_unit_tagged_spot_price(reconciled_cde_verdict):
    """'$2,800/oz' (unit-tagged) is excluded by _extract_dollar_figures, so
    the guard does not fire — legitimate commodity-price references pass."""
    ok = {
        "thesis": (
            "Coeur Mining screens POSITIVE with expected price $24.50. With "
            "gold at $2,800/oz the base case targets $25.72 on the Rochester "
            "ramp, the bull case reaches $38.71 on sustained metal strength, "
            "and the bear case at $14.63 reflects cost inflation."
        ),
        "explanation_short": "POSITIVE: $24.50 expected on gold strength.",
        "why_now": "Rochester ramp + gold strength near term.",
        "primary_risk": "Cost inflation compresses margins.",
        "variant_perception": (
            "The Street underweights Rochester's ramp and the operating "
            "leverage Coeur has to sustained gold strength versus its "
            "production-guidance base case."
        ),
    }
    # Should not raise.
    _validate_narrative(ok, reconciled_cde_verdict, "CDE", current_price=17.63)


def test_spot_guard_disabled_via_env(monkeypatch):
    """Isolate the guard from the anchor validator: give the verdict an
    explicit $2,800 anchor so the anchor check passes, leaving the spot
    guard as the only thing that could reject. Guard ON -> reject;
    guard OFF -> pass."""
    verdict = {
        "symbol": "CDE",
        "view": "NEUTRAL",
        "target_low": 14.63,
        "target_base": 25.72,
        "target_high": 2800.0,
    }
    bad = {
        "thesis": (
            "Coeur Mining is fairly valued today. The bull tail prices "
            "$2,800 in a runaway-metals scenario, but the base case at $25.72 "
            "and bear at $14.63 frame a balanced risk/reward near term."
        ),
        "explanation_short": "NEUTRAL miner on gold leverage.",
        "why_now": "Gold near record levels.",
        "primary_risk": "Cost inflation.",
        "variant_perception": (
            "The Street underweights Rochester's ramp and the operating "
            "leverage Coeur has to sustained gold strength versus a flat "
            "production base case."
        ),
    }
    # Guard ON -> rejected (2800 >> 8x spot).
    monkeypatch.setattr(narrative_composer, "NARRATIVE_SPOT_GUARD_ENABLED", True)
    with pytest.raises(NarrativeValidationError, match="implausible as a per-share"):
        _validate_narrative(bad, verdict, "CDE", current_price=17.63)
    # Guard OFF -> anchor check passes ($2,800 is an anchor) -> no rejection.
    monkeypatch.setattr(narrative_composer, "NARRATIVE_SPOT_GUARD_ENABLED", False)
    _validate_narrative(bad, verdict, "CDE", current_price=17.63)


def test_canonical_rebuild_produces_clean_narrative():
    """The DRIFT RISK fallback rebuilds a deterministic templated thesis from
    the reconciled anchors. Verify the rebuild never contains the polluted
    $2,800 token and only cites the sane per-share anchors."""
    from app.engines.analyst_tools import _build_canonical_thesis

    built = _build_canonical_thesis(
        view="POSITIVE",
        expected_price=24.50,
        current_price=17.63,
        target_low=14.63,
        target_base=25.72,
        target_high=38.71,
        probs={"bull": 0.30, "base": 0.50, "bear": 0.20},
        per_scenario_assumptions={
            "bull": {"catalyst": "Rochester ramp + gold strength"},
            "base": {"catalyst": "Production guidance met"},
            "bear": {"catalyst": "Cost inflation + grade decline"},
        },
    )
    assert built
    assert "2800" not in built and "2,800" not in built
    assert "$24.50" in built  # expected price cited
    # All dollar figures in the rebuilt thesis are sane per-share values.
    for f in _extract_dollar_figures(built):
        assert f <= 17.63 * 8.0, f"rebuilt thesis leaked implausible figure ${f}"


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


# ---------------------------------------------------------------------------
# Phase 7.26/D1+D3 — source pool + inline-citation validator tests
# ---------------------------------------------------------------------------


from app.engines.narrative_composer import (  # noqa: E402
    _build_source_pool,
    _extract_citation_ids,
    _normalize_narrative,
    _format_source_pool_block,
)


@pytest.fixture
def verdict_with_evidence():
    """Verdict shaped like a Phase 7.5+ LA output with every source
    category populated. Used to prove _build_source_pool picks up each
    kind exactly once (up to its cap)."""
    return {
        "target_low": 100.0,
        "target_base": 120.0,
        "target_high": 150.0,
        "expected_price": 125.0,
        "bull_champion": {
            "items": [
                {
                    "title": "Data-center moat widening",
                    "category": "technology_opportunity",
                    "source_line": "10-K Item 7 · Accession 0001045810-25-000001",
                    "source_url": "https://sec.gov/nvda-10k",
                },
            ],
        },
        "adversarial_challenge": {
            "items": [
                {
                    "title": "Customer concentration in top 3 hyperscalers",
                    "category": "competitive_risk",
                    "source_line": "10-K Item 1A · Accession 0001045810-25-000001",
                    "source_url": "https://sec.gov/nvda-10k",
                },
            ],
        },
        "transcript_meta": {
            "call_date": "2025-11-07T14:30:00Z",
            "quarter_label": "Q3 FY2026",
        },
        "sell_side_meta": {
            "analyst_count": 38,
            "fetched_at": "2026-04-15",
            "provider": "FMP",
        },
        "segment_model": {"fy": 2025, "fp": "FY"},
        "per_scenario_assumptions": {
            "base": {"catalyst": "Stable hyperscaler spend", "growth_cagr": 0.15},
            "bull": {"catalyst": "AI-compute accelerates", "growth_cagr": 0.22},
        },
    }


def test_build_source_pool_picks_up_every_kind(verdict_with_evidence):
    pool = _build_source_pool(verdict_with_evidence, symbol="NVDA")
    kinds = {s["kind"] for s in pool}
    # At minimum: one filing each, earnings call, consensus, segment,
    # plus 1-2 scenario catalysts.
    assert "filing_bull" in kinds
    assert "filing_bear" in kinds
    assert "earnings_call" in kinds
    assert "sell_side_consensus" in kinds
    assert "segment_filing" in kinds
    assert any(k.startswith("scenario_") for k in kinds)
    # Ids are dense 1-N with no gaps.
    ids = [s["id"] for s in pool]
    assert ids == list(range(1, len(ids) + 1))


def test_build_source_pool_capped():
    """When each category has more than 3 items, the pool is still
    capped at _MAX_POOL_SIZE (10). Keeps the bibliography readable."""
    verdict = {
        "bull_champion": {
            "items": [
                {"title": f"Bull item {i}", "category": "x", "source_line": "line", "source_url": None}
                for i in range(10)
            ],
        },
        "adversarial_challenge": {
            "items": [
                {"title": f"Bear item {i}", "category": "y", "source_line": "line", "source_url": None}
                for i in range(10)
            ],
        },
        "transcript_meta": {"call_date": "2025-11-07", "quarter_label": "Q3 2025"},
    }
    pool = _build_source_pool(verdict, symbol="XYZ")
    assert len(pool) <= 10


def test_extract_citation_ids_single():
    assert _extract_citation_ids("See [^1].") == [1]
    assert _extract_citation_ids("Two sources [^1,^2].") == [1, 2]
    assert _extract_citation_ids("Spacing tolerated [^1, ^3, ^5].") == [1, 3, 5]
    assert _extract_citation_ids("No markers here.") == []


def test_validator_rejects_fabricated_citation_ids(verdict_with_evidence):
    """LLM emits [^99] when the pool only has ids up to 7 → validator
    raises, composer falls back to canonical."""
    pool = _build_source_pool(verdict_with_evidence, symbol="NVDA")
    # Build a narrative that cites a fabricated id.
    narrative = {
        # Phase G4b — dollar tolerance tightened to ±2%; numbers below
        # ($125/$120/$150) are exact-match anchors so the dollar check
        # passes and the test isolates the citation-id rejection path.
        "thesis": (
            "Our POSITIVE view anchors on $125 expected price vs $120 base "
            "(+4%)[^99]. The data-center moat[^1] is widening while "
            "hyperscaler concentration risk[^2] remains elevated. Street "
            "consensus[^4] at $150 slightly above our expected."
        ),
        "explanation_short": "Short",
        "why_now": "Upcoming catalysts",
        "primary_risk": "Customer concentration",
        "variant_perception": (
            "Street undershoots AI-compute runway by 300 bps[^3] and "
            "overweights cyclicality[^1]."
        ),
        "citations": [{"id": 1}, {"id": 2}, {"id": 3}, {"id": 99}],
    }
    with pytest.raises(NarrativeValidationError) as exc:
        _validate_narrative(
            narrative,
            verdict_with_evidence,
            symbol="NVDA",
            current_price=120.0,
            source_pool=pool,
        )
    assert "99" in str(exc.value)


def test_validator_passes_well_formed_citations(verdict_with_evidence):
    pool = _build_source_pool(verdict_with_evidence, symbol="NVDA")
    # Use ids that exist in the pool.
    valid_ids = [s["id"] for s in pool][:3]
    a, b, c = valid_ids[0], valid_ids[1], valid_ids[2]
    narrative = {
        "thesis": (
            f"Our POSITIVE view anchors on $125 expected vs $120 base (+4%)[^{a}]. "
            f"The data-center moat[^{b}] widens while customer concentration "
            f"tightens[^{c}]."
        ),
        "explanation_short": "Short",
        "why_now": "Upcoming catalysts",
        "primary_risk": "Customer concentration",
        "variant_perception": (
            f"Street undershoots the secular AI-compute runway[^{a}] by 300+ bps "
            f"and overweights near-term cyclicality[^{c}], mis-pricing the "
            f"hyperscaler capex cycle against the probability-weighted base."
        ),
        "citations": [{"id": a}, {"id": b}, {"id": c}],
    }
    # Should NOT raise.
    _validate_narrative(
        narrative,
        verdict_with_evidence,
        symbol="NVDA",
        current_price=120.0,
        source_pool=pool,
    )


def test_validator_rejects_declared_but_unused_citation(verdict_with_evidence):
    pool = _build_source_pool(verdict_with_evidence, symbol="NVDA")
    a, b = pool[0]["id"], pool[1]["id"]
    narrative = {
        "thesis": (
            f"Our POSITIVE view anchors on $125 expected vs $120 base (+4%)[^{a}]. "
            "The scenario distribution remains balanced."
        ),
        "explanation_short": "Short",
        "why_now": "Upcoming catalysts",
        "primary_risk": "Customer concentration",
        "variant_perception": (
            f"Street undershoots the secular AI-compute runway[^{a}] while "
            "overweighting near-term cyclicality in the base case."
        ),
        "citations": [{"id": a}, {"id": b}],
    }
    with pytest.raises(NarrativeValidationError, match="not referenced"):
        _validate_narrative(
            narrative,
            verdict_with_evidence,
            symbol="NVDA",
            current_price=120.0,
            source_pool=pool,
        )


def test_normalize_enriches_citations_with_pool_metadata(verdict_with_evidence):
    pool = _build_source_pool(verdict_with_evidence, symbol="NVDA")
    raw = {
        "thesis": "A[^1] B[^2]",
        "explanation_short": "x",
        "why_now": "y",
        "primary_risk": "z",
        "variant_perception": "c" * 110,
        # LLM returns just the ids; normalizer enriches from the pool.
        "citations": [{"id": 1}, {"id": 2}],
    }
    out = _normalize_narrative(raw, source_pool=pool)
    assert len(out["citations"]) == 2
    # Each entry now carries label + source_line + source_url from the pool.
    for entry in out["citations"]:
        assert "label" in entry
        assert "source_line" in entry
        assert "kind" in entry


def test_normalize_backfills_missing_declarations(verdict_with_evidence):
    """LLM uses [^3] inline but forgets to include it in citations[].
    Normalizer should backfill from the inline markers."""
    pool = _build_source_pool(verdict_with_evidence, symbol="NVDA")
    raw = {
        "thesis": "Earnings moved up this quarter[^3].",
        "explanation_short": "x",
        "why_now": "y",
        "primary_risk": "z",
        "variant_perception": "c" * 110,
        "citations": [],  # LLM forgot to declare
    }
    out = _normalize_narrative(raw, source_pool=pool)
    assert any(c["id"] == 3 for c in out["citations"])


def test_format_source_pool_block_is_readable(verdict_with_evidence):
    pool = _build_source_pool(verdict_with_evidence, symbol="NVDA")
    block = _format_source_pool_block(pool)
    # Every id in the pool appears as [^N] in the block.
    for s in pool:
        assert f"[^{s['id']}]" in block
    # Source URLs when present.
    assert "sec.gov" in block


def test_build_source_pool_empty_verdict():
    """Legacy row with no structured evidence — pool is empty and the
    prompt degrades to 'cite sparingly'."""
    pool = _build_source_pool({}, symbol="LEGACY")
    assert pool == []
    block = _format_source_pool_block(pool)
    assert "no structured sources" in block.lower()


# ---------------------------------------------------------------------------
# F3 — sign-paired anchor set
# ---------------------------------------------------------------------------

def test_f3_validator_accepts_negative_sign_for_positive_anchor(reconciled_pypl_verdict):
    """F3: prose may cite the bear-case magnitude with a negative sign even
    when the persisted anchor list only carries the positive value. This is
    the MSFT-style failure: anchor list = [+10.9, +35.4, +20.0], prose says
    "-10.9% downside" → previously rejected; now passes via sign-paired
    expansion. Drift detection is preserved (magnitude must still match
    within 1pp).
    """
    # Customize the verdict so target_high implies +50% (60.55 vs 40.29)
    # and we craft prose citing the bear case as "-41% downside" which
    # matches the |downside| of target_low (28.86 vs 40.29 = -28.4%).
    out = {
        "thesis": (
            "PYPL screens POSITIVE with expected price $49.27 implying +22% "
            "upside. Bull case at $60.55 reaches +50% return. Our bear case "
            "$28.86 returning -28% is fully discounted by current levels."
        ),
        "explanation_short": "POSITIVE: $49.27 expected.",
        "why_now": "Q1 earnings catalyst.",
        "primary_risk": "Persistent negative momentum.",
        "variant_perception": (
            "Street treats PYPL as challenged; our scenarios show Venmo "
            "monetization and stable branded-checkout share underwriting "
            "durable mid-teens upside that consensus does not model."
        ),
    }
    # current=40.29 → bear -28.4%, base +22.4%, bull +50.3%.
    # Without F3, "-28%" might fail because anchor list only has positives.
    # With F3, sign-paired anchors include -28.4 → match.
    _validate_narrative(out, reconciled_pypl_verdict, "PYPL", current_price=40.29)


def test_f3_drift_still_detected_after_sign_pairing(reconciled_pypl_verdict):
    """F3 must NOT widen the magnitude tolerance. A drifted "+64%" upside
    against a real +22% anchor is still rejected — sign-pairing only
    accepts the same magnitude with the opposite sign, not a different
    magnitude. This is the regression guard.
    """
    bad = {
        "thesis": (
            "PYPL is undervalued at $40.29 with our base case at $49.33; "
            "this implies +64% upside which would re-rate the multiple."
        ),
        "explanation_short": "POSITIVE",
        "why_now": "Catalyst landing soon",
        "primary_risk": "Execution risk",
        "variant_perception": (
            "The Street treats PYPL as challenged but Venmo and branded "
            "checkout both offer durable monetization."
        ),
    }
    with pytest.raises(NarrativeValidationError, match="upside/return"):
        _validate_narrative(bad, reconciled_pypl_verdict, "PYPL", current_price=40.29)


# ---------------------------------------------------------------------------
# Phase GG2 — why_now is now in the dollar-anchor validation loop with
# a per-share-ratio carve-out. Target-price citations in why_now must
# match anchors; small per-share ratios (EPS, dividend, FCF/share) pass.
# ---------------------------------------------------------------------------


def test_validator_rejects_fabricated_consensus_in_why_now(reconciled_pypl_verdict, llm_success_output):
    """why_now citing a target-price-sized $-figure that does not match
    any reconciled anchor must trigger NarrativeValidationError. Mirrors
    the MSFT $584 vs stored $551.75 fabrication pattern."""
    bad = dict(llm_success_output)
    # PYPL anchors are 28.86/49.33/60.55 — $112 is in target range,
    # ~85% above target_high — clearly drifted.
    bad["why_now"] = (
        "Sell-side targets ($112, +175%) imply analysts see what "
        "consensus has not fully captured yet."
    )
    with pytest.raises(NarrativeValidationError, match="why_now"):
        _validate_narrative(
            bad, reconciled_pypl_verdict, "PYPL", current_price=40.29,
        )


def test_validator_allows_per_share_ratios_in_why_now(reconciled_pypl_verdict, llm_success_output):
    """why_now legitimately cites per-share ratios (EPS, dividend) that
    are far below per-share targets — those pass through unchecked
    via the ratio-ceiling carve-out."""
    ok = dict(llm_success_output)
    # PYPL anchors min ~$28 → ratio ceiling = $20. Cite $4.20 EPS,
    # $1.80 dividend — both below floor, neither flagged.
    ok["why_now"] = (
        "Q1 earnings 2026-04-29: consensus EPS guidance $4.20, $1.80 "
        "annual buyback authorization expanded; both could re-rate the "
        "branded checkout multiple."
    )
    # Should NOT raise.
    _validate_narrative(ok, reconciled_pypl_verdict, "PYPL", current_price=40.29)


def test_generate_final_narrative_retries_then_succeeds(
    reconciled_pypl_verdict, llm_success_output
):
    """A validation failure on the first draft now triggers ONE corrective
    retry before the template fallback — recovering LLM-rich prose (the
    EOG/TOST/LULU drift fix). First draft leaks a stale $104; second is clean."""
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
        side_effect=[stale_output, llm_success_output],
    ) as m, patch.object(
        narrative_composer, "settings",
        SimpleNamespace(ANTHROPIC_API_KEY="test-key", OPENAI_API_KEY=None),
    ):
        result = generate_final_narrative(
            verdict=reconciled_pypl_verdict,
            symbol="PYPL",
            current_price=40.29,
            sector="Financial Services",
        )

    assert m.call_count == 2  # initial draft + one corrective retry
    assert result["_narrative_ok"] is True  # recovered LLM prose, not template
    assert result.get("_narrative_retries") == 1
    assert "$104" not in result["thesis"]


# ---------------------------------------------------------------------------
# Phase II1 (2026-06-02) — thesis FIRST-LINE headline-upside anchor.
#
# Follow-up to the CHTR chat-review P0 fix (commit 973337c1). The displayed
# card upside anchors on the probability-weighted `expected_price`. The thesis
# FIRST LINE (surfaced verbatim by analyst._summary_from_thesis()) is authored
# in prose and could state a DIFFERENT upside — e.g. the target_base upside —
# which the general percent check accepts (target_base upside is a valid
# anchor) but which diverges from the headline the card shows. Prod case: BSX
# thesis implied ~+14% (target_base) while expected-vs-live was +37.7%.
# ---------------------------------------------------------------------------


from app.engines.narrative_composer import (  # noqa: E402
    _extract_parenthetical_upside,
    _thesis_first_line,
)


@pytest.fixture
def reconciled_bsx_verdict():
    """BSX-shaped: expected_price gives +37.7% vs live, but target_base only
    +14%. The card header anchors on expected (the P0 fix); the thesis first
    line must agree with expected, not target_base.

    current (live) = 100.0 → expected $137.70 = +37.7%, base $114 = +14%,
    bull $160 = +60%, bear $90 = -10%.
    """
    return {
        "symbol": "BSX",
        "view": "POSITIVE",
        "conviction_score": 64,
        "target_low": 90.0,
        "target_base": 114.0,
        "target_high": 160.0,
        "expected_price": 137.70,
        "scenario_probabilities": {"bull": 0.45, "base": 0.40, "bear": 0.15},
        "per_scenario_assumptions": {
            "bull": {"catalyst": "Farapulse PFA adoption accelerates", "growth_cagr": 0.16},
            "base": {"catalyst": "Steady cardiology share gains", "growth_cagr": 0.11},
            "bear": {"catalyst": "Reimbursement pressure on devices", "growth_cagr": 0.05},
        },
        "per_scenario_blended_prices": {"bull": 160.0, "base": 114.0, "bear": 90.0},
    }


def test_extract_parenthetical_upside_signed_only():
    """Captures the signed "$NN (+Y%)" headline construct; ignores unsigned
    parentheticals (margins/yields/growth written as "(30%)")."""
    assert _extract_parenthetical_upside("base case $114 (+14%) anchors the view") == [14.0]
    assert _extract_parenthetical_upside("downside to $90 (-10%) near term") == [-10.0]
    assert _extract_parenthetical_upside("$137.70 (+37.7% vs $100)") == [37.7]
    # Unsigned → ignored (operating margin, not an upside).
    assert _extract_parenthetical_upside("trades at $114 (30% margin)") == []
    # Aggregate suffix breaks the adjacency ("$25B (..." has B between).
    assert _extract_parenthetical_upside("revenue $25B (+12%)") == []
    assert _extract_parenthetical_upside("") == []


def test_thesis_first_line_mirrors_summary_logic():
    """First non-empty line, leading bullet stripped — same as
    analyst._summary_from_thesis()."""
    assert _thesis_first_line("- POSITIVE headline.\nSecond line.") == "POSITIVE headline."
    assert _thesis_first_line("\n\n  First real line  \nthen more") == "First real line"
    assert _thesis_first_line("") == ""
    assert _thesis_first_line(None) == ""


def test_validator_rejects_first_line_upside_off_expected(reconciled_bsx_verdict):
    """BSX-shaped drift: first line cites the target_base upside (+14%) via
    upside-language, but the card anchors on the expected upside (+37.7%).
    The general percent check accepts +14% (it's a valid base anchor); the
    first-line headline check must still reject it for disagreeing with
    expected."""
    bad = {
        "thesis": (
            "BSX screens POSITIVE; our base case of $114 implies +14% upside "
            "from current levels. The bull case reaches $160 while the bear "
            "case sits at $90, with device approvals and margin expansion as "
            "the principal catalysts over the next year."
        ),
        "explanation_short": "POSITIVE: base case $114.",
        "why_now": "Device approval cycle plus margin expansion near term.",
        "primary_risk": "Reimbursement pressure could compress device pricing.",
        "variant_perception": (
            "The Street underweights Farapulse PFA adoption and steady "
            "cardiology share gains, both of which underwrite the base case."
        ),
    }
    with pytest.raises(NarrativeValidationError, match="expected"):
        _validate_narrative(bad, reconciled_bsx_verdict, "BSX", current_price=100.0)


def test_validator_rejects_first_line_parenthetical_off_expected(reconciled_bsx_verdict):
    """Same drift in the terse parenthetical form "$114 (+14%)" — caught by
    the parenthetical extractor that the general percent block misses (it
    requires explicit upside-language)."""
    bad = {
        "thesis": (
            "BSX screens POSITIVE with a base case of $114 (+14%) that anchors "
            "our constructive view; the bull case reaches $160 and the bear "
            "case at $90 bounds the downside over the coming year."
        ),
        "explanation_short": "POSITIVE: base case $114.",
        "why_now": "Device approval cycle near term.",
        "primary_risk": "Reimbursement pressure on device pricing.",
        "variant_perception": (
            "The Street underweights Farapulse PFA adoption and steady "
            "cardiology share gains, both of which underwrite the base case."
        ),
    }
    with pytest.raises(NarrativeValidationError, match="expected"):
        _validate_narrative(bad, reconciled_bsx_verdict, "BSX", current_price=100.0)


def test_validator_accepts_first_line_upside_on_expected(reconciled_bsx_verdict):
    """When the first line states the expected (probability-weighted) upside
    (+37.7%), the headline check passes — all three numbers agree."""
    ok = {
        "thesis": (
            "BSX screens POSITIVE; our probability-weighted expected price of "
            "$137.70 implies +38% upside from current levels. The bull case "
            "reaches $160 on Farapulse PFA adoption, the base case sits at "
            "$114, and the bear case at $90 reflects reimbursement pressure."
        ),
        "explanation_short": "POSITIVE: $137.70 expected (+38%).",
        "why_now": "Farapulse PFA adoption cycle accelerating near term.",
        "primary_risk": "Reimbursement pressure could compress device pricing.",
        "variant_perception": (
            "The Street underweights Farapulse PFA adoption and steady "
            "cardiology share gains, both of which underwrite the upside."
        ),
    }
    # Should not raise — first-line upside matches the expected anchor.
    _validate_narrative(ok, reconciled_bsx_verdict, "BSX", current_price=100.0)


def test_validator_first_line_check_anchors_on_target_base_when_no_expected(
    reconciled_bsx_verdict,
):
    """When expected_price is absent, the card headline falls back to
    target_base (mirrors analyst._la_target_range_from_verdict). The
    first-line check must follow the SAME fallback so it agrees with what
    the card shows. Here target_base $114 = +14%, so +14% is now correct
    and +38% (the old expected) would be wrong."""
    import copy
    v = copy.deepcopy(reconciled_bsx_verdict)
    v.pop("expected_price")
    ok = {
        "thesis": (
            "BSX screens POSITIVE; our base case of $114 implies +14% upside "
            "from current levels, with the bull case reaching $160 and the "
            "bear case at $90 bounding the downside over the coming year."
        ),
        "explanation_short": "POSITIVE: base case $114 (+14%).",
        "why_now": "Device approval cycle near term.",
        "primary_risk": "Reimbursement pressure on device pricing.",
        "variant_perception": (
            "The Street underweights Farapulse PFA adoption and steady "
            "cardiology share gains, both of which underwrite the base case."
        ),
    }
    # +14% now matches the target_base headline — should not raise.
    _validate_narrative(ok, v, "BSX", current_price=100.0)
    # And the error message, when it fires, names target_base (not expected).
    # Lead with the BULL upside (+60%): it's a valid general percent anchor so
    # the general check passes, but the headline must be target_base (+14%) —
    # so the first-line check rejects it and names target_base.
    bad = dict(ok)
    bad["thesis"] = (
        "BSX screens POSITIVE; the bull case reaching $160 implies +60% "
        "upside from current levels, with the base case at $114 and the bear "
        "case at $90 over the coming year."
    )
    with pytest.raises(NarrativeValidationError, match="target_base"):
        _validate_narrative(bad, v, "BSX", current_price=100.0)


def test_generate_final_narrative_falls_back_on_first_line_drift(
    reconciled_bsx_verdict,
):
    """End-to-end: LLM emits a first line whose upside disagrees with the
    expected anchor on BOTH attempts → composer rejects and returns the
    fallback envelope (caller uses canonical template)."""
    drifted = {
        "thesis": (
            "BSX screens POSITIVE; our base case of $114 implies +14% upside "
            "from current levels. The bull case reaches $160 while the bear "
            "case sits at $90, with device approvals and margin expansion as "
            "the principal catalysts over the next year."
        ),
        "explanation_short": "POSITIVE: base case $114.",
        "why_now": "Device approval cycle near term.",
        "primary_risk": "Reimbursement pressure on device pricing.",
        "variant_perception": (
            "The Street underweights Farapulse PFA adoption and steady "
            "cardiology share gains, both of which underwrite the base case."
        ),
    }
    with patch(
        "app.engines.narrative_composer._call_claude",
        return_value=drifted,
    ), patch.object(
        narrative_composer, "settings",
        SimpleNamespace(ANTHROPIC_API_KEY="test-key", OPENAI_API_KEY=None),
    ):
        result = generate_final_narrative(
            verdict=reconciled_bsx_verdict,
            symbol="BSX",
            current_price=100.0,
            sector="Healthcare",
        )

    assert result["_narrative_ok"] is False
    assert "validation_failed" in result["_fallback_reason"]
    assert "expected" in result["_fallback_reason"]

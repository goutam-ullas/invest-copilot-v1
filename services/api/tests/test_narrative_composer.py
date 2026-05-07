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
            "Street treats PYPL as challenged; our scenarios show Venmo "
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


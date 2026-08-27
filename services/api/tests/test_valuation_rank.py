"""
Phase 7.27 — valuation_rank is reliably populated + view-consistent.

Background: the Lead Analyst's `valuation_rank` (1–100 relative
valuation-attractiveness percentile; POSITIVE >70 / NEUTRAL 30–70 /
NEGATIVE <30) was effectively vestigial on the Phase 7.5+ scenario
pipeline — the agent rarely set it and `view` became server-derived, so
nearly every lead_analyst:v1 row persisted a NULL rank.

These tests lock in the fix: finalize_report now deterministically
resolves a never-NULL, view-consistent rank (agent value if valid →
scorecard midpoint if its view matches → derivation from view + expected
upside), on both the reconcile-on scenario path and the legacy path.
"""
from __future__ import annotations

import pytest

from app.engines.analyst_tools import (
    _RANK_BANDS,
    _rank_consistent_with_view,
    _derive_valuation_rank,
    _resolve_valuation_rank,
    _handle_finalize_report,
    _handle_submit_valuation_scorecard,
)


# ---------------------------------------------------------------------------
# _rank_consistent_with_view — the reconciler consistency check
# ---------------------------------------------------------------------------


def test_rank_consistent_within_each_band():
    assert _rank_consistent_with_view(85, "POSITIVE") is True
    assert _rank_consistent_with_view(50, "NEUTRAL") is True
    assert _rank_consistent_with_view(15, "NEGATIVE") is True


def test_rank_inconsistent_across_bands():
    # POSITIVE verdict must not ship a low rank, etc.
    assert _rank_consistent_with_view(20, "POSITIVE") is False
    assert _rank_consistent_with_view(85, "NEUTRAL") is False
    assert _rank_consistent_with_view(60, "NEGATIVE") is False


def test_rank_consistency_none_and_garbage_are_inconsistent():
    assert _rank_consistent_with_view(None, "POSITIVE") is False
    assert _rank_consistent_with_view("abc", "NEUTRAL") is False


def test_rank_bands_are_disjoint_and_cover_1_to_100():
    # No overlap at the edges → view ⇒ band is unambiguous.
    pos = _RANK_BANDS["POSITIVE"]
    neu = _RANK_BANDS["NEUTRAL"]
    neg = _RANK_BANDS["NEGATIVE"]
    assert neg[1] < neu[0] <= neu[1] < pos[0]
    assert neg[0] == 1 and pos[1] == 100


# ---------------------------------------------------------------------------
# _derive_valuation_rank — magnitude-aware, always in-band
# ---------------------------------------------------------------------------


def test_derive_positive_scales_with_upside():
    # +10% (band edge) → bottom of POSITIVE band; +50% → top.
    low = _derive_valuation_rank("POSITIVE", expected_price=110.0, current_price=100.0)
    mid = _derive_valuation_rank("POSITIVE", expected_price=130.0, current_price=100.0)
    high = _derive_valuation_rank("POSITIVE", expected_price=150.0, current_price=100.0)
    assert low == 71
    assert high == 100
    assert low < mid < high
    for r in (low, mid, high):
        assert _rank_consistent_with_view(r, "POSITIVE")


def test_derive_negative_scales_with_downside():
    near = _derive_valuation_rank("NEGATIVE", expected_price=90.0, current_price=100.0)
    deep = _derive_valuation_rank("NEGATIVE", expected_price=50.0, current_price=100.0)
    assert near == 29
    assert deep == 1
    assert deep < near
    for r in (near, deep):
        assert _rank_consistent_with_view(r, "NEGATIVE")


def test_derive_neutral_centers_at_fifty():
    flat = _derive_valuation_rank("NEUTRAL", expected_price=100.0, current_price=100.0)
    up = _derive_valuation_rank("NEUTRAL", expected_price=105.0, current_price=100.0)
    down = _derive_valuation_rank("NEUTRAL", expected_price=95.0, current_price=100.0)
    assert flat == 50
    assert down < flat < up
    for r in (flat, up, down):
        assert _rank_consistent_with_view(r, "NEUTRAL")


def test_derive_defaults_in_band_when_prices_missing():
    assert _rank_consistent_with_view(
        _derive_valuation_rank("POSITIVE", None, None), "POSITIVE"
    )
    assert _rank_consistent_with_view(
        _derive_valuation_rank("NEUTRAL", None, None), "NEUTRAL"
    )
    assert _rank_consistent_with_view(
        _derive_valuation_rank("NEGATIVE", None, None), "NEGATIVE"
    )


# ---------------------------------------------------------------------------
# _resolve_valuation_rank — resolution order
# ---------------------------------------------------------------------------


def test_resolve_prefers_consistent_agent_value():
    rank, src = _resolve_valuation_rank(
        {"valuation_rank": 82}, "POSITIVE",
        expected_price=130.0, current_price=100.0, run_overrides=None,
    )
    assert rank == 82
    assert src == "agent"


def test_resolve_ignores_inconsistent_agent_value():
    # Agent passed a NEGATIVE-band rank but view derived POSITIVE → ignore it.
    rank, src = _resolve_valuation_rank(
        {"valuation_rank": 15}, "POSITIVE",
        expected_price=130.0, current_price=100.0, run_overrides=None,
    )
    assert src != "agent"
    assert _rank_consistent_with_view(rank, "POSITIVE")


def test_resolve_uses_scorecard_midpoint_when_view_matches():
    ro = {
        "_scorecard_rank_low": 70,
        "_scorecard_rank_high": 90,
        "_scorecard_suggested_view": "POSITIVE",
    }
    rank, src = _resolve_valuation_rank(
        {}, "POSITIVE", expected_price=130.0, current_price=100.0, run_overrides=ro,
    )
    assert rank == 80  # midpoint of 70-90
    assert src == "scorecard"


def test_resolve_skips_scorecard_when_view_mismatch():
    # Scorecard voted POSITIVE, but the prob-weighted view derived NEUTRAL.
    ro = {
        "_scorecard_rank_low": 70,
        "_scorecard_rank_high": 90,
        "_scorecard_suggested_view": "POSITIVE",
    }
    rank, src = _resolve_valuation_rank(
        {}, "NEUTRAL", expected_price=103.0, current_price=100.0, run_overrides=ro,
    )
    assert src == "derived_upside"
    assert _rank_consistent_with_view(rank, "NEUTRAL")


def test_resolve_falls_back_to_derivation():
    rank, src = _resolve_valuation_rank(
        {}, "NEGATIVE", expected_price=80.0, current_price=100.0, run_overrides=None,
    )
    assert src == "derived_upside"
    assert _rank_consistent_with_view(rank, "NEGATIVE")


# ---------------------------------------------------------------------------
# Scorecard stash — feeds the resolver
# ---------------------------------------------------------------------------


def test_scorecard_stashes_rank_range_into_run_overrides():
    ro: dict = {}
    _handle_submit_valuation_scorecard(
        {
            "valuation": "POSITIVE", "quality": "POSITIVE", "momentum": "POSITIVE",
            "consensus": "POSITIVE", "risk": "NEUTRAL", "optionality": "POSITIVE",
        },
        symbol="TEST", run_overrides=ro,
    )
    assert ro["_scorecard_suggested_view"] == "POSITIVE"
    assert ro["_scorecard_rank_low"] == 70
    assert ro["_scorecard_rank_high"] == 90


# ---------------------------------------------------------------------------
# finalize_report — never-NULL, view-consistent rank end to end
# ---------------------------------------------------------------------------


# A valid 4-driver set (passes _validate_narrative_drivers): >=2-word names,
# mechanism >=20 chars, signed magnitude, both directions present.
_VALID_DRIVERS = [
    {"name": "Datacenter rev growth", "maps_to": "base_growth", "mechanism": "Datacenter revenue acceleration lifts blended gross margin and operating leverage.", "magnitude_dollar": 12.0, "direction": "up", "source": "filing_opportunities"},
    {"name": "Margin expansion FY27", "maps_to": "margin_y5", "mechanism": "Operating margin expansion from mix shift toward higher-margin software.", "magnitude_dollar": 8.0, "direction": "up", "source": "scenario_assumptions"},
    {"name": "Competitive pricing risk", "maps_to": "margin_y5", "mechanism": "Aggressive competitor pricing compresses ASPs and erodes gross margin materially.", "magnitude_dollar": -10.0, "direction": "down", "source": "filing_risk_factors"},
    {"name": "Demand cyclicality risk", "maps_to": "base_growth", "mechanism": "End-market demand softening reduces unit volumes and fixed-cost absorption.", "magnitude_dollar": -6.0, "direction": "down", "source": "filing_risk_factors"},
]

# Factual synthesis: >=200 chars, >=3 numeric citations, no tone words.
_VALID_QUALITY_NARRATIVE = (
    "Revenue grew 18% to $24.1B over the trailing year while operating margin "
    "expanded 240 bps to 31.5%. Free cash flow rose to $7.7B from $5.2B as capex "
    "intensity held near 8% of revenue. The datacenter segment now contributes "
    "62% of revenue versus 54% two years ago, and net debt stands at $3.1B "
    "against $9.4B of EBITDA."
)


def _finalize_params(**overrides) -> dict:
    base = {
        "target_low": 80.0,
        "target_base": 120.0,
        "target_high": 160.0,
        "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2, "rationale": "x"},
        "conviction_score": 60,
        "thesis": "x" * 40,
        "narrative_sensitivity_drivers": [dict(d) for d in _VALID_DRIVERS],
        "quality_narrative": _VALID_QUALITY_NARRATIVE,
    }
    base.update(overrides)
    return base


def test_finalize_populates_rank_consistent_with_derived_view(monkeypatch):
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")
    # ep = 0.3*160 + 0.5*120 + 0.2*80 = 124 vs 100 → +24% → POSITIVE
    result = _handle_finalize_report(
        _finalize_params(), symbol="TEST", current_price=100.0,
    )
    assert result["reconciliation_ok"] is True
    v = result["verdict"]
    assert v["view"] == "POSITIVE"
    assert v["valuation_rank"] is not None
    assert _rank_consistent_with_view(v["valuation_rank"], "POSITIVE")
    assert v["_valuation_rank_source"] in ("agent", "scorecard", "derived_upside")


def test_finalize_overrides_inconsistent_agent_rank(monkeypatch):
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")
    # Agent submits a NEGATIVE-band rank but the math derives POSITIVE.
    result = _handle_finalize_report(
        _finalize_params(valuation_rank=12), symbol="TEST", current_price=100.0,
    )
    v = result["verdict"]
    assert v["view"] == "POSITIVE"
    assert _rank_consistent_with_view(v["valuation_rank"], "POSITIVE")


def test_finalize_propagates_scorecard_rank(monkeypatch):
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")
    ro = {
        "_scorecard_rank_low": 70,
        "_scorecard_rank_high": 90,
        "_scorecard_suggested_view": "POSITIVE",
    }
    result = _handle_finalize_report(
        _finalize_params(), symbol="TEST", current_price=100.0, run_overrides=ro,
    )
    v = result["verdict"]
    assert v["view"] == "POSITIVE"
    assert v["valuation_rank"] == 80
    assert v["_valuation_rank_source"] == "scorecard"


def test_finalize_legacy_path_populates_rank(monkeypatch):
    monkeypatch.delenv("LA_RECONCILE_VERDICT", raising=False)
    params = {
        "view": "NEGATIVE", "target_base": 80.0, "conviction_score": 43,
        "narrative_sensitivity_drivers": [dict(d) for d in _VALID_DRIVERS],
        "quality_narrative": _VALID_QUALITY_NARRATIVE,
    }
    result = _handle_finalize_report(params, symbol="TEST", current_price=100.0)
    v = result["verdict"]
    assert v["view"] == "NEGATIVE"
    assert v["valuation_rank"] is not None
    assert _rank_consistent_with_view(v["valuation_rank"], "NEGATIVE")


def test_finalize_legacy_keeps_consistent_agent_rank(monkeypatch):
    monkeypatch.delenv("LA_RECONCILE_VERDICT", raising=False)
    params = {
        "view": "POSITIVE", "target_base": 130.0,
        "valuation_rank": 78, "conviction_score": 60,
        "narrative_sensitivity_drivers": [dict(d) for d in _VALID_DRIVERS],
        "quality_narrative": _VALID_QUALITY_NARRATIVE,
    }
    result = _handle_finalize_report(params, symbol="TEST", current_price=100.0)
    assert result["verdict"]["valuation_rank"] == 78

"""
Phase 7.2 — Lead Analyst verdict reconciliation tests.

Covers `_derive_view` (pure function) and `_reconcile_verdict` (the
finalize_report guard that enforces consistency between scenario
prices, probabilities, and expected_price). The guard is what
prevents UBER-style contradictions where view=NEGATIVE ships with
a +50% DCF upside.

The flag-gated `_handle_finalize_report` behavior is tested via a
separate integration path (monkeypatching os.environ for
`LA_RECONCILE_VERDICT`).
"""
from __future__ import annotations

import os
import pytest

from app.engines.analyst_tools import (
    _derive_view,
    _reconcile_verdict,
    _handle_finalize_report,
)


# ---------------------------------------------------------------------------
# _derive_view — pure function, ±10% band
# ---------------------------------------------------------------------------


def test_derive_view_positive_above_band():
    # +15% over current → POSITIVE
    assert _derive_view(expected_price=115.0, current_price=100.0) == "POSITIVE"


def test_derive_view_negative_below_band():
    # -15% below current → NEGATIVE
    assert _derive_view(expected_price=85.0, current_price=100.0) == "NEGATIVE"


def test_derive_view_neutral_inside_band():
    # +5% → NEUTRAL (within ±10%)
    assert _derive_view(expected_price=105.0, current_price=100.0) == "NEUTRAL"
    # -5% → NEUTRAL
    assert _derive_view(expected_price=95.0, current_price=100.0) == "NEUTRAL"


def test_derive_view_band_boundary_exact():
    # Exactly +10% and -10% snap to directional; the band is inclusive at
    # the edges (|pct| >= 0.10 flips direction).
    assert _derive_view(expected_price=110.0, current_price=100.0) == "POSITIVE"
    assert _derive_view(expected_price=90.0, current_price=100.0) == "NEGATIVE"


def test_derive_view_defaults_neutral_on_bad_input():
    assert _derive_view(expected_price=0, current_price=0) == "NEUTRAL"
    assert _derive_view(expected_price=None, current_price=100.0) == "NEUTRAL"  # type: ignore[arg-type]
    assert _derive_view(expected_price=100.0, current_price=None) == "NEUTRAL"  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# _reconcile_verdict — the guard
# ---------------------------------------------------------------------------


def _finalize_extras() -> dict:
    """Fields `_handle_finalize_report` requires that are not the subject here.

    These tests are about view derivation and canonical thesis. They predate
    driver enforcement and the required `quality_narrative`, so they were
    failing on missing fields rather than on the behaviour they assert.
    `_valid_params` is left alone — the `_reconcile_verdict` tests that use it
    do not go through the handler and do not need these.
    """
    return {
        "narrative_sensitivity_drivers": [
            {"name": "Datacenter revenue growth", "direction": "up",
             "maps_to": "base_growth", "magnitude_dollar": 12.0,
             "source": "scenario_delta",
             "mechanism": "Bull models 45% CAGR vs base 32%; +13pp lifts FY27 revenue."},
            {"name": "Pricing pressure on core", "direction": "down",
             "maps_to": "margin_y5", "magnitude_dollar": -8.5,
             "source": "risk_factor",
             "mechanism": "Competitive discounting compresses gross margin ~3pp by FY27."},
            {"name": "Terminal multiple re-rating", "direction": "down",
             "maps_to": "exit_multiple", "magnitude_dollar": -6.0,
             "source": "scenario_delta",
             "mechanism": "Exit multiple reverts from 22x toward the 18x peer median."},
            {"name": "Operating leverage on opex", "direction": "up",
             "maps_to": "margin_y5", "magnitude_dollar": 5.5,
             "source": "scenario_delta",
             "mechanism": "Opex grows 4% against 9% revenue growth, adding 200bps to margin."},
        ],
        "quality_narrative": (
            "Revenue grew from $52.9B to $64.7B over three years while operating "
            "margin moved 41.2% to 44.8%. Capex rose to $19.4B, absorbing most of "
            "the 1.8x increase in group capital spend. Buybacks returned $12.1B "
            "against $28.6B of free cash flow. Management met or exceeded revenue "
            "guidance in 7 of the last 8 quarters."
        ),
        "methodology_used": ["dcf"],
        "explanation_short": "Test summary.",
        "variant_perception": "Consensus underweights datacenter durability.",
    }


def _valid_params(**overrides):
    """Helper: a submission that passes all reconciler rules."""
    base = {
        "target_low": 80.0,
        "target_base": 120.0,
        "target_high": 160.0,
        "scenario_probabilities": {
            "bull": 0.3, "base": 0.5, "bear": 0.2, "rationale": "balanced",
        },
        # Server computes ep = 0.3*160 + 0.5*120 + 0.2*80 = 124 (no agent submission)
    }
    base.update(overrides)
    return base


def test_reconcile_valid_submission_passes():
    result = _reconcile_verdict(_valid_params(), current_price=100.0)
    assert result["ok"] is True
    assert result["errors"] == []
    assert result["expected_price_computed"] == pytest.approx(124.0, abs=0.01)
    # ep 124 vs current 100 → +24% → POSITIVE
    assert result["derived_view"] == "POSITIVE"


def test_uber_case_pre_fix_now_reconciles_to_positive():
    """UBER production: target_base=105, current=70, probs bias bull.

    Under the old system the agent could ship view=NEGATIVE with this
    data. Under the new contract, server-computed expected_price works
    out above current → view derives POSITIVE. The NEGATIVE label is
    impossible to produce for these inputs.
    """
    params = {
        "target_low": 35.0,
        "target_base": 105.0,
        "target_high": 130.0,
        "scenario_probabilities": {
            "bull": 0.4, "base": 0.4, "bear": 0.2, "rationale": "thesis",
        },
        # Server computes ep = 0.4*130 + 0.4*105 + 0.2*35 = 101
    }
    result = _reconcile_verdict(params, current_price=70.0)
    assert result["ok"] is True
    assert result["expected_price_computed"] == pytest.approx(101.0, abs=0.01)
    # ep 101 vs current 70 → +44% → POSITIVE (NOT NEGATIVE)
    assert result["derived_view"] == "POSITIVE"


def test_uber_case_legitimately_bearish_with_bear_skew():
    """Same prices, heavy bear weighting → expected < current → NEGATIVE.

    The agent CAN produce a bearish verdict — they just have to pay for
    it via probabilities. This is the correct way to express bearishness.
    """
    params = {
        "target_low": 35.0,
        "target_base": 105.0,
        "target_high": 130.0,
        "scenario_probabilities": {
            "bull": 0.10, "base": 0.30, "bear": 0.60, "rationale": "bear",
        },
        # ep = 0.10*130 + 0.30*105 + 0.60*35 = 65.5
    }
    result = _reconcile_verdict(params, current_price=70.0)
    assert result["ok"] is True
    # ep 65.5 vs current 70 → -6.4% → NEUTRAL (inside ±10% band)
    assert result["derived_view"] == "NEUTRAL"

    # Skew harder — make it genuinely bear
    params["scenario_probabilities"] = {
        "bull": 0.05, "base": 0.25, "bear": 0.70, "rationale": "deep bear",
    }
    # ep = 0.05*130 + 0.25*105 + 0.70*35 = 57.25
    result = _reconcile_verdict(params, current_price=70.0)
    assert result["ok"] is True
    assert result["derived_view"] == "NEGATIVE"  # -18% below current


def test_reconcile_probabilities_must_sum_to_one():
    p = _valid_params(scenario_probabilities={
        "bull": 0.3, "base": 0.3, "bear": 0.3, "rationale": "broken",
    })
    result = _reconcile_verdict(p, current_price=100.0)
    assert result["ok"] is False
    assert any("must sum to 1.0" in e for e in result["errors"])


def test_reconcile_price_ordering_violation():
    # target_low > target_base
    p = _valid_params(target_low=150.0)  # > target_base 120
    result = _reconcile_verdict(p, current_price=100.0)
    assert result["ok"] is False
    assert any("target_low <= target_base" in e for e in result["errors"])


def test_reconcile_expected_price_submitted_by_agent_is_ignored():
    """Agent may still submit expected_price for backward compat — server
    computes the authoritative value and ignores the agent's."""
    p = _valid_params()
    p["expected_price"] = 999.0  # garbage agent submission
    result = _reconcile_verdict(p, current_price=100.0)
    assert result["ok"] is True
    # Server-computed ep from probs+prices = 124, NOT 999
    assert result["expected_price_computed"] == pytest.approx(124.0, abs=0.01)


def test_reconcile_missing_required_fields():
    # No scenario_probabilities at all
    params = {
        "target_low": 80.0, "target_base": 120.0, "target_high": 160.0,
    }
    result = _reconcile_verdict(params, current_price=100.0)
    assert result["ok"] is False
    assert any("Missing required fields" in e for e in result["errors"])
    assert any("scenario_probabilities" in e for e in result["errors"])


def test_reconcile_numeric_coercion_from_strings():
    # Claude sometimes stringifies numbers — must coerce, not crash.
    p = _valid_params()
    p["target_low"] = "80"   # type: ignore[assignment]
    p["target_base"] = "120"   # type: ignore[assignment]
    result = _reconcile_verdict(p, current_price=100.0)
    assert result["ok"] is True


# ---------------------------------------------------------------------------
# _handle_finalize_report — flag behavior
# ---------------------------------------------------------------------------


def test_handle_finalize_legacy_mode_passes_through(monkeypatch):
    """With flag off, handler returns params verbatim; legacy behavior."""
    monkeypatch.delenv("LA_RECONCILE_VERDICT", raising=False)
    params = {"view": "NEGATIVE", "target_base": 105.0, "conviction_score": 43,
              **_finalize_extras()}
    result = _handle_finalize_report(params, symbol="UBER", current_price=70.0)
    assert result["reconciliation_ok"] is True
    assert result["verdict"]["view"] == "NEGATIVE"  # NOT derived; verbatim


def test_handle_finalize_flag_on_derives_view_and_overrides_agent(monkeypatch):
    """With flag on, the agent's view is ignored and derived from expected_price."""
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")
    params = {
        "view": "NEGATIVE",  # agent tries to force NEGATIVE
        "target_low": 35.0, "target_base": 105.0, "target_high": 130.0,
        "scenario_probabilities": {
            "bull": 0.4, "base": 0.4, "bear": 0.2, "rationale": "bullish",
        },
        "conviction_score": 43,
        "thesis": "…",
        **_finalize_extras(),
    }
    result = _handle_finalize_report(params, symbol="UBER", current_price=70.0)
    assert result["reconciliation_ok"] is True
    assert result["verdict"]["view"] == "POSITIVE"  # derived, overrides agent
    assert result["verdict"]["_forced_view_override"] is True
    assert result["verdict"]["_agent_submitted_view"] == "NEGATIVE"
    # expected_price is computed server-side, not from agent input
    assert result["verdict"]["expected_price"] == pytest.approx(101.0, abs=0.01)


def test_handle_finalize_flag_on_rejects_bad_submission(monkeypatch):
    """With flag on, missing fields produce a reconciliation failure."""
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")
    params = {"view": "NEGATIVE", "target_base": 105.0, "conviction_score": 43,
              **_finalize_extras()}
    result = _handle_finalize_report(params, symbol="UBER", current_price=70.0)
    assert result["reconciliation_ok"] is False
    assert result["errors"], "expected at least one error"
    assert result["instruction"], "must include retry instruction for the agent"
    assert result["last_attempt"] == params


# ---------------------------------------------------------------------------
# Phase 7.2b — Deterministic scenario triad tests
# ---------------------------------------------------------------------------


def test_run_custom_dcf_triad_schema_registered():
    """Regression: ensure run_custom_dcf exposes the return_triad parameter."""
    from app.engines.analyst_tools import get_analyst_tool_definitions

    tools = {t["name"]: t for t in get_analyst_tool_definitions()}
    dcf_props = tools["run_custom_dcf"]["input_schema"]["properties"]
    assert "return_triad" in dcf_props, (
        "run_custom_dcf must expose return_triad for Phase 7.2b deterministic scenarios"
    )
    assert dcf_props["return_triad"]["type"] == "boolean"


def test_canonical_targets_ordering_from_triad():
    """Helper: when three scenarios have clean prices, canonical_targets must be
    ordered bear → base → bull.

    Uses the handler's own sorting logic with a synthesized triad. Because
    _project_scenario requires a historical dict + DB access, the deeper
    scenario-consistency test lives in integration (smoke script against a
    seeded symbol). Here we validate the sort invariant on a dummy result.
    """
    # Simulate the sort block from _handle_run_custom_dcf
    triad_prices = {"bear": 45.0, "base": 80.0, "bull": 120.0}
    vals = sorted(
        [triad_prices["bear"], triad_prices["base"], triad_prices["bull"]]
    )
    canonical = {
        "target_low": vals[0], "target_base": vals[1], "target_high": vals[2],
    }
    assert canonical["target_low"] <= canonical["target_base"] <= canonical["target_high"]
    # And for the happy-path scenario where bull > base > bear as expected:
    assert canonical == {"target_low": 45.0, "target_base": 80.0, "target_high": 120.0}


# ---------------------------------------------------------------------------
# Phase 7.2c — Segment-weighted triad tests
# ---------------------------------------------------------------------------
#
# The segment triad uses `_compute_segment_triad` which reaches into
# `company_segments` via `get_segment_historicals` +
# `get_segment_history_multi_period`. We monkeypatch those to avoid needing
# a real DB — the function is pure projection logic once data is loaded.


def test_per_segment_cagr_from_history_handles_multiperiod():
    """Helper: multi-period history → {segment_name: cagr}."""
    from app.engines.analyst_tools import _per_segment_cagr_from_history
    segs_hist = {
        "2021-12-31": [{"name": "Mobility", "revenue": 100.0}, {"name": "Delivery", "revenue": 40.0}],
        "2022-12-31": [{"name": "Mobility", "revenue": 120.0}, {"name": "Delivery", "revenue": 52.0}],
        "2023-12-31": [{"name": "Mobility", "revenue": 144.0}, {"name": "Delivery", "revenue": 60.0}],
    }
    cagrs = _per_segment_cagr_from_history(segs_hist)
    # Mobility: 100 → 144 over 2 yrs = 20% CAGR
    assert cagrs["Mobility"] == pytest.approx(0.20, abs=0.01)
    # Delivery: 40 → 60 over 2 yrs ≈ 22.5%
    assert cagrs["Delivery"] == pytest.approx(0.2247, abs=0.01)


def test_per_segment_cagr_empty_history_returns_empty_dict():
    from app.engines.analyst_tools import _per_segment_cagr_from_history
    assert _per_segment_cagr_from_history({}) == {}
    assert _per_segment_cagr_from_history({"2024-12-31": [{"name": "X", "revenue": 10}]}) == {}


def test_compute_segment_triad_returns_none_when_fewer_than_two_segments(monkeypatch):
    """Fallback path: single-segment symbol → triad is None; caller falls
    back to aggregate. Pure-play names shouldn't trigger SOTP."""
    from app.engines import analyst_tools

    def _fake_historicals(symbol, conn, axis="product"):
        return [{"name": "Solo", "current_revenue": 1000.0, "fraction_of_revenue": 1.0}]

    monkeypatch.setattr(
        "app.engines.segment_engine.get_segment_historicals", _fake_historicals,
    )
    consolidated = {"shares_outstanding": 1000.0, "ebitda_margin_avg": 0.2}
    result = analyst_tools._compute_segment_triad(
        symbol="X", dcf_assumptions={}, wacc=0.09, wacc_curve_bps=None,
        conn=None, consolidated_hist=consolidated,
    )
    assert result is None


def test_compute_segment_triad_returns_none_when_shares_missing(monkeypatch):
    from app.engines import analyst_tools

    monkeypatch.setattr(
        "app.engines.segment_engine.get_segment_historicals",
        lambda s, c, axis="product": [
            {"name": "A", "current_revenue": 100.0},
            {"name": "B", "current_revenue": 100.0},
        ],
    )
    # shares_outstanding = 0 → can't divide → None
    result = analyst_tools._compute_segment_triad(
        symbol="X", dcf_assumptions={}, wacc=0.09, wacc_curve_bps=None,
        conn=None, consolidated_hist={"shares_outstanding": 0},
    )
    assert result is None


def test_compute_segment_triad_builds_ordered_triad_with_two_segments(monkeypatch):
    """Happy path: two segments → triad produces bear < base < bull by the
    underlying scenario archetype in _project_scenario."""
    from app.engines import analyst_tools

    monkeypatch.setattr(
        "app.engines.segment_engine.get_segment_historicals",
        lambda s, c, axis="product": [
            {
                "name": "Mobility", "current_revenue": 20_000.0,
                "fraction_of_revenue": 0.6, "ebitda_margin": 0.30,
            },
            {
                "name": "Delivery", "current_revenue": 13_000.0,
                "fraction_of_revenue": 0.4, "ebitda_margin": 0.08,
            },
        ],
    )
    monkeypatch.setattr(
        "app.engines.segment_engine.get_segment_history_multi_period",
        lambda s, c, n_periods=5, axis="product": {
            "2022-12-31": [
                {"name": "Mobility", "revenue": 14_000.0},
                {"name": "Delivery", "revenue": 10_000.0},
            ],
            "2023-12-31": [
                {"name": "Mobility", "revenue": 20_000.0},
                {"name": "Delivery", "revenue": 13_000.0},
            ],
        },
    )

    consolidated = {
        "shares_outstanding": 2_000.0,
        "ebitda_margin_avg": 0.20,
        "capex_pct_rev_avg": 0.04,
        "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21,
        "rev_cagr_5y": 0.10,
        "rev_std_dev": 0.05,
        "net_debt": 1000.0,
    }
    triad = analyst_tools._compute_segment_triad(
        symbol="UBER", dcf_assumptions={}, wacc=0.09, wacc_curve_bps=None,
        conn=None, consolidated_hist=consolidated,
    )
    assert triad is not None, "Expected triad to materialise with 2 segments"
    for scen in ("bear", "base", "bull"):
        assert isinstance(triad[scen]["implied_price"], (int, float))
        assert triad[scen]["implied_price"] > 0
        assert len(triad[scen]["segments"]) == 2
    # Monotonicity: _project_scenario archetype deltas should put bear<base<bull.
    assert triad["bear"]["implied_price"] <= triad["base"]["implied_price"] <= triad["bull"]["implied_price"]


# ---------------------------------------------------------------------------
# Phase 7.4 — Blended multi-method triad tests
# ---------------------------------------------------------------------------


def _dcf_triad_fixture(bear: float, base: float, bull: float) -> dict:
    """Shape that `_compute_aggregate_triad` or `_compute_segment_triad` would
    return — what the new blended-triad helper consumes."""
    return {
        "bear": {"implied_price": bear, "rev_cagr": -0.02, "margin_y5": 0.10, "ev": 1e9},
        "base": {"implied_price": base, "rev_cagr": 0.05,  "margin_y5": 0.12, "ev": 1.2e9},
        "bull": {"implied_price": bull, "rev_cagr": 0.15,  "margin_y5": 0.15, "ev": 1.5e9},
    }


def test_blended_triad_anchors_base_to_blended_target():
    """Happy path: DCF triad (bear=60/base=80/bull=120) + blended target $100
    → canonical triad anchors base to 100, scales bull/bear proportionally.
    Bear = 100 * (60/80) = 75; Bull = 100 * (120/80) = 150."""
    from app.engines.analyst_tools import _compute_blended_scenario_triad
    dcf = _dcf_triad_fixture(60.0, 80.0, 120.0)
    out = _compute_blended_scenario_triad(dcf_triad=dcf, blended_target=100.0)
    assert out is not None
    assert out["base"]["implied_price"] == pytest.approx(100.0, abs=0.01)
    assert out["bear"]["implied_price"] == pytest.approx(75.0, abs=0.01)
    assert out["bull"]["implied_price"] == pytest.approx(150.0, abs=0.01)
    # Preserves dispersion ratio signal
    assert "scale_ratio" in out["bear"]
    assert "scale_ratio" in out["bull"]


def test_blended_triad_uses_dispersion_band_when_dcf_broken():
    """DCF collapsed (base=0.01, TSLA-style) + blended=$50 → fallback to
    sector-typical ±25% bands. Bear=37.50, base=50, bull=62.50."""
    from app.engines.analyst_tools import _compute_blended_scenario_triad
    dcf_broken = _dcf_triad_fixture(0.001, 0.01, 20.0)
    out = _compute_blended_scenario_triad(dcf_triad=dcf_broken, blended_target=50.0)
    assert out is not None
    assert out["base"]["implied_price"] == pytest.approx(50.0, abs=0.01)
    assert out["bear"]["implied_price"] == pytest.approx(37.50, abs=0.01)
    assert out["bull"]["implied_price"] == pytest.approx(62.50, abs=0.01)
    # Fallback-source labelling so downstream can tell the DCF was excluded
    assert out["bear"]["source"] == "blended_minus_25pct_dispersion"
    assert out["bull"]["source"] == "blended_plus_25pct_dispersion"


def test_blended_triad_uses_dispersion_band_when_blended_way_above_dcf():
    """Also fallback when blended is >3× the DCF base (severe disagreement)."""
    from app.engines.analyst_tools import _compute_blended_scenario_triad
    dcf = _dcf_triad_fixture(20.0, 30.0, 40.0)
    # blended $100 is 3.3× dcf_base — trips the reliability gate
    out = _compute_blended_scenario_triad(dcf_triad=dcf, blended_target=100.0)
    assert out is not None
    assert out["base"]["implied_price"] == pytest.approx(100.0, abs=0.01)
    # Dispersion fallback rather than scaled DCF
    assert out["bear"]["source"] == "blended_minus_25pct_dispersion"
    assert out["bull"]["source"] == "blended_plus_25pct_dispersion"


def test_blended_triad_returns_none_when_blended_target_missing():
    """No blended target → helper returns None; caller falls back to
    segment_weighted / aggregate_dcf."""
    from app.engines.analyst_tools import _compute_blended_scenario_triad
    dcf = _dcf_triad_fixture(60.0, 80.0, 120.0)
    assert _compute_blended_scenario_triad(dcf_triad=dcf, blended_target=None) is None
    assert _compute_blended_scenario_triad(dcf_triad=dcf, blended_target=0) is None


def test_blended_triad_returns_none_when_dcf_triad_malformed():
    from app.engines.analyst_tools import _compute_blended_scenario_triad
    # Missing a scenario
    bad = {"bear": {"implied_price": 50}, "base": {"implied_price": 80}}
    assert _compute_blended_scenario_triad(dcf_triad=bad, blended_target=100.0) is None
    # Zero price
    zero = _dcf_triad_fixture(50.0, 0.0, 120.0)
    assert _compute_blended_scenario_triad(dcf_triad=zero, blended_target=100.0) is None


def test_forward_pe_triad_builds_20pct_derating_15pct_rerating_band():
    """Sector_bypass path: Forward P/E-only triad uses typical bank re-/derating
    bands of -20% bear, +15% bull."""
    from app.engines.analyst_tools import _compute_forward_pe_triad
    out = _compute_forward_pe_triad({"implied_price": 100.0})
    assert out is not None
    assert out["base"]["implied_price"] == pytest.approx(100.0, abs=0.01)
    assert out["bear"]["implied_price"] == pytest.approx(80.0, abs=0.01)
    assert out["bull"]["implied_price"] == pytest.approx(115.0, abs=0.01)
    assert out["bear"]["source"] == "forward_pe_minus_20pct_derating"
    assert out["base"]["source"] == "forward_pe"
    assert out["bull"]["source"] == "forward_pe_plus_15pct_rerating"


def test_forward_pe_triad_returns_none_on_missing_input():
    from app.engines.analyst_tools import _compute_forward_pe_triad
    assert _compute_forward_pe_triad(None) is None
    assert _compute_forward_pe_triad({}) is None
    assert _compute_forward_pe_triad({"implied_price": 0}) is None
    assert _compute_forward_pe_triad({"implied_price": None}) is None


def test_compute_segment_triad_uses_per_segment_margin_when_available(monkeypatch):
    """Phase 7.2c design goal: when get_segment_historicals emits
    per-segment ebitda_margin, the triad should use those — not the
    consolidated margin. Verify by running twice with different per-segment
    margins and confirming the output price differs materially."""
    from app.engines import analyst_tools

    def _segs(margin_a: float, margin_b: float):
        def _impl(s, c, axis="product"):
            return [
                {"name": "A", "current_revenue": 10_000.0, "ebitda_margin": margin_a},
                {"name": "B", "current_revenue": 10_000.0, "ebitda_margin": margin_b},
            ]
        return _impl

    monkeypatch.setattr(
        "app.engines.segment_engine.get_segment_history_multi_period",
        lambda s, c, n_periods=5, axis="product": {},
    )
    consolidated = {
        "shares_outstanding": 1_000.0,
        "ebitda_margin_avg": 0.15,
        "capex_pct_rev_avg": 0.04,
        "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21,
        "rev_cagr_5y": 0.10,
        "rev_std_dev": 0.05,
    }

    # Low-margin case: both segments at 10%
    monkeypatch.setattr(
        "app.engines.segment_engine.get_segment_historicals",
        _segs(0.10, 0.10),
    )
    t_low = analyst_tools._compute_segment_triad(
        "SYM", {}, 0.09, None, None, consolidated,
    )

    # High-margin case: both segments at 35%
    monkeypatch.setattr(
        "app.engines.segment_engine.get_segment_historicals",
        _segs(0.35, 0.35),
    )
    t_high = analyst_tools._compute_segment_triad(
        "SYM", {}, 0.09, None, None, consolidated,
    )

    assert t_low is not None and t_high is not None
    # Higher margins → higher implied price, with sizeable difference.
    assert t_high["base"]["implied_price"] > t_low["base"]["implied_price"] * 1.5


# ---------------------------------------------------------------------------
# Phase 7.10a — canonical thesis rewriting when derived view != agent view
# ---------------------------------------------------------------------------


def test_build_canonical_thesis_leads_with_view_and_math():
    from app.engines.analyst_tools import _build_canonical_thesis

    thesis = _build_canonical_thesis(
        view="NEGATIVE",
        expected_price=180.0,
        current_price=210.0,
        target_low=160.0,
        target_base=195.0,
        target_high=235.0,
        probs={"bull": 0.2, "base": 0.5, "bear": 0.3},
    )
    # Headline leads with view + math anchor
    assert thesis.startswith("NEGATIVE")
    # The lead now cites the BASE CASE from a consistent method, not the
    # probability-weighted expected price. That figure was a weighted average
    # across scenarios of a number that was itself a weighted blend of
    # methods, and once the triad was re-anchored to one method the old
    # sentence printed that method's base case under the words "our
    # probability-weighted expected price" — wrong, not merely stale.
    assert "$195.00" in thesis
    assert "-7.1" in thesis  # (195-210)/210 ≈ -7.1%, the base case vs price
    assert "overvalued" in thesis.lower()


def test_build_canonical_thesis_includes_per_scenario_catalysts():
    from app.engines.analyst_tools import _build_canonical_thesis

    psa = {
        "bull": {"catalyst": "FSD unsupervised approval Q4 2026"},
        "base": {"catalyst": "Model 2 launch + Energy 30% CAGR"},
        "bear": {"catalyst": "FSD delay past 2028 + China share loss"},
    }
    thesis = _build_canonical_thesis(
        view="NEUTRAL",
        expected_price=400.0,
        current_price=420.0,
        target_low=250.0,
        target_base=400.0,
        target_high=550.0,
        probs={"bull": 0.3, "base": 0.45, "bear": 0.25},
        per_scenario_assumptions=psa,
    )
    # Multiline form with catalysts
    assert "FSD unsupervised approval" in thesis
    assert "Model 2 launch" in thesis
    assert "FSD delay past 2028" in thesis
    # Probabilities as percentages
    assert "30%" in thesis or "30 %" in thesis
    assert "45%" in thesis or "45 %" in thesis


def test_build_canonical_thesis_graceful_when_math_missing():
    from app.engines.analyst_tools import _build_canonical_thesis

    # Only view + partial data — should not crash
    thesis = _build_canonical_thesis(
        view="POSITIVE",
        expected_price=None,
        current_price=None,
        target_low=None,
        target_base=None,
        target_high=None,
        probs=None,
    )
    assert "POSITIVE" in thesis
    assert "attractively" in thesis.lower()


def test_finalize_report_flags_view_override_and_attaches_canonical(monkeypatch):
    """Phase 7.23: when the reconciler overrides the agent's view, the
    finalize_report handler no longer rewrites `thesis` inline — that's
    the narrative composer's job (see narrative_composer.py). This test
    verifies the observability contract: `_forced_view_override=True` is
    set, the agent's draft is preserved in `_thesis_finalize_draft`, and
    the deterministic `thesis_canonical` is attached for the composer's
    fallback path.
    """
    import os
    from app.engines import analyst_tools

    # Make sure reconciliation is enabled
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")

    # Force _reconcile_enabled to return True without relying on env var
    # timing (settings may be cached)
    monkeypatch.setattr(analyst_tools, "_reconcile_enabled", lambda: True)

    # Agent asserts POSITIVE but the prices produce expected ~$87 vs $100 spot
    # → derived = NEGATIVE. Scenario prob-weighted: 0.15*150 + 0.45*90 + 0.40*60
    #   = 22.5 + 40.5 + 24 = $87.0. Pct: -13% → NEGATIVE.
    agent_draft_thesis = "We see XYZ as POSITIVE — the multiple is compelling."
    params = {
        "target_low": 60.0,
        "target_base": 90.0,
        "target_high": 150.0,
        "scenario_probabilities": {"bull": 0.15, "base": 0.45, "bear": 0.40},
        "view": "POSITIVE",  # agent's (wrong) assertion
        "thesis": agent_draft_thesis,
        "conviction_score": 55,
        **_finalize_extras(),
    }

    result = analyst_tools._handle_finalize_report(
        params, current_price=100.0, symbol="XYZ",
    )
    assert result["ok"] is True
    v = result["verdict"]
    assert v["view"] == "NEGATIVE"
    # Observability flag stays set so downstream can log / count overrides.
    assert v.get("_forced_view_override") is True
    # Phase 7.23: finalize_report no longer rewrites `thesis` inline. The
    # agent's draft is preserved here as `_thesis_finalize_draft`; the
    # `narrative_composer.generate_final_narrative()` call made later in
    # `run_lead_analyst` is what regenerates the published prose.
    assert v["thesis"] == agent_draft_thesis
    assert v.get("_thesis_finalize_draft") == agent_draft_thesis
    # Deterministic canonical is attached for the composer's fallback path.
    assert v.get("thesis_canonical", "").startswith("NEGATIVE")


def test_finalize_report_canonical_thesis_attached_even_without_override(monkeypatch):
    """thesis_canonical should always be present (for UI use), even when
    the agent's view aligned with derived and no rewrite happened."""
    from app.engines import analyst_tools

    monkeypatch.setattr(analyst_tools, "_reconcile_enabled", lambda: True)

    # Agent says NEGATIVE, math also produces NEGATIVE → no override
    params = {
        "target_low": 60.0,
        "target_base": 90.0,
        "target_high": 150.0,
        "scenario_probabilities": {"bull": 0.15, "base": 0.45, "bear": 0.40},
        "view": "NEGATIVE",
        "thesis": "Overvalued due to compressed margins.",
        "conviction_score": 55,
        **_finalize_extras(),
    }
    result = analyst_tools._handle_finalize_report(
        params, current_price=100.0, symbol="XYZ",
    )
    assert result["ok"] is True
    v = result["verdict"]
    assert v["view"] == "NEGATIVE"
    assert v.get("_forced_view_override") is not True
    # Free-form thesis preserved
    assert v["thesis"] == "Overvalued due to compressed margins."
    # But canonical is still attached for UI flexibility
    assert "thesis_canonical" in v
    assert v["thesis_canonical"].startswith("NEGATIVE")


# ---------------------------------------------------------------------------
# F8 — _handle_finalize_report merges Stage 2 bundle into per_scenario_assumptions
# ---------------------------------------------------------------------------


def test_f8_merges_stage2_bundle_when_agent_strips_multiples(monkeypatch):
    """COST/KO root cause: agent's finalize echo strips forward_pe / peer_multiples /
    optionality from per_scenario_assumptions even though propose_scenarios stored
    them in run_overrides. Without the merge, persisted per_scenario_assumptions
    carries only [catalyst, growth_cagr, margin_y5, rationale,
    wacc_risk_premium_bps] — and numeric_consistency has no candidate refs for
    prose like '45x NTM multiple', '24x forward P/E'. The merge restores the
    full Phase 7.6 contract.
    """
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")

    # Full Stage 2 bundles (what propose_scenarios stored)
    run_overrides = {
        "scenario_bear": {
            "catalyst": "Comp deceleration to 3% and consumer slowdown",
            "growth_cagr": 0.04,
            "margin_y5": 0.08,
            "rationale": "Multiple compresses to 35x as comp growth slows.",
            "wacc_risk_premium_bps": 100,
            "forward_pe": {
                "mode": "custom",
                "multiple": 35.0,
                "rationale": "Bear-case multiple anchored by historical recession lows.",
                "evidence_citations": ["historical_pe_recession_low"],
            },
            "peer_multiples": {
                "mode": "custom",
                "ev_ebitda_multiple": 18.0,
                "rationale": "Peer median floor under stress.",
            },
        },
        "scenario_base": {
            "catalyst": "Steady international expansion",
            "growth_cagr": 0.06,
            "margin_y5": 0.10,
            "rationale": "Base case at 45x NTM multiple — premium to sector justified.",
            "wacc_risk_premium_bps": 0,
            "forward_pe": {
                "mode": "custom",
                "multiple": 45.0,
                "rationale": "Custom premium to sector reflects structural moat.",
                "evidence_citations": ["sector_pe_premium_history"],
            },
            "peer_multiples": {
                "mode": "auto_approved",
                "rationale": "Use sector median.",
            },
        },
        "scenario_bull": {
            "catalyst": "FY27 fee hike + multiple expansion",
            "growth_cagr": 0.08,
            "margin_y5": 0.11,
            "rationale": "Multiple expansion to 52x as comp growth accelerates.",
            "wacc_risk_premium_bps": -50,
            "forward_pe": {
                "mode": "custom",
                "multiple": 52.0,
                "rationale": "Bull-case re-rating supported by historical peaks.",
                "evidence_citations": ["sector_peak_multiple_5y"],
            },
            "peer_multiples": {
                "mode": "auto_approved",
                "rationale": "Use sector median.",
            },
        },
    }

    # Agent's finalize_report params — stripped per_scenario_assumptions (the bug shape)
    stripped_psa = {
        scen: {
            "catalyst": run_overrides[f"scenario_{scen}"]["catalyst"],
            "growth_cagr": run_overrides[f"scenario_{scen}"]["growth_cagr"],
            "margin_y5": run_overrides[f"scenario_{scen}"]["margin_y5"],
            "rationale": run_overrides[f"scenario_{scen}"]["rationale"],
            "wacc_risk_premium_bps": run_overrides[f"scenario_{scen}"]["wacc_risk_premium_bps"],
        }
        for scen in ("bear", "base", "bull")
    }
    params = {
        "view": "NEUTRAL",
        "target_low": 769.0, "target_base": 1019.0, "target_high": 1175.0,
        "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2, "rationale": "balanced"},
        "conviction_score": 55,
        "quality_narrative": _finalize_extras()["quality_narrative"],
        "thesis": "COST trades at a structural premium with steady comps.",
        "per_scenario_assumptions": stripped_psa,
        "narrative_sensitivity_drivers": [
            {"name": "Comp growth comp algo", "maps_to": "base_growth", "mechanism": "Comp growth deceleration impacts gross margin and SG&A leverage materially.", "magnitude_dollar": 80.0, "direction": "up", "source": "scenario_assumptions"},
            {"name": "Membership fee hike FY27", "maps_to": "margin_y5", "mechanism": "Annual fee increase to $130 lifts membership revenue and operating margin.", "magnitude_dollar": 60.0, "direction": "up", "source": "filing_opportunities"},
            {"name": "International unit growth", "maps_to": "base_growth", "mechanism": "International new-warehouse openings expand square footage and capture new markets.", "magnitude_dollar": 40.0, "direction": "up", "source": "filing_opportunities"},
            {"name": "Consumer slowdown risk", "maps_to": "base_growth", "mechanism": "Recession-driven trade-down in discretionary categories compresses comp growth and margin.", "magnitude_dollar": -120.0, "direction": "down", "source": "filing_risk_factors"},
        ],
    }

    result = _handle_finalize_report(
        params, symbol="COST", current_price=1019.0,
        run_overrides=run_overrides,
    )
    assert result["reconciliation_ok"] is True, result.get("errors")
    persisted_psa = result["verdict"]["per_scenario_assumptions"]
    # Each scenario must retain BOTH the narrative keys AND the multiple blocks.
    for scen in ("bear", "base", "bull"):
        bundle = persisted_psa[scen]
        # Narrative fields preserved
        assert "catalyst" in bundle
        assert "growth_cagr" in bundle
        # Phase 7.6 multiples merged in from Stage 2
        assert "forward_pe" in bundle, (
            f"{scen}.forward_pe missing — F8 merge broke or didn't fire"
        )
        assert isinstance(bundle["forward_pe"], dict)
        assert "multiple" in bundle["forward_pe"] or bundle["forward_pe"].get("mode") == "auto_approved"
        assert "peer_multiples" in bundle
    # Specifically: bear=35, base=45, bull=52 from prose match the persisted multiples.
    assert persisted_psa["bear"]["forward_pe"]["multiple"] == 35.0
    assert persisted_psa["base"]["forward_pe"]["multiple"] == 45.0
    assert persisted_psa["bull"]["forward_pe"]["multiple"] == 52.0


def test_f8_recorded_bundle_wins_over_a_divergent_agent_echo(monkeypatch):
    """The recorded Stage 2 bundle wins; a divergent finalize echo is dropped
    and flagged as drift.

    This reverses the original F8 contract, which let a finalize echo override
    the Stage 2 multiple on the theory that the agent was refining it. At
    finalize there is no way to tell a refinement from a mistyped number, and
    a multiple that never went through `run_scenario_valuation` yields a price
    that corresponds to no computed valuation — the incoherence the numerics
    backfill exists to remove. An agent that genuinely wants a different
    multiple has to re-run the valuation tool with it.

    The divergence is not silently discarded: it lands in `_agent_echo_drift`,
    which measures how well the agent tracked its own tool output.
    """
    monkeypatch.setenv("LA_RECONCILE_VERDICT", "1")
    run_overrides = {
        "scenario_bear": {
            "catalyst": "Comp deceleration", "growth_cagr": 0.04, "margin_y5": 0.08,
            "rationale": "x" * 60, "wacc_risk_premium_bps": 100,
            "forward_pe": {"mode": "custom", "multiple": 30.0, "rationale": "stage2-bear"},
        },
        "scenario_base": {
            "catalyst": "Steady", "growth_cagr": 0.06, "margin_y5": 0.10,
            "rationale": "x" * 60, "wacc_risk_premium_bps": 0,
            "forward_pe": {"mode": "custom", "multiple": 40.0, "rationale": "stage2-base"},
        },
        "scenario_bull": {
            "catalyst": "Re-rating", "growth_cagr": 0.08, "margin_y5": 0.11,
            "rationale": "x" * 60, "wacc_risk_premium_bps": -50,
            "forward_pe": {"mode": "custom", "multiple": 50.0, "rationale": "stage2-bull"},
        },
    }
    # Agent echoes a refined base-case multiple in finalize
    params = {
        "target_low": 100.0, "target_base": 200.0, "target_high": 300.0,
        "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2, "rationale": "x"},
        "conviction_score": 55,
        "quality_narrative": _finalize_extras()["quality_narrative"],
        "thesis": "x" * 50,
        "per_scenario_assumptions": {
            "base": {
                "catalyst": "Steady", "growth_cagr": 0.06, "margin_y5": 0.10,
                "rationale": "x" * 60, "wacc_risk_premium_bps": 0,
                "forward_pe": {"mode": "custom", "multiple": 42.0, "rationale": "refined-in-finalize"},
            },
        },
        "narrative_sensitivity_drivers": [
            {"name": "Driver one alpha", "maps_to": "base_growth", "mechanism": "First mechanism description with at least twenty characters of detail.", "magnitude_dollar": 5.0, "direction": "up", "source": "scenario_assumptions"},
            {"name": "Driver two beta", "maps_to": "margin_y5", "mechanism": "Second mechanism description with at least twenty characters of detail.", "magnitude_dollar": 4.0, "direction": "up", "source": "scenario_assumptions"},
            {"name": "Driver three gamma", "maps_to": "exit_multiple", "mechanism": "Third mechanism description with at least twenty characters of detail.", "magnitude_dollar": -3.0, "direction": "down", "source": "filing_risk_factors"},
            {"name": "Driver four delta", "maps_to": "wacc", "mechanism": "Fourth mechanism description with at least twenty characters of detail.", "magnitude_dollar": -2.0, "direction": "down", "source": "filing_risk_factors"},
        ],
    }
    result = _handle_finalize_report(
        params, symbol="X", current_price=200.0, run_overrides=run_overrides,
    )
    assert result["reconciliation_ok"] is True, result.get("errors")
    persisted = result["verdict"]["per_scenario_assumptions"]
    # base: the recorded 40.0 wins over the agent's retyped 42.0
    assert persisted["base"]["forward_pe"]["multiple"] == 40.0
    # and the disagreement is recorded rather than lost
    assert "per_scenario_assumptions" in (result["verdict"].get("_agent_echo_drift") or {})
    # bear/bull: stage2's values survive (agent didn't echo them)
    assert persisted["bear"]["forward_pe"]["multiple"] == 30.0
    assert persisted["bull"]["forward_pe"]["multiple"] == 50.0

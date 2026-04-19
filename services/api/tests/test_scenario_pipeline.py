"""Phase 7.5 — Unit tests for the seven-stage scenario pipeline.

Covers:
  Stage 1: understand_symbol (modeling_frame declaration)
  Stage 2: propose_scenarios (3 bundles with catalysts + citations)
  Stage 3-4: run_scenario_valuation (per-scenario DCF+FwdPE+peer blending)
  Stage 5: reconcile_scenario_methods (disagreement handling)

Reconciler-level tests (Stage 7) live in test_verdict_reconciliation.py.
"""
from __future__ import annotations

import pytest

from app.engines.analyst_tools import (
    _handle_understand_symbol,
    _handle_propose_scenarios,
    _handle_run_scenario_valuation,
    _handle_reconcile_scenario_methods,
    _normalize_method_weights,
    _blend_scenario_valuations,
    _bundle_to_dcf_assumptions,
    _validate_scenario_bundle,
)


# ---------------------------------------------------------------------------
# _normalize_method_weights
# ---------------------------------------------------------------------------


def test_normalize_method_weights_fills_defaults_and_renormalises():
    # Agent supplied only DCF + peer; missing methods padded from defaults,
    # then everything renormalised to sum 1.0.
    out = _normalize_method_weights({"dcf": 0.15, "peer": 0.45})
    assert abs(sum(out.values()) - 1.0) < 0.001
    assert out["dcf"] > 0
    assert out["peer"] > 0
    # Forward P/E and consensus should still be present (defaults populated)
    assert out["forward_pe"] > 0
    assert out["consensus"] > 0


def test_normalize_method_weights_zeroes_preserve_structure():
    # Agent flags DCF unreliable (sets 0); other methods renormalise around it
    out = _normalize_method_weights({"dcf": 0.0, "peer": 0.6, "forward_pe": 0.4})
    assert out["dcf"] == 0.0
    assert abs(sum(out.values()) - 1.0) < 0.001


def test_normalize_method_weights_none_returns_defaults():
    out = _normalize_method_weights(None)
    assert abs(sum(out.values()) - 1.0) < 0.001


# ---------------------------------------------------------------------------
# _bundle_to_dcf_assumptions
# ---------------------------------------------------------------------------


def test_bundle_to_dcf_assumptions_builds_5yr_growth_list():
    bundle = {"growth_cagr": 0.12, "margin_y5": 0.18, "wacc_risk_premium_bps": 50}
    out = _bundle_to_dcf_assumptions(bundle)
    assert out["revenue_growth_overrides"] == [0.12, 0.12, 0.12, 0.12, 0.12]
    assert out["margin_trajectory"] == [0.18, 0.18, 0.18, 0.18, 0.18]
    assert out["wacc_risk_premium_bps"] == 50


def test_bundle_to_dcf_assumptions_handles_missing_fields():
    # Only catalyst + rationale supplied; no numeric overrides
    out = _bundle_to_dcf_assumptions({"catalyst": "test", "rationale": "x"})
    assert "revenue_growth_overrides" not in out
    assert "margin_trajectory" not in out
    assert "wacc_risk_premium_bps" not in out


# ---------------------------------------------------------------------------
# _blend_scenario_valuations
# ---------------------------------------------------------------------------


def test_blend_scenario_valuations_weighted_average():
    methods = {"dcf": 100.0, "forward_pe": 200.0, "peer": 300.0}
    weights = {"dcf": 0.5, "forward_pe": 0.3, "peer": 0.2}
    out = _blend_scenario_valuations(methods, weights=weights)
    # Expected = 0.5*100 + 0.3*200 + 0.2*300 = 170
    assert abs(out["blended_price"] - 170.0) < 0.01
    assert out["active_count"] == 3


def test_blend_scenario_valuations_skips_none_and_zero_prices():
    methods = {"dcf": None, "forward_pe": 150.0, "peer": 0.0}
    out = _blend_scenario_valuations(methods, weights={"forward_pe": 1.0})
    # Only forward_pe active
    assert out["active_count"] == 1
    assert abs(out["blended_price"] - 150.0) < 0.01


def test_blend_scenario_valuations_skips_zero_weight_methods():
    methods = {"dcf": 100.0, "peer": 200.0}
    # DCF flagged unreliable via zero weight
    weights = {"dcf": 0.0, "peer": 1.0}
    out = _blend_scenario_valuations(methods, weights=weights)
    assert out["blended_price"] == 200.0
    # DCF excluded from active methods
    assert all(m["method"] != "dcf" for m in out["methods"])


# ---------------------------------------------------------------------------
# _handle_understand_symbol (Stage 1)
# ---------------------------------------------------------------------------


def test_understand_symbol_writes_modeling_frame_to_run_overrides():
    run_overrides = {}
    params = {
        "business_model": "hypergrowth_consumer",
        "primary_value_drivers": ["ev_demand", "fsd_optionality", "energy_storage"],
        "valuation_method_weights": {"dcf": 0.10, "peer": 0.40, "forward_pe": 0.30, "consensus": 0.20},
        "key_risks_to_model": [{"name": "demand_compression", "magnitude": "20% YoY"}],
        "key_opportunities_to_model": [{"name": "fsd_approval", "magnitude": "$300/share optionality"}],
        "method_limits": [{"method": "dcf", "why": "pre-FCF optionality not compounded"}],
        "modeling_rationale": (
            "TSLA is a hypergrowth consumer with multiple optionality bets (FSD, Optimus, "
            "Energy). DCF systematically understates because pre-profitability optionality "
            "doesn't compound into near-term FCF. Peer multiples more reliable for bear; "
            "Forward P/E useful for base scenario with consensus EPS anchor."
        ),
    }
    result = _handle_understand_symbol(params, run_overrides=run_overrides)
    assert result["ok"] is True
    assert "modeling_frame" in run_overrides
    frame = run_overrides["modeling_frame"]
    assert frame["business_model"] == "hypergrowth_consumer"
    assert "fsd_optionality" in frame["primary_value_drivers"]


def test_understand_symbol_zeroes_weights_flagged_by_method_limits():
    """method_limits.method='dcf' must automatically zero the DCF weight
    regardless of what the agent supplied in valuation_method_weights."""
    run_overrides = {}
    _handle_understand_symbol({
        "business_model": "hypergrowth_consumer",
        "primary_value_drivers": ["test"],
        "valuation_method_weights": {"dcf": 0.35, "peer": 0.40, "forward_pe": 0.25},
        "method_limits": [{"method": "dcf", "why": "optionality-driven"}],
        "modeling_rationale": "x" * 120,
    }, run_overrides=run_overrides)
    frame = run_overrides["modeling_frame"]
    assert frame["valuation_method_weights"]["dcf"] == 0.0
    # Other methods renormalised to fill the gap
    assert abs(sum(frame["valuation_method_weights"].values()) - 1.0) < 0.001


def test_understand_symbol_requires_run_overrides_plumbing():
    result = _handle_understand_symbol({"business_model": "other"})
    assert "error" in result


# ---------------------------------------------------------------------------
# _handle_propose_scenarios (Stage 2)
# ---------------------------------------------------------------------------


def _valid_scenario(growth, margin=0.10, wacc_premium=0, catalyst=None):
    return {
        "catalyst": catalyst or "Specific named driver event Y2 with magnitude 10pp",
        "growth_cagr": growth,
        "margin_y5": margin,
        "wacc_risk_premium_bps": wacc_premium,
        "rationale": "Detailed rationale for this scenario's specific values over 50 chars for the test",
        "evidence_citations": [
            "reverse_dcf.implied_growth_5y=0.38",
            "filing_risk_factors.regulatory[0].severity='HIGH'",
        ],
    }


def test_propose_scenarios_writes_three_bundles():
    run_overrides = {}
    result = _handle_propose_scenarios({
        "bear": _valid_scenario(-0.02, 0.08, 100),
        "base": _valid_scenario(0.05, 0.10, 50),
        "bull": _valid_scenario(0.12, 0.12, 0),
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is True
    assert set(result["scenarios_recorded"]) == {"bear", "base", "bull"}
    assert "scenario_bear" in run_overrides
    assert "scenario_base" in run_overrides
    assert "scenario_bull" in run_overrides
    assert run_overrides["scenario_bear"]["growth_cagr"] == -0.02


def test_propose_scenarios_rejects_bull_growth_not_above_bear():
    run_overrides = {}
    result = _handle_propose_scenarios({
        "bear": _valid_scenario(0.10),
        "base": _valid_scenario(0.08),
        "bull": _valid_scenario(0.06),  # lower than bear — invalid
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is False
    assert any("bull.growth_cagr" in e and "bear.growth_cagr" in e for e in result["errors"])


def test_propose_scenarios_rejects_bear_wacc_premium_below_bull():
    run_overrides = {}
    result = _handle_propose_scenarios({
        "bear": _valid_scenario(-0.02, wacc_premium=0),    # no premium
        "base": _valid_scenario(0.05, wacc_premium=50),
        "bull": _valid_scenario(0.12, wacc_premium=100),   # higher premium than bear — invalid
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is False
    assert any("wacc_risk_premium" in e.lower() for e in result["errors"])


def test_propose_scenarios_rejects_short_catalyst():
    run_overrides = {}
    bear = _valid_scenario(-0.02)
    bear["catalyst"] = "short"  # < 10 chars
    result = _handle_propose_scenarios({
        "bear": bear,
        "base": _valid_scenario(0.05),
        "bull": _valid_scenario(0.12),
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is False
    assert any("catalyst" in e for e in result["errors"])


def test_propose_scenarios_rejects_fewer_than_two_citations():
    run_overrides = {}
    bear = _valid_scenario(-0.02)
    bear["evidence_citations"] = ["only one"]
    result = _handle_propose_scenarios({
        "bear": bear,
        "base": _valid_scenario(0.05),
        "bull": _valid_scenario(0.12),
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is False
    assert any("evidence_citations" in e for e in result["errors"])


# ---------------------------------------------------------------------------
# _validate_scenario_bundle (unit-level)
# ---------------------------------------------------------------------------


def test_validate_scenario_bundle_passes_valid():
    errors = _validate_scenario_bundle("bear", _valid_scenario(-0.02), {"growth_base": 0.05})
    assert errors == []


def test_validate_scenario_bundle_rejects_growth_beyond_cap():
    # Calibrator says 5% growth; agent proposes bear = -30% growth → 35pp deviation > 15pp cap
    errors = _validate_scenario_bundle(
        "bear", _valid_scenario(-0.30), {"growth_base": 0.05},
    )
    assert any("deviates" in e and "growth_cagr" in e for e in errors)


def test_validate_scenario_bundle_rejects_margin_beyond_cap():
    bundle = _valid_scenario(0.05, margin=0.30)  # calibrator margin 0.10 → 20pp deviation
    errors = _validate_scenario_bundle("base", bundle, {"margin_y5": 0.10})
    assert any("margin_y5" in e and "deviates" in e for e in errors)


# ---------------------------------------------------------------------------
# _handle_reconcile_scenario_methods (Stage 5)
# ---------------------------------------------------------------------------


def test_reconcile_scenario_methods_records_insights_in_run_overrides():
    run_overrides = {}
    result = _handle_reconcile_scenario_methods({
        "disagreements": [
            {
                "scenario": "bear",
                "methods": ["dcf", "peer"],
                "gap_pct": 35.0,
                "hypothesis": "peer regression assumes stable margins that bear scenario's compression violates",
                "recommendation": "accept_as_is",
            }
        ],
    }, run_overrides=run_overrides)
    assert result["ok"] is True
    assert run_overrides.get("reconciliation_insights") is not None
    assert len(run_overrides["reconciliation_insights"]) == 1

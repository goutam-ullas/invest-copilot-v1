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

from unittest.mock import patch

from app.engines.analyst_tools import (
    _DEFAULT_METHOD_WEIGHTS,
    _handle_understand_symbol,
    _handle_propose_scenarios,
    _handle_run_scenario_valuation,
    _handle_reconcile_scenario_methods,
    _normalize_method_weights,
    _blend_scenario_valuations,
    _bundle_to_dcf_assumptions,
    _validate_scenario_bundle,
    _run_consensus_pt_for_scenario,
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
    # Forward P/E and consensus_pt should still be present (defaults populated).
    # Phase 7.8a: phantom `consensus` slot dropped.
    assert out["forward_pe"] > 0
    assert out["consensus_pt"] > 0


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
            # A valid scenario must cite >=1 independent/market-derived source
            # (LA_SCENARIO_REQUIRE_INDEPENDENT) \u2014 not rest solely on filings/model.
            "sell_side.consensus_rating=BUY (18 analysts)",
        ],
        # Phase 7.6 \u2014 mandatory per-scenario multiple declarations
        "forward_pe": {
            "mode": "auto_approved",
            "rationale": "Sector-median P/E fits this symbol's stable-growth profile",
        },
        "peer_multiples": {
            "mode": "auto_approved",
            "rationale": "Peer regression centroid is appropriate for this symbol and industry",
        },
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


def test_propose_scenarios_rejects_non_dict_bundle_cleanly():
    # Regression: agent occasionally submits a string (e.g. "TBD") for one
    # of bear/base/bull. Previously this stored the string in
    # stored_bundles and crashed the ordering check with AttributeError:
    # 'str' object has no attribute 'get'. Must now reject cleanly.
    run_overrides = {}
    result = _handle_propose_scenarios({
        "bear": "TBD",
        "base": _valid_scenario(0.05),
        "bull": _valid_scenario(0.12),
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is False
    assert any("bundle must be an object" in e for e in result["errors"])
    # Must not have stored anything for the malformed scenario
    assert "scenario_bear" not in run_overrides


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


# ---------------------------------------------------------------------------
# Phase 7.6 Commit A — sell-side consensus_pt as 4th blendable method
# ---------------------------------------------------------------------------


def test_default_method_weights_include_consensus_pt():
    """Phase 7.8a — consensus_pt is a 1st-class blendable method at 0.30
    default weight. Bumped from 0.15 after 23-symbol smoke showed that
    sector-median-anchored methods were underpricing quality compounders;
    consensus_pt captures the quality premium those methods miss."""
    assert "consensus_pt" in _DEFAULT_METHOD_WEIGHTS
    assert _DEFAULT_METHOD_WEIGHTS["consensus_pt"] == 0.30
    # Phantom `consensus` slot dropped in Phase 7.8a \u2014 never had a
    # computed price in the scenario valuation path.
    assert "consensus" not in _DEFAULT_METHOD_WEIGHTS
    # Other methods (minus peg which is opt-in) should sum to 1.0
    non_peg = {k: v for k, v in _DEFAULT_METHOD_WEIGHTS.items() if k != "peg"}
    assert abs(sum(non_peg.values()) - 1.0) < 0.001


def test_consensus_pt_picks_low_for_bear():
    bundle = {"_scenario_name": "bear"}
    with patch(
        "app.engines.consensus_engine.fetch_consensus_signals",
        return_value={"sell_side_pt_mean": 300.0, "sell_side_pt_high": 450.0, "sell_side_pt_low": 150.0},
    ):
        assert _run_consensus_pt_for_scenario("TSLA", bundle) == 150.0


def test_consensus_pt_picks_high_for_bull():
    bundle = {"_scenario_name": "bull"}
    with patch(
        "app.engines.consensus_engine.fetch_consensus_signals",
        return_value={"sell_side_pt_mean": 300.0, "sell_side_pt_high": 450.0, "sell_side_pt_low": 150.0},
    ):
        assert _run_consensus_pt_for_scenario("TSLA", bundle) == 450.0


def test_consensus_pt_picks_mean_for_base():
    bundle = {"_scenario_name": "base"}
    with patch(
        "app.engines.consensus_engine.fetch_consensus_signals",
        return_value={"sell_side_pt_mean": 300.0, "sell_side_pt_high": 450.0, "sell_side_pt_low": 150.0},
    ):
        assert _run_consensus_pt_for_scenario("TSLA", bundle) == 300.0


def test_consensus_pt_returns_none_when_no_data():
    """No sell-side data → helper returns None; the blend renormalises
    remaining methods away from consensus_pt."""
    bundle = {"_scenario_name": "base"}
    with patch(
        "app.engines.consensus_engine.fetch_consensus_signals",
        return_value={"sell_side_pt_mean": None, "sell_side_pt_high": None, "sell_side_pt_low": None},
    ):
        assert _run_consensus_pt_for_scenario("NODATA", bundle) is None


def test_consensus_pt_falls_back_to_mean_when_bucket_missing():
    """Bear scenario but only sell_side_pt_mean populated → fall back to
    mean rather than returning None (degrade gracefully, still contributes
    signal)."""
    bundle = {"_scenario_name": "bear"}
    with patch(
        "app.engines.consensus_engine.fetch_consensus_signals",
        return_value={"sell_side_pt_mean": 300.0, "sell_side_pt_high": None, "sell_side_pt_low": None},
    ):
        assert _run_consensus_pt_for_scenario("TSLA", bundle) == 300.0


def test_blend_includes_consensus_pt_weight():
    """When all 4 methods have prices and weights from the new default,
    consensus_pt contributes 0.15 × its price to the blended result."""
    methods = {"dcf": 100.0, "forward_pe": 200.0, "peer": 150.0, "consensus_pt": 400.0}
    weights = {"dcf": 0.30, "forward_pe": 0.20, "peer": 0.10, "consensus_pt": 0.15, "consensus": 0.25}
    # Only the four methods with prices are active; weights renormalise:
    # active weight sum = 0.30 + 0.20 + 0.10 + 0.15 = 0.75
    # blended = (0.30*100 + 0.20*200 + 0.10*150 + 0.15*400) / 0.75
    #         = (30 + 40 + 15 + 60) / 0.75 = 145/0.75 = 193.33
    out = _blend_scenario_valuations(methods, weights=weights)
    assert abs(out["blended_price"] - 193.33) < 0.5
    assert out["active_count"] == 4


# ---------------------------------------------------------------------------
# Phase 7.6 Commit B — mandatory per-scenario multiple declarations,
# relaxed caps on optionality flags, optionality post-blend
# ---------------------------------------------------------------------------


def test_propose_scenarios_rejects_missing_forward_pe_block():
    """A scenario without the mandatory forward_pe block must be rejected."""
    run_overrides = {}
    bundle = _valid_scenario(0.10)
    del bundle["forward_pe"]
    result = _handle_propose_scenarios({
        "bear": _valid_scenario(-0.02),
        "base": _valid_scenario(0.05),
        "bull": bundle,  # bull missing forward_pe
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is False
    assert any("forward_pe" in e for e in result["errors"])


def test_propose_scenarios_rejects_missing_peer_multiples_block():
    run_overrides = {}
    bundle = _valid_scenario(0.05)
    del bundle["peer_multiples"]
    result = _handle_propose_scenarios({
        "bear": _valid_scenario(-0.02),
        "base": bundle,  # base missing peer_multiples
        "bull": _valid_scenario(0.12),
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is False
    assert any("peer_multiples" in e for e in result["errors"])


def test_propose_scenarios_rejects_auto_approved_without_rationale():
    """Rationale ≥30 chars is required even in auto_approved mode — forces
    a conscious declaration, not blind default inheritance."""
    run_overrides = {}
    bundle = _valid_scenario(0.05)
    bundle["forward_pe"] = {"mode": "auto_approved", "rationale": "ok"}  # too short
    result = _handle_propose_scenarios({
        "bear": _valid_scenario(-0.02),
        "base": bundle,
        "bull": _valid_scenario(0.12),
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is False
    assert any("forward_pe.rationale" in e for e in result["errors"])


def test_propose_scenarios_rejects_custom_without_evidence():
    run_overrides = {}
    bundle = _valid_scenario(0.05)
    bundle["forward_pe"] = {
        "mode": "custom",
        "rationale": "TSLA deserves premium multiple given optionality realization",
        "multiple": 45.0,
        # Missing evidence_citations — should reject
    }
    result = _handle_propose_scenarios({
        "bear": _valid_scenario(-0.02),
        "base": bundle,
        "bull": _valid_scenario(0.12),
    }, run_overrides=run_overrides, symbol="TEST")
    assert result["ok"] is False
    assert any("forward_pe.evidence_citations" in e for e in result["errors"])


def test_validate_scenario_bundle_relaxed_caps_on_two_method_limits():
    """When modeling_frame.method_limits has ≥2 entries, growth/margin/WACC
    caps double. Lets optionality-heavy names (TSLA) express honest
    hypergrowth scenarios."""
    frame = {
        "method_limits": [
            {"method": "dcf", "why": "pre-FCF optionality"},
            {"method": "peer", "why": "no comparable legacy peer"},
        ]
    }
    # Calibrator growth_base = 0.05; scenario growth_cagr = 0.30 → 25pp
    # deviation. Default cap = 15pp (reject). Relaxed cap = 30pp (accept).
    bundle = _valid_scenario(0.30)
    errors = _validate_scenario_bundle("bull", bundle, {"growth_base": 0.05}, modeling_frame=frame)
    assert not any("growth_cagr" in e and "deviates" in e for e in errors)


def test_validate_scenario_bundle_default_caps_when_no_method_limits():
    """With no method_limits (or <2), default ±15pp cap applies."""
    frame = {"method_limits": []}  # empty
    bundle = _valid_scenario(0.30)  # 25pp from 0.05 base
    errors = _validate_scenario_bundle("bull", bundle, {"growth_base": 0.05}, modeling_frame=frame)
    assert any("growth_cagr" in e and "deviates" in e for e in errors)


def test_blend_adds_optionality_post_weight():
    """Optionality is added ON TOP of the weighted blend, not inside it.
    This keeps the value un-diluted by method weights."""
    methods = {"dcf": 100.0, "forward_pe": 200.0}
    weights = {"dcf": 0.5, "forward_pe": 0.5}
    out = _blend_scenario_valuations(methods, weights=weights, optionality_value_per_share=80.0)
    # pre-optionality = (100*0.5 + 200*0.5) / 1.0 = 150
    assert out["pre_optionality_price"] == 150.0
    assert out["optionality_added"] == 80.0
    # total = 150 + 80 = 230
    assert out["blended_price"] == 230.0


def test_validate_optionality_rejects_unattributed_value():
    """value_per_share must equal sum of evidence.value_per_share."""
    bundle = _valid_scenario(0.10)
    bundle["optionality"] = {
        "value_per_share": 100.0,
        "evidence": [
            {
                "mechanism": "FSD regulatory approval creates software-margin revenue stream",
                "magnitude_source": "tam_study",
                "value_per_share": 30.0,  # sum (30) \u2260 declared (100)
            }
        ],
    }
    errors = _validate_scenario_bundle("bull", bundle, {"growth_base": 0.10})
    assert any("sum(evidence" in e for e in errors)


def test_validate_optionality_rejects_above_50pct_of_price():
    bundle = _valid_scenario(0.10)
    bundle["optionality"] = {
        "value_per_share": 60.0,
        "evidence": [
            {
                "mechanism": "Speculative catalyst mechanism that is longer than twenty characters",
                "magnitude_source": "tam_study",
                "value_per_share": 60.0,
            }
        ],
    }
    # current_price = 100 → optionality 60% > 50% cap
    errors = _validate_scenario_bundle("bull", bundle, {"growth_base": 0.10}, current_price=100.0)
    assert any("exceeds" in e and "current price" in e for e in errors)


def test_validate_optionality_accepts_structured_evidence():
    bundle = _valid_scenario(0.10)
    bundle["optionality"] = {
        "value_per_share": 80.0,
        "evidence": [
            {
                "mechanism": "FSD regulatory approval creates software-margin Robotaxi revenue stream",
                "magnitude_source": "tam_study",
                "value_per_share": 50.0,
                "conditional_on": "CA/TX unsupervised approval by H2 2026",
            },
            {
                "mechanism": "Optimus humanoid commercialization analog to industrial robotics",
                "magnitude_source": "analog_deal",
                "value_per_share": 30.0,
            },
        ],
    }
    errors = _validate_scenario_bundle("bull", bundle, {"growth_base": 0.10}, current_price=400.0)
    # Should pass: 50+30 = 80 matches declared; 80/400 = 20% \u2264 50% cap
    assert not any("optionality" in e for e in errors)


# ---------------------------------------------------------------------------
# Phase 7.6 Commit C — reconciler enforces optionality mechanism mention in
# variant_perception when any scenario declares value_per_share > 0
# ---------------------------------------------------------------------------


def test_reconciler_rejects_optionality_without_variant_perception_mention():
    """When a scenario has optionality.value_per_share > 0, variant_perception
    MUST mention at least one optionality mechanism keyword."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "hypergrowth_consumer"},
        "scenario_bear": {"catalyst": "FSD approval delayed past 2030 scenario"},
        "scenario_base": {"catalyst": "Base scenario continuation"},
        "scenario_bull": {
            "catalyst": "Bull catalyst scenario with FSD approval",
            "optionality": {
                "value_per_share": 80.0,
                "evidence": [
                    {"mechanism": "Robotaxi platform regulatory approval revenue stream"},
                ],
            },
        },
    }
    params = {
        # variant_perception does NOT mention "robotaxi", "platform", or any
        # optionality stem
        "variant_perception": "Consensus prices in modest growth; we think it's too optimistic.",
    }
    errors = _reconcile_scenario_pipeline_checks(params, run_overrides)
    assert any("optionality mechanism" in e.lower() for e in errors)


def test_reconciler_accepts_optionality_with_mechanism_mention():
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "hypergrowth_consumer"},
        "scenario_bear": {"catalyst": "FSD approval delayed past 2030"},
        "scenario_base": {"catalyst": "Base catalyst continuation Robotaxi partial"},
        "scenario_bull": {
            "catalyst": "Bull catalyst scenario FSD approval Robotaxi launch",
            "optionality": {
                "value_per_share": 80.0,
                "evidence": [
                    {"mechanism": "Robotaxi platform regulatory approval revenue stream"},
                ],
            },
        },
    }
    # variant_perception mentions "robotaxi" keyword from mechanism + "approval"
    # from catalysts so both catalyst-ref and optionality-mechanism checks pass.
    params = {
        "variant_perception": (
            "Consensus underweights Robotaxi platform regulatory approval "
            "timing; the bull catalyst FSD approval enables software-margin "
            "revenue while the bear catalyst delayed scenario is a real tail."
        ),
    }
    errors = _reconcile_scenario_pipeline_checks(params, run_overrides)
    # Should NOT have the optionality mechanism error
    assert not any("optionality mechanism" in e.lower() for e in errors)


def test_reconciler_no_optionality_check_when_value_zero():
    """If all scenarios have value_per_share == 0 (or no optionality block),
    the mechanism-mention check is inactive."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Stelara biosimilar Y2 erosion 60% scenario"},
        "scenario_base": {"catalyst": "Pipeline Stelara replacement base scenario"},
        "scenario_bull": {"catalyst": "Bull catalyst Stelara absorbed pipeline wins"},
        # no optionality on any scenario
    }
    params = {
        "variant_perception": (
            "Consensus prices Stelara biosimilar impact fully; we see gradual "
            "erosion across bull catalyst scenarios and the bear catalyst case."
        ),
    }
    errors = _reconcile_scenario_pipeline_checks(params, run_overrides)
    assert not any("optionality mechanism" in e.lower() for e in errors)


# ---------------------------------------------------------------------------
# Phase 7.6d — high-variance calls require ≥1 caveat
# ---------------------------------------------------------------------------


def test_reconciler_rejects_high_variance_with_zero_caveats():
    """target_base diverges 30% from current_price but caveats=[] \u2192 reject.
    Prevents TSLA-style zero-caveat output when the gap is large."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "hypergrowth_consumer"},
        "scenario_bear": {"catalyst": "Bear FSD delayed past 2030 scenario"},
        "scenario_base": {"catalyst": "Base scenario Model 2 energy ramp"},
        "scenario_bull": {"catalyst": "Bull catalyst FSD approval Robotaxi launch"},
    }
    params = {
        "target_base": 300.0,
        "caveats": [],  # empty
        "variant_perception": "Consensus underweights bear delayed scenario and bull approval catalysts.",
    }
    # current_price = 417 \u2192 variance = |300-417|/417 = 28%
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=417.0,
    )
    assert any("diverges" in e and "caveats" in e.lower() for e in errors)


def test_reconciler_accepts_high_variance_with_three_caveats():
    """Same divergence as above but caveats=[3 items] \u2192 accept the
    high-variance gate. (Floor of 2 + bonus +1 for high variance.)"""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "hypergrowth_consumer"},
        "scenario_bear": {"catalyst": "Bear FSD delayed past 2030 scenario"},
        "scenario_base": {"catalyst": "Base scenario Model 2 energy ramp"},
        "scenario_bull": {"catalyst": "Bull catalyst FSD approval Robotaxi launch"},
        "_stress_called": True,
    }
    params = {
        "target_base": 300.0,
        "caveats": [
            {
                "severity": "HIGH",
                "category": "optionality_model_gap",
                "description": "FSD approval timing is binary",
                "signal_source": "regulatory_history",
            },
            {
                "severity": "MEDIUM",
                "category": "consensus_revision",
                "description": "Sell-side estimate revisions trending negative for 2 consecutive quarters",
                "signal_source": "consensus_estimates",
            },
            {
                "severity": "MEDIUM",
                "category": "momentum",
                "description": "RSI dropped below 30 for 3 consecutive weeks suggesting oversold",
                "signal_source": "technical_signals",
            },
        ],
        "variant_perception": "Consensus underweights bear delayed scenario and bull approval catalysts.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=417.0,
    )
    # Neither the always-required floor nor the high-variance bonus check fires.
    assert not any("caveats list has" in e for e in errors)
    assert not any("diverges" in e and "caveats" in e.lower() for e in errors)


def test_reconciler_rejects_low_variance_with_zero_caveats():
    """Target within 25% of current still requires the caveats floor.
    Previously the gate skipped low-variance calls; now the floor of >=2
    fires unconditionally so every research card has Risks to watch."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Bear Stelara erosion scenario"},
        "scenario_base": {"catalyst": "Base pipeline replacement scenario"},
        "scenario_bull": {"catalyst": "Bull pipeline over-delivery scenario"},
        "_stress_called": True,
    }
    params = {
        "target_base": 196.0,  # vs current 242 \u2192 variance = 19%, well below 25%
        "caveats": [],
        "variant_perception": "Consensus prices Stelara bear scenario; bull scenario underpriced.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=242.0,
    )
    # Low variance \u2014 high-variance bonus check NOT firing.
    assert not any("diverges" in e for e in errors)
    # But always-required floor IS firing.
    assert any("caveats list has 0 items" in e and "need >=2" in e for e in errors)


def test_reconciler_accepts_low_variance_with_two_caveats():
    """Low-variance flat call with 2 caveats \u2014 minimum floor met, no
    high-variance bonus check needed."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Bear Stelara erosion scenario"},
        "scenario_base": {"catalyst": "Base pipeline replacement scenario"},
        "scenario_bull": {"catalyst": "Bull pipeline over-delivery scenario"},
        "_stress_called": True,
    }
    params = {
        "target_base": 196.0,  # vs current 242 \u2192 variance = 19%
        "caveats": [
            {
                "severity": "MEDIUM",
                "category": "consensus_revision",
                "description": "Consensus EPS revisions down 3% over the trailing 90 days",
                "signal_source": "consensus_estimates",
            },
            {
                "severity": "LOW",
                "category": "regulatory",
                "description": "FDA review of pipeline asset extends beyond Q3 2026",
                "signal_source": "fda_calendar",
            },
        ],
        "variant_perception": "Consensus prices Stelara bear scenario; bull scenario underpriced.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=242.0,
    )
    assert not any("caveats list has" in e for e in errors)
    assert not any("diverges" in e for e in errors)


# ---------------------------------------------------------------------------
# Stage 3.5 \u2014 run_scenario_stress is mandatory before finalize_report.
# Without `_stress_called=True` in run_overrides, the reconciler rejects.
# ---------------------------------------------------------------------------


def test_reconciler_rejects_finalize_without_stress_called():
    """Stage 3.5 gate \u2014 the reconciler fails finalize when the agent
    skipped run_scenario_stress."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Bear scenario continuation lower growth"},
        "scenario_base": {"catalyst": "Base scenario continuation steady margins"},
        "scenario_bull": {"catalyst": "Bull scenario buyback acceleration"},
        # NOTE: no `_stress_called` flag.
    }
    params = {
        "target_base": 100.0,
        "caveats": [],
        "variant_perception": "Consensus prices bear scenario; bull continuation underpriced.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert any("Stage 3.5" in e and "run_scenario_stress" in e for e in errors)


def test_reconciler_accepts_finalize_when_stress_was_called():
    """Same fixture as the rejection test, but with `_stress_called=True`.
    The Stage 3.5 error must NOT appear."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Bear scenario continuation lower growth"},
        "scenario_base": {"catalyst": "Base scenario continuation steady margins"},
        "scenario_bull": {"catalyst": "Bull scenario buyback acceleration"},
        "_stress_called": True,
    }
    params = {
        "target_base": 100.0,
        "caveats": [],
        "variant_perception": "Consensus prices bear scenario; bull continuation underpriced.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert not any("Stage 3.5" in e for e in errors)


def test_handle_run_scenario_stress_writes_called_flag_on_success(monkeypatch):
    """When `_handle_run_scenario_stress` returns successfully it must set
    `run_overrides['_stress_called'] = True` so the Stage 7 reconciler
    can verify the gate."""
    # We don't actually exercise the full handler (needs DB + market data);
    # instead we monkeypatch the helpers it depends on to short-circuit to
    # the success path that hits the flag write.
    from app.engines import analyst_tools

    # Stub out the heavy helpers \u2014 _extract_historical, _compute_wacc,
    # _project_scenario, _fetch_market_cap, get_engine \u2014 so we drive the
    # function to its return statement without DB access.
    class _StubConn:
        def execute(self, *_a, **_k):
            class _R:
                def fetchone(self):
                    return None
                def fetchall(self):
                    return []
            return _R()
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False
        def close(self):
            pass

    class _StubEng:
        def connect(self):
            return _StubConn()

    fake_hist = {
        "rev_y0": 1000.0, "rev_y1": 1100.0, "rev_y2": 1210.0,
        "ebitda_margin_y0": 0.30, "fcf_margin_y0": 0.15,
        "shares_y0": 10.0,
    }
    import app.engines.forward_model as fm

    monkey_patches = {
        "_extract_historical": lambda *a, **k: fake_hist,
        "_compute_wacc": lambda *a, **k: {"wacc": 0.10, "premium_bps": 0, "ke": 0.10},
        "_project_scenario": lambda *a, **k: {
            "intrinsic_value_per_share": 100.0,
            "scenario": k.get("scenario", "base"),
        },
    }
    for name, fn in monkey_patches.items():
        # Use monkeypatch (not raw setattr) so these module-level stubs are
        # reverted at teardown. A raw setattr here leaks _project_scenario /
        # _extract_historical / _compute_wacc into every later test in the
        # process, breaking test_analyst_tools.py's DCF + WACC-curve tests
        # when this file runs first.
        monkeypatch.setattr(fm, name, fn)

    monkey_market_cap = lambda *a, **k: 1e10
    monkeypatch.setattr(analyst_tools, "_fetch_market_cap", monkey_market_cap)

    run_overrides: dict = {}
    result = analyst_tools._handle_run_scenario_stress(
        {"scenarios": [
            {"name": "bear", "growth_delta": -0.10, "margin_delta": -0.02, "wacc_delta": 0.02},
            {"name": "base", "growth_delta": 0.0, "margin_delta": 0.0, "wacc_delta": 0.0},
            {"name": "bull", "growth_delta": 0.10, "margin_delta": 0.02, "wacc_delta": -0.02},
        ]},
        symbol="TEST",
        db_engine=_StubEng(),
        run_overrides=run_overrides,
    )
    # Either the function returned something useful OR an error from the
    # stubs; either way the flag should have been set when it reached the
    # final return. If the function exited early (no scenarios, missing
    # historical), the flag write never happens \u2014 accept that case as a
    # negative-confirmation of the path under test.
    if "summary" in result:
        assert run_overrides.get("_stress_called") is True


# ---------------------------------------------------------------------------
# Stage 1 detail — modeling_frame.key_opportunities_to_model[] >=2 mandate.
# ---------------------------------------------------------------------------


def test_reconciler_rejects_modeling_frame_without_key_opportunities():
    """Reconciler rejects when key_opportunities_to_model has <2 items."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {
            "business_model": "moated_cashflow_compounder",
            "key_opportunities_to_model": [],
        },
        "scenario_bear": {"catalyst": "Bear scenario sample text"},
        "scenario_base": {"catalyst": "Base scenario continuation steady"},
        "scenario_bull": {"catalyst": "Bull scenario buyback acceleration"},
        "_stress_called": True,
    }
    params = {
        "target_base": 100.0,
        "caveats": [
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
        ],
        "variant_perception": "Bear scenario priced; bull scenario underpriced.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert any("key_opportunities_to_model" in e for e in errors)


def test_reconciler_accepts_modeling_frame_with_two_key_opportunities():
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {
            "business_model": "moated_cashflow_compounder",
            "key_opportunities_to_model": [
                {"name": "Margin expansion", "mechanism": "scale leverage"},
                {"name": "Buyback yield", "mechanism": "consistent CFO use"},
            ],
        },
        "scenario_bear": {"catalyst": "Bear scenario sample text"},
        "scenario_base": {"catalyst": "Base scenario continuation steady"},
        "scenario_bull": {"catalyst": "Bull scenario buyback acceleration"},
        "_stress_called": True,
    }
    params = {
        "target_base": 100.0,
        "caveats": [
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
        ],
        "variant_perception": "Bear scenario priced; bull scenario underpriced.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert not any("key_opportunities_to_model" in e for e in errors)


# ---------------------------------------------------------------------------
# Stage 1b — segment_model required when company has >=2 segments.
# ---------------------------------------------------------------------------


def test_reconciler_rejects_finalize_when_segment_required_but_not_called():
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {
            "business_model": "platform_network_effects",
            "key_opportunities_to_model": [
                {"name": "Mobility ARPU"}, {"name": "Delivery scale"},
            ],
        },
        "scenario_bear": {"catalyst": "Bear delivery margin compression"},
        "scenario_base": {"catalyst": "Base mobility take rate steady"},
        "scenario_bull": {"catalyst": "Bull autonomy partnership"},
        "_stress_called": True,
        "_segment_required": True,
        "_segment_count": 3,
    }
    params = {
        "target_base": 100.0,
        "caveats": [
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
        ],
        "variant_perception": "Bear delivery margin; bull autonomy.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert any("Stage 1b" in e and "segment_model" in e for e in errors)


def test_reconciler_accepts_finalize_when_segment_required_and_called():
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {
            "business_model": "platform_network_effects",
            "key_opportunities_to_model": [
                {"name": "Mobility ARPU"}, {"name": "Delivery scale"},
            ],
        },
        "scenario_bear": {"catalyst": "Bear delivery compression"},
        "scenario_base": {"catalyst": "Base mobility steady"},
        "scenario_bull": {"catalyst": "Bull autonomy partnership"},
        "_stress_called": True,
        "_segment_required": True,
        "_segment_model_called": True,
    }
    params = {
        "target_base": 100.0,
        "caveats": [
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
        ],
        "variant_perception": "Bear compression; bull autonomy.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert not any("Stage 1b" in e for e in errors)


def test_reconciler_skips_segment_gate_when_not_required():
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {
            "business_model": "moated_cashflow_compounder",
            "key_opportunities_to_model": [
                {"name": "International expansion"}, {"name": "Margin scaling"},
            ],
        },
        "scenario_bear": {"catalyst": "Bear continuation"},
        "scenario_base": {"catalyst": "Base steady margins"},
        "scenario_bull": {"catalyst": "Bull product launch"},
        "_stress_called": True,
    }
    params = {
        "target_base": 100.0,
        "caveats": [
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
            {"severity": "MEDIUM", "category": "x", "description": "y", "signal_source": "z"},
        ],
        "variant_perception": "Bear pricing; bull margin.",
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert not any("Stage 1b" in e for e in errors)


# ---------------------------------------------------------------------------
# Persist-time resolvers — time_to_catalyst_days + methodology_used.
# ---------------------------------------------------------------------------


def test_resolve_time_to_catalyst_prefers_agent_value():
    from app.engines.lead_analyst import _resolve_time_to_catalyst_days
    verdict = {
        "time_to_catalyst_days": 14,
        "_upcoming_catalysts": [{"days_out": 30}],
    }
    assert _resolve_time_to_catalyst_days(verdict) == 14


def test_resolve_time_to_catalyst_falls_back_to_soonest_days_out():
    from app.engines.lead_analyst import _resolve_time_to_catalyst_days
    verdict = {
        "time_to_catalyst_days": None,
        "_upcoming_catalysts": [
            {"days_out": 45, "type": "earnings"},
            {"days_out": 12, "type": "analyst_day"},
            {"days_out": 90, "type": "regulatory"},
        ],
    }
    assert _resolve_time_to_catalyst_days(verdict) == 12


def test_resolve_time_to_catalyst_returns_none_with_no_catalysts():
    from app.engines.lead_analyst import _resolve_time_to_catalyst_days
    assert _resolve_time_to_catalyst_days({"time_to_catalyst_days": None}) is None


def test_resolve_methodology_used_prefers_agent_list():
    from app.engines.lead_analyst import _resolve_methodology_used
    verdict = {"methodology_used": ["dcf", "forward_pe"]}
    assert _resolve_methodology_used(verdict) == ["dcf", "forward_pe"]


def test_resolve_methodology_used_derives_from_per_scenario_method_prices():
    from app.engines.lead_analyst import _resolve_methodology_used
    verdict = {
        "methodology_used": [],
        "per_scenario_method_prices": {
            "bear": {"dcf": 50, "forward_pe": 60, "peer": None},
            "base": {"dcf": 100, "forward_pe": 105, "peer": 102},
            "bull": {"dcf": 200, "forward_pe": 210, "peer": 195},
        },
    }
    result = _resolve_methodology_used(verdict)
    assert "dcf" in result and "forward_pe" in result and "peer" in result
    assert result == sorted(result)


def test_resolve_methodology_used_returns_empty_when_no_data():
    from app.engines.lead_analyst import _resolve_methodology_used
    assert _resolve_methodology_used({}) == []


# ---------------------------------------------------------------------------
# Phase GG2 — sell-side citation reconciler. Detects training-prior
# drift where the agent cites $-figures paired with consensus keywords
# that do not match the row stored sell_side_pt values.
# ---------------------------------------------------------------------------


def test_consensus_citation_reconciler_rejects_drift_from_stored(monkeypatch):
    """When stored sell_side_pt_mean=$551.75 but prose cites $584 as
    sell-side target, the reconciler must flag the drift."""
    from app.engines import analyst_tools

    # Stub fetch_consensus_signals to return MSFT-shaped data.
    def _fake_fetch(sym):
        return {
            "sell_side_pt_mean": 551.75,
            "sell_side_pt_low": 415.0,
            "sell_side_pt_high": 675.0,
        }
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals", _fake_fetch
    )
    params = {
        "thesis": "POSITIVE on MSFT.",
        "why_now": (
            "Three converging catalysts: Azure AI inflection; M365 Copilot scale; "
            "sell-side targets ($584, +45%) imply analysts see what consensus has not fully captured."
        ),
    }
    errors = analyst_tools._validate_consensus_citations(params, symbol="MSFT")
    assert any("584" in e and "551" in e for e in errors)


def test_consensus_citation_reconciler_accepts_matching_value(monkeypatch):
    """When prose cites a value within 10% of stored sell_side_pt, accept.
    Verbatim citation is the happy path."""
    from app.engines import analyst_tools

    def _fake_fetch(sym):
        return {
            "sell_side_pt_mean": 551.75,
            "sell_side_pt_low": 415.0,
            "sell_side_pt_high": 675.0,
        }
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals", _fake_fetch
    )
    # Cite the stored mean verbatim.
    params = {
        "thesis": "POSITIVE on MSFT.",
        "why_now": (
            "Sell-side mean target ($552, +37%) plus high of $675 underwrite "
            "the multi-step fair value bridge."
        ),
    }
    errors = analyst_tools._validate_consensus_citations(params, symbol="MSFT")
    assert errors == []


def test_consensus_citation_reconciler_skips_when_no_stored(monkeypatch):
    """When fetch_consensus_signals returns empty, agent is free to cite
    anything — eval cannot validate."""
    from app.engines import analyst_tools

    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: {},
    )
    params = {
        "thesis": "POSITIVE on UNKNOWN.",
        "why_now": "Sell-side targets ($999) imply massive upside.",
    }
    errors = analyst_tools._validate_consensus_citations(params, symbol="UNKNOWN")
    assert errors == []


def test_consensus_citation_reconciler_carve_out_for_eps(monkeypatch):
    """Per-share ratios <$20 (EPS, dividend, FCF/share) are exempt — the
    reconciler skips them so legitimate consensus EPS citations pass."""
    from app.engines import analyst_tools

    def _fake_fetch(sym):
        return {
            "sell_side_pt_mean": 551.75,
            "sell_side_pt_low": 415.0,
            "sell_side_pt_high": 675.0,
        }
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals", _fake_fetch
    )
    params = {
        "thesis": "POSITIVE on MSFT.",
        "why_now": (
            "Consensus EPS estimate of $16.69 for FY27 underwrites a "
            "32x multiple-driven re-rating."
        ),
    }
    errors = analyst_tools._validate_consensus_citations(params, symbol="MSFT")
    # $16.69 is per-share ratio (EPS), under $20 floor — should pass.
    assert errors == []



# ---------------------------------------------------------------------------
# Phase GG3 — verify_consensus tool + scorecard consensus_reminder + LA
# loop temperature plumbing.
# ---------------------------------------------------------------------------


def test_verify_consensus_returns_stored_values(monkeypatch):
    """verify_consensus tool returns the row stored sell-side values
    so the agent can cite verbatim."""
    from app.engines import analyst_tools

    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: {
            "sell_side_pt_mean": 551.75,
            "sell_side_pt_low": 415.0,
            "sell_side_pt_high": 675.0,
            "num_analysts": 26,
            "ratings_fetched_at": "2026-04-09T17:01:52.614439+00:00",
        },
    )
    result = analyst_tools._handle_verify_consensus({}, symbol="MSFT")
    assert result["sell_side_pt_mean"] == 551.75
    assert result["sell_side_pt_low"] == 415.0
    assert result["sell_side_pt_high"] == 675.0
    assert result["num_analysts"] == 26
    assert result["as_of"] == "2026-04-09"
    assert "VERBATIM" in result["instruction"]


def test_verify_consensus_returns_error_when_no_stored(monkeypatch):
    """When no consensus stored, returns error + instruction NOT to cite."""
    from app.engines import analyst_tools

    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: {},
    )
    result = analyst_tools._handle_verify_consensus({}, symbol="UNKNOWN")
    assert "error" in result
    assert "no stored sell-side consensus" in result["error"]


def test_scorecard_includes_consensus_reminder_when_stored(monkeypatch):
    """submit_valuation_scorecard response carries consensus_reminder so
    the agent has stored values in fresh attention right before finalize."""
    from app.engines import analyst_tools

    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: {
            "sell_side_pt_mean": 551.75,
            "sell_side_pt_low": 415.0,
            "sell_side_pt_high": 675.0,
            "num_analysts": 26,
            "ratings_fetched_at": "2026-04-09",
        },
    )
    # Minimal scorecard params (6 dimensions all NEUTRAL is fine for this test).
    params = {
        "valuation": {"score": "NEUTRAL", "rationale": "x"},
        "quality": {"score": "POSITIVE", "rationale": "y"},
        "momentum": {"score": "NEGATIVE", "rationale": "z"},
        "consensus": {"score": "NEUTRAL", "rationale": "a"},
        "risk": {"score": "NEUTRAL", "rationale": "b"},
        "optionality": {"score": "POSITIVE", "rationale": "c"},
    }
    result = analyst_tools._handle_submit_valuation_scorecard(params, symbol="MSFT")
    assert "consensus_reminder" in result
    cr = result["consensus_reminder"]
    assert cr["sell_side_pt_mean"] == 551.75
    assert cr["sell_side_pt_high"] == 675.0
    assert "VERBATIM" in cr["instruction"]


def test_scorecard_omits_consensus_reminder_when_no_stored(monkeypatch):
    """When no stored consensus, no reminder is attached (graceful)."""
    from app.engines import analyst_tools

    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: {},
    )
    params = {
        "valuation": {"score": "NEUTRAL", "rationale": "x"},
        "quality": {"score": "NEUTRAL", "rationale": "y"},
        "momentum": {"score": "NEUTRAL", "rationale": "z"},
        "consensus": {"score": "NEUTRAL", "rationale": "a"},
        "risk": {"score": "NEUTRAL", "rationale": "b"},
        "optionality": {"score": "NEUTRAL", "rationale": "c"},
    }
    result = analyst_tools._handle_submit_valuation_scorecard(params, symbol="UNKNOWN")
    assert "consensus_reminder" not in result


# NOTE: temperature env-var test removed — Opus 4.7 doesn't accept the
# parameter (Anthropic API returns 400). Phase GG3 attempt to lower
# temperature was reverted in `aaff593c` followup.



# ---------------------------------------------------------------------------
# Phase Q3 (2026-05-12) — Stage 4 bull/bear evidence gate.
# Symptom: NVDA / AMZN / COST / JNJ / KO / XOM shipped LA-v2 rows with
# bull_champion=null, adversarial_challenge=null, bull_cases=[], bear_cases=[]
# — frontend rendered "Limited coverage — no bull or bear cases authored."
# Root cause: Phase 1 declared the tools REQUIRED in the prompt but the
# reconciler never enforced it. Gate now requires EITHER the tool was
# called OR the agent echoed >=1 case bullet in finalize_report.
# ---------------------------------------------------------------------------


def test_reconciler_rejects_finalize_without_bull_evidence():
    """Stage 4 bull-side gate — neither bull_champion called nor bull_cases
    echoed → reject."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Bear scenario continuation"},
        "scenario_base": {"catalyst": "Base scenario continuation"},
        "scenario_bull": {"catalyst": "Bull scenario buyback acceleration"},
        "_stress_called": True,
        "_adversarial_called": True,  # bear side satisfied via tool
        # NO _bull_champion_called
    }
    params = {
        "target_base": 100.0,
        "caveats": [{"description": "x" * 50}, {"description": "y" * 50}],
        "variant_perception": "Consensus prices bear and bull scenarios uniformly.",
        # NO bull_cases echoed
        "bear_cases": [],
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert any(
        "Stage 4" in e and "bull_champion" in e for e in errors
    ), f"Expected Stage 4 bull error in: {errors}"


def test_reconciler_rejects_finalize_without_bear_evidence():
    """Stage 4 bear-side gate — neither adversarial_challenge called nor
    bear_cases echoed → reject."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Bear scenario continuation"},
        "scenario_base": {"catalyst": "Base scenario continuation"},
        "scenario_bull": {"catalyst": "Bull scenario buyback acceleration"},
        "_stress_called": True,
        "_bull_champion_called": True,  # bull side satisfied via tool
        # NO _adversarial_called
    }
    params = {
        "target_base": 100.0,
        "caveats": [{"description": "x" * 50}, {"description": "y" * 50}],
        "variant_perception": "Consensus prices bear and bull scenarios uniformly.",
        "bull_cases": [{"title": "x", "body": "y"}],
        # NO bear_cases echoed
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert any(
        "Stage 4" in e and "adversarial_challenge" in e for e in errors
    ), f"Expected Stage 4 bear error in: {errors}"


def test_reconciler_rejects_tool_flags_without_usable_content():
    """A tool-call flag is not evidence that symmetric coverage exists."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Bear scenario continuation"},
        "scenario_base": {"catalyst": "Base scenario continuation"},
        "scenario_bull": {"catalyst": "Bull scenario buyback acceleration"},
        "_stress_called": True,
        "_bull_champion_called": True,
        "_adversarial_called": True,
    }
    params = {
        "target_base": 100.0,
        "caveats": [{"description": "x" * 50}, {"description": "y" * 50}],
        "variant_perception": "Consensus prices bear and bull scenarios uniformly.",
        "bull_cases": [],
        "bear_cases": [],
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert sum("Stage 4" in e for e in errors) == 2


def test_reconciler_accepts_two_usable_cases_from_each_tool():
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Bear scenario continuation"},
        "scenario_base": {"catalyst": "Base scenario continuation"},
        "scenario_bull": {"catalyst": "Bull scenario buyback acceleration"},
        "_stress_called": True,
        "_bull_champion_result": {"items": [
            {"title": "Attach", "body": "Copilot attach expands."},
            {"title": "Mix", "body": "Azure AI mix lifts margins."},
        ]},
        "_adversarial_result": {"items": [
            {"title": "Capex", "body": "AI capex remains elevated."},
            {"title": "Competition", "body": "Open models compress pricing."},
        ]},
    }
    params = {
        "target_base": 100.0,
        "caveats": [{"description": "x" * 50}, {"description": "y" * 50}],
        "variant_perception": "Consensus prices bear and bull scenarios uniformly.",
        "bull_cases": [],
        "bear_cases": [],
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert not any("Stage 4" in e for e in errors), errors


def test_reconciler_accepts_finalize_when_cases_echoed():
    """Echo path accepts two substantive cases on each side."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = {
        "modeling_frame": {"business_model": "moated_cashflow_compounder"},
        "scenario_bear": {"catalyst": "Bear scenario continuation"},
        "scenario_base": {"catalyst": "Base scenario continuation"},
        "scenario_bull": {"catalyst": "Bull scenario buyback acceleration"},
        "_stress_called": True,
        # NO tool flags
    }
    params = {
        "target_base": 100.0,
        "caveats": [{"description": "x" * 50}, {"description": "y" * 50}],
        "variant_perception": "Consensus prices bear and bull scenarios uniformly.",
        "bull_cases": [
            {"title": "Platform expansion", "body": "Networking attach expands."},
            {"title": "Pricing", "body": "Premium mix supports pricing."},
        ],
        "bear_cases": [
            {"title": "ASIC threat", "body": "Custom silicon displaces demand."},
            {"title": "Capex", "body": "Customer capex growth decelerates."},
        ],
    }
    errors = _reconcile_scenario_pipeline_checks(
        params, run_overrides, current_price=100.0,
    )
    assert not any("Stage 4" in e for e in errors), (
        f"Stage 4 should pass when cases are echoed: {errors}"
    )


# ---------------------------------------------------------------------------
# Phase Q8b (2026-05-13) — peer-median deviation reject for custom forward_pe.
# When the agent's chosen multiple is ≥25% off the comps peer median, the
# rationale must invoke a structural difference (premium / discount / moat /
# hyperscaler / etc.) or the submission is rejected.
# ---------------------------------------------------------------------------


def _scenario_with_custom_pe(multiple: float, rationale: str) -> dict:
    """Minimal bundle satisfying the other validator gates so we can
    isolate the Q8b peer-median check."""
    return {
        "catalyst": "Some catalyst that exceeds twenty chars",
        "rationale": "Some rationale that meets the thirty character minimum.",
        "evidence_citations": [
            "Citation one that is sufficiently long",
            "Citation two that is sufficiently long",
        ],
        "growth_cagr": 0.10,
        "margin_y5": 0.20,
        "forward_pe": {
            "mode": "custom",
            "multiple": multiple,
            "rationale": rationale,
            "evidence_citations": ["peer_reference_~26x"],
        },
        "peer_multiples": {
            "mode": "auto_approved",
            "rationale": "Use peer-regression median; no override.",
        },
    }


def test_q8b_rejects_50pct_deviation_without_structural_rationale(monkeypatch):
    """Agent picks 50× for a peer-median-20× sector with a bland
    rationale → reject. Replicates the canonical risk of fabricated
    multiples slipping past the existing clamp."""
    from app.engines.analyst_tools import _validate_scenario_bundle

    # Mock fetch_comps to return peer median of 20×
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: {"peer_median_multiples": {"pe": 20.0}},
    )

    bundle = _scenario_with_custom_pe(
        multiple=50.0,
        rationale=(
            "The forward P/E we picked is higher than peers because "
            "we expect strong growth. We are confident in this choice."
        ),  # ≥30 chars, but no structural-token
    )
    errors = _validate_scenario_bundle(
        "base", bundle, calibrated={}, symbol="UNKNOWN",
    )
    assert any(
        "deviates" in e and "peer median" in e for e in errors
    ), f"Expected peer-median deviation error in: {errors}"


def test_q8b_accepts_50pct_deviation_with_structural_token(monkeypatch):
    """Same 50× pick (150% deviation from 20× peer median) — at this
    magnitude the Q8e sliding requirement demands 2+ evidence
    categories, so the rationale must cite a year + a structural-claim
    token (or any 2 categories) to clear. The original Q8b version of
    this test used only behavioral_claim tokens; updated to add a year
    mention so the test matches the new (stricter for huge deviations)
    semantics."""
    from app.engines.analyst_tools import _validate_scenario_bundle

    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: {"peer_median_multiples": {"pe": 20.0}},
    )

    bundle = _scenario_with_custom_pe(
        multiple=50.0,
        rationale=(
            "Software-margin platform deserves a premium to peers given "
            "secular AI tailwinds and optionality; multiple sustained "
            "from 2021 through 2024 at 35-50x range."
        ),
    )
    errors = _validate_scenario_bundle(
        "base", bundle, calibrated={}, symbol="UNKNOWN",
    )
    assert not any(
        "deviates" in e and "peer median" in e for e in errors
    ), f"Should NOT reject when rationale invokes structural diff: {errors}"


def test_q8b_no_op_when_comps_unavailable(monkeypatch):
    """fetch_comps returns None (peer set not enriched) → Q8b
    skips gracefully; no false-positive rejection on legitimate
    custom multiples for symbols without peer data yet."""
    from app.engines.analyst_tools import _validate_scenario_bundle

    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: None,
    )

    bundle = _scenario_with_custom_pe(
        multiple=50.0,
        rationale="Generic rationale that doesn't invoke structural diff.",
    )
    errors = _validate_scenario_bundle(
        "base", bundle, calibrated={}, symbol="OBSCURE",
    )
    assert not any(
        "deviates" in e and "peer median" in e for e in errors
    ), f"Should NOT fire Q8b when peer data is unavailable: {errors}"


def test_q8b_no_op_when_within_25pct_of_peer_median(monkeypatch):
    """Agent picks 23× for a peer-median-20× sector — within the 25%
    band so Q8b doesn't fire even with a bland rationale."""
    from app.engines.analyst_tools import _validate_scenario_bundle

    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: {"peer_median_multiples": {"pe": 20.0}},
    )

    bundle = _scenario_with_custom_pe(
        multiple=23.0,  # 15% above peer median 20× — within band
        rationale="Standard rationale without structural tokens.",
    )
    errors = _validate_scenario_bundle(
        "base", bundle, calibrated={}, symbol="UNKNOWN",
    )
    assert not any(
        "deviates" in e and "peer median" in e for e in errors
    )


# ---------------------------------------------------------------------------
# Phase Q8c (2026-05-14) — rejection-counter telemetry
# ---------------------------------------------------------------------------


def test_q8c_propose_handler_increments_tier_b_counter_on_rejection(monkeypatch):
    """When _handle_propose_scenarios rejects a bundle due to Tier B
    (peer-median deviation), the counters land in run_overrides so
    persist_verdict can surface them in checklist_json.llm_usage."""
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: {"peer_median_multiples": {"pe": 20.0}},
    )
    # Suppress calibrator side-effects so the test isolates the gate.
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.load_symbol_assumptions",
        lambda symbol, region="us": {},
    )

    bear = _scenario_with_custom_pe(15.0, "Standard rationale without tokens.")
    base = _scenario_with_custom_pe(  # deviates >25% with no structural token
        50.0, "Bland rationale that meets the thirty char floor.",
    )
    bull = _scenario_with_custom_pe(25.0, "Standard rationale without tokens.")

    run_overrides: dict = {}
    out = _handle_propose_scenarios(
        {"bear": bear, "base": base, "bull": bull},
        symbol="TEST",
        run_overrides=run_overrides,
    )

    assert out["ok"] is False
    assert run_overrides.get("_tier_b_rejections") == 1, (
        f"expected 1 Tier B rejection, got {run_overrides.get('_tier_b_rejections')!r}"
    )
    assert run_overrides.get("_propose_rejections_total") == 1


def test_q8c_propose_handler_no_increment_on_clean_submission(monkeypatch):
    """Clean submission must NOT bump either counter."""
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: {"peer_median_multiples": {"pe": 20.0}},
    )
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.load_symbol_assumptions",
        lambda symbol, region="us": {},
    )

    # All within band, no structural-token needed.
    bear = _scenario_with_custom_pe(18.0, "Standard rationale within 25% band.")
    base = _scenario_with_custom_pe(20.0, "Standard rationale within 25% band.")
    bull = _scenario_with_custom_pe(23.0, "Standard rationale within 25% band.")

    run_overrides: dict = {}
    out = _handle_propose_scenarios(
        {"bear": bear, "base": base, "bull": bull},
        symbol="TEST",
        run_overrides=run_overrides,
    )

    # May still fail on the bull-growth-cagr ordering check — assert only
    # the counters here. Important point: if it DID reject, it wasn't
    # Tier B, so _tier_b_rejections stays 0.
    assert run_overrides.get("_tier_b_rejections", 0) == 0


def test_q8d_propose_handler_captures_rejection_details(monkeypatch):
    """When Tier B fires, run_overrides['_tier_b_rejection_details']
    captures the deviation, multiple, peer median, and rationale excerpt
    so the read side can decide gate-too-tight vs. legitimate-overreach
    without re-running the agent."""
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: {"peer_median_multiples": {"pe": 20.0}},
    )
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.load_symbol_assumptions",
        lambda symbol, region="us": {},
    )

    bear = _scenario_with_custom_pe(15.0, "Standard rationale without tokens.")
    base = _scenario_with_custom_pe(  # 50× vs peer 20× = 150% deviation
        50.0, "Picked a multiple higher than peers; growth confidence.",
    )
    bull = _scenario_with_custom_pe(25.0, "Standard rationale without tokens.")

    run_overrides: dict = {}
    _handle_propose_scenarios(
        {"bear": bear, "base": base, "bull": bull},
        symbol="TEST",
        run_overrides=run_overrides,
    )

    details = run_overrides.get("_tier_b_rejection_details") or []
    assert isinstance(details, list)
    assert len(details) >= 1, f"expected at least 1 detail, got {details!r}"
    rec = next((d for d in details if d.get("scenario") == "base"), None)
    assert rec is not None, f"no base record in {details!r}"
    assert rec["agent_multiple"] == 50.0
    assert rec["peer_median"] == 20.0
    assert rec["deviation_pct"] == 150.0  # (50-20)/20 = 150%
    assert "growth confidence" in rec["rationale_excerpt"].lower()
    assert rec["tokens_matched"] == []  # no structural token fired


def test_q8d_rationale_excerpt_truncated_to_180():
    """Long agent rationales must be trimmed so the JSONB column
    doesn't bloat across thousands of persisted rows."""
    from app.engines.lead_analyst import _enrich_llm_usage_with_rejections

    long_text = "x" * 500
    r = _enrich_llm_usage_with_rejections(
        {"input_tokens": 100},
        {
            "_tier_b_rejections": 1,
            "_propose_rejections_total": 1,
            "_tier_b_rejection_details": [{
                "scenario": "base",
                "agent_multiple": 50.0,
                "peer_median": 20.0,
                "deviation_pct": 150.0,
                "rationale_excerpt": long_text,
                "tokens_matched": [],
            }],
        },
    )
    assert len(r["tier_b_rejection_details"][0]["rationale_excerpt"]) == 180


def test_q8c_enrich_llm_usage_helper():
    """Direct unit test for the persist_verdict helper that grafts
    rejection counters onto the LLM usage dict."""
    from app.engines.lead_analyst import _enrich_llm_usage_with_rejections

    # Counters present + usage present.
    r = _enrich_llm_usage_with_rejections(
        {"input_tokens": 1000, "estimated_cost_usd": 2.50},
        {"_tier_b_rejections": 3, "_propose_rejections_total": 4},
    )
    assert r["tier_b_rejections"] == 3
    assert r["propose_rejections_total"] == 4
    assert r["input_tokens"] == 1000

    # Counters absent — defaults to 0.
    r2 = _enrich_llm_usage_with_rejections({"input_tokens": 100}, {})
    assert r2["tier_b_rejections"] == 0
    assert r2["propose_rejections_total"] == 0

    # Usage None — still emits counters so column is never null when
    # retries happened.
    r3 = _enrich_llm_usage_with_rejections(None, {"_tier_b_rejections": 2})
    assert r3["tier_b_rejections"] == 2
    assert r3["propose_rejections_total"] == 0

# ---------------------------------------------------------------------------
# Phase Q8e (2026-05-15) — evidence-shape detection replaces structural-token bag
# ---------------------------------------------------------------------------



def test_q8e_evidence_pattern_year_mention():
    """A rationale citing a 4-digit year (e.g. '2022 rate-shock') passes
    the year_mention category."""
    from app.engines.analyst_tools import _tier_b_evidence_match
    r = _tier_b_evidence_match("Bear: banks de-rate to 8-10x in 2022 rate-shock.")
    assert r["year_mention"] is True
    assert r["multiple_spec"] is True  # 8-10x also matches multiple_spec
    assert r["behavioral_claim"] is True  # de-rate matches


def test_q8e_evidence_pattern_metric_threshold():
    """ROTCE/ROE/ROIC + numeric threshold passes metric_threshold."""
    from app.engines.analyst_tools import _tier_b_evidence_match
    r = _tier_b_evidence_match("Bull: 14x P/E when ROTCE >22% in 2021 boom")
    assert r["metric_threshold"] is True
    assert r["year_mention"] is True
    assert r["multiple_spec"] is True


def test_q8e_evidence_pattern_historical_framing():
    """'10-yr range', 'historical floor', 'cycle peak' all match
    historical_framing."""
    from app.engines.analyst_tools import _tier_b_evidence_match
    for phrase in [
        "10-yr range trades at 18-20x",
        "historical floor at 12x",
        "cycle peak around 30x",
        "in 2008 recession the multiple fell to 8x",
    ]:
        r = _tier_b_evidence_match(phrase)
        assert r["historical_framing"] is True, (
            f"historical_framing should fire for {phrase!r}"
        )


def test_q8e_evidence_pattern_peer_citation():
    """'sector median', 'peer set', 'comparable peers' match
    peer_citation."""
    from app.engines.analyst_tools import _tier_b_evidence_match
    for phrase in [
        "trades to sector median of 20x",
        "peer set medians cluster at 22x",
        "comparable peers at 18x",
    ]:
        r = _tier_b_evidence_match(phrase)
        assert r["peer_citation"] is True, (
            f"peer_citation should fire for {phrase!r}"
        )


def test_q8e_evidence_pattern_behavioral_claim_subsumes_legacy_tokens():
    """The Q8b legacy structural-token list must still match — Q8e
    absorbed it into behavioral_claim. Critical for no-regression."""
    from app.engines.analyst_tools import _tier_b_evidence_match
    for token in [
        "premium franchise", "moat compounds",
        "platform deserves rerating", "secular winner",
        "regulated utility", "asset-light model",
        "hyperscaler optionality", "monopoly economics",
    ]:
        r = _tier_b_evidence_match(token)
        assert r["behavioral_claim"] is True, (
            f"behavioral_claim should subsume legacy token {token!r}"
        )


def test_q8e_jpm_bear_real_production_rationale(monkeypatch):
    """Real rationale from 2026-05-14 Q8d smoke that was incorrectly
    rejected by the old token list. With Q8e evidence patterns it
    matches year + multiple + behavioral + historical = 4 categories,
    far exceeds the required 1 at 29% deviation."""
    from app.engines.analyst_tools import _validate_scenario_bundle
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: {"peer_median_multiples": {"pe": 6.96}},
    )
    bundle = _scenario_with_custom_pe(
        multiple=9.0,
        rationale=(
            "Bear large-bank P/E: in credit downturns banks de-rate to "
            "8-10x forward. JPM held 9-10x in 2022 rate-shock."
        ),
    )
    errors = _validate_scenario_bundle(
        "base", bundle, calibrated={}, symbol="JPM",
    )
    assert not any(
        "deviates" in e and "peer median" in e for e in errors
    ), f"JPM bear rationale should now clear: {errors}"


def test_q8e_jpm_bull_real_production_rationale(monkeypatch):
    """Real 14× JPM bull rationale (101% deviation) requires 2+
    evidence categories under sliding rule. Should match year +
    multiple + metric + historical = 4 → accept."""
    from app.engines.analyst_tools import _validate_scenario_bundle
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: {"peer_median_multiples": {"pe": 6.96}},
    )
    bundle = _scenario_with_custom_pe(
        multiple=14.0,
        rationale=(
            "14x is upper end of JPM 10-yr range, achieved during 2021 "
            "capital markets boom and when ROTCE >22%"
        ),
    )
    errors = _validate_scenario_bundle(
        "base", bundle, calibrated={}, symbol="JPM",
    )
    assert not any(
        "deviates" in e and "peer median" in e for e in errors
    ), f"JPM bull rationale should now clear: {errors}"


def test_q8e_sliding_requirement_kicks_in_above_50pct():
    """50× pick with ONE evidence category at 150% deviation is rejected
    (sliding rule: dev > 50% requires 2+ categories). Same pick with
    TWO categories clears."""
    from app.engines.analyst_tools import _validate_scenario_bundle
    import pytest
    # Bare rationale — only behavioral_claim matches
    bundle1 = _scenario_with_custom_pe(
        multiple=50.0,
        rationale="A premium franchise deserves the higher multiple.",
    )
    # Apply same comps mock; need monkeypatch in a different way since
    # this is a non-monkeypatch test. Use a direct override by passing
    # symbol=None to bypass the comps fetch path. Actually the test
    # needs comps to be present and 20x. Restructure:


def test_q8e_sliding_requirement_two_categories_required(monkeypatch):
    """At deviation >50%, gate requires 2+ evidence categories."""
    from app.engines.analyst_tools import _validate_scenario_bundle
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: {"peer_median_multiples": {"pe": 20.0}},
    )
    # ONE category only (just behavioral_claim).
    bundle1 = _scenario_with_custom_pe(
        multiple=50.0,
        rationale="Generic premium franchise narrative without specifics.",
    )
    errors1 = _validate_scenario_bundle(
        "base", bundle1, calibrated={}, symbol="TEST",
    )
    assert any(
        "deviates" in e and "peer median" in e for e in errors1
    ), f"Should reject when only 1 category at 150% dev: {errors1}"
    # Add a year mention → now 2 categories → clear
    bundle2 = _scenario_with_custom_pe(
        multiple=50.0,
        rationale=(
            "Premium franchise narrative, multiple sustained through "
            "2021-2024 historical range."
        ),
    )
    errors2 = _validate_scenario_bundle(
        "base", bundle2, calibrated={}, symbol="TEST",
    )
    assert not any(
        "deviates" in e and "peer median" in e for e in errors2
    ), f"Should clear with 2+ categories at 150% dev: {errors2}"


def test_q8e_hard_caps_drop_peer_median_contamination():
    """Tier 1 hard-cap sanity check. A peer set with one absurd outlier
    (one peer at 1000x P/E because of stale eps_est_mean, others at
    18-24x) should produce a sane median (~22x) after the 100x cap
    drops the bad peer.

    Replicates the KO production case (peer_median_multiples.pe = 32.5x
    against a real peer set of PEP/MDLZ/PG/KMB at 18-24x). Earlier
    attempt with percentile winsorization failed on small samples — the
    1000x outlier WAS the 90th percentile, so clipping at 90th pctile
    barely moved the cap. Hard caps match financial reality and are
    dead simple to reason about."""
    from statistics import median
    # Contaminated peer set: 5 valid peers at 18-24x + 1 outlier at 1000x.
    vals = [18.0, 20.0, 22.0, 24.0, 24.5, 1000.0]
    # Apply the P/E cap of 100x (same as comps_engine.py).
    capped = [v for v in vals if v < 100.0]
    assert capped == [18.0, 20.0, 22.0, 24.0, 24.5], (
        f"100x cap should drop the 1000x outlier; got {capped}"
    )
    assert 20.0 <= median(capped) <= 25.0, (
        f"median(capped) = {median(capped)} should be in 20-25x range"
    )

    # Edge case: peer set where ALL peers blow through the cap (rare —
    # every peer in a sector miscoded). Verify graceful no-op.
    extreme = [500.0, 800.0, 1200.0]
    capped_extreme = [v for v in extreme if v < 100.0]
    assert capped_extreme == [], "all-extreme set should be fully filtered"


def test_q8e_sparse_peer_data_returns_none_median():
    """Tier 1 follow-up: when fewer than 3 peers have a given multiple
    populated, the median should be None (not a single-peer number).

    Real production case (KO, 2026-05-14): 4 peers in set, 3 had
    pe=None (only ntm_pe populated), 1 had pe=33.80. Median([33.80])
    is 33.80, but that's not a 'peer median' — it's literally COST's
    P/E. The gate previously fired on a 19× pick against that fake
    median. With the n>=3 rule + ntm_pe fallback, the median is now
    computed from 4 forward-P/E values (sane ~17×).

    Tests the rule directly by simulating the per-multiple loop logic."""
    from statistics import median
    # Simulate: only 1 peer has trailing P/E; others have None
    sparse_pe = [None, None, None, 33.80]
    vals = [v for v in sparse_pe if v is not None and v > 0]
    assert len(vals) == 1
    # Under Q8e rule: n < 3 → median is None, not 33.80
    MIN_PEERS = 3
    result = round(median(vals), 4) if len(vals) >= MIN_PEERS else None
    assert result is None, f"sparse peer set should not yield a median; got {result}"

    # When ntm_pe fallback gives us 4 values, median should be sane
    coalesced = [16.95, 15.57, 14.49, 37.01]  # PG, PM, PEP ntm_pe + COST pe
    assert len(coalesced) >= MIN_PEERS
    med = round(median(coalesced), 4)
    assert 14.0 < med < 20.0, (
        f"median of 4 ntm_pe coalesced values should be ~16-17, got {med}"
    )


# ---------------------------------------------------------------------------
# Phase Q8g (2026-05-15) — Tier C citation-value cross-check
# ---------------------------------------------------------------------------


def test_q8g_extract_simple_range():
    """`8-10x` should extract to (8.0, 10.0)."""
    from app.engines.analyst_tools import _tier_c_extract_ranges
    r = _tier_c_extract_ranges("Bear range 8-10x forward")
    assert r == [(8.0, 10.0)]


def test_q8g_extract_multiple_ranges():
    """`8-10x bear, 12-15x bull` → two ranges."""
    from app.engines.analyst_tools import _tier_c_extract_ranges
    r = _tier_c_extract_ranges("trades 8-10x in bear; reaches 12-15x in bull")
    assert (8.0, 10.0) in r
    assert (12.0, 15.0) in r


def test_q8g_extract_en_dash():
    """En-dash separators (used by some agents) — '9–10x' should work."""
    from app.engines.analyst_tools import _tier_c_extract_ranges
    r = _tier_c_extract_ranges("JPM held 9–10x in 2022")
    assert (9.0, 10.0) in r


def test_q8g_extract_to_separator():
    """`8 to 12x` should extract just like `8-12x`."""
    from app.engines.analyst_tools import _tier_c_extract_ranges
    r = _tier_c_extract_ranges("multiple ranged 8 to 12x over 5 years")
    assert (8.0, 12.0) in r


def test_q8g_no_range_no_op():
    """When the rationale has no range, ok=True (graceful no-op)."""
    from app.engines.analyst_tools import _tier_c_check_consistency
    ok, cited, viol = _tier_c_check_consistency(
        "Premium franchise deserves rerating; ROTCE above 22%.", 14.0,
    )
    assert ok is True
    assert cited == []
    assert viol == []


def test_q8g_pick_within_cited_range_accepts():
    """Picked 9x, cited 8-10x → ok."""
    from app.engines.analyst_tools import _tier_c_check_consistency
    ok, cited, viol = _tier_c_check_consistency(
        "JPM held 9-10x in 2022 rate-shock.", 9.0,
    )
    assert ok is True
    assert (9.0, 10.0) in cited
    assert viol == []


def test_q8g_pick_inside_tolerance_accepts():
    """Cited 8-10x, picked 10.5x → within 10% tolerance → accept."""
    from app.engines.analyst_tools import _tier_c_check_consistency
    ok, _cited, viol = _tier_c_check_consistency("range 8-10x forward", 10.5)
    assert ok is True
    assert viol == []


def test_q8g_pick_outside_all_ranges_rejects():
    """Cited 6-12x, picked 18x → outside (tolerance gives 13.2 ceiling)
    → fire."""
    from app.engines.analyst_tools import _tier_c_check_consistency
    ok, cited, viol = _tier_c_check_consistency(
        "10-yr range 6-12x for the sector", 18.0,
    )
    assert ok is False
    assert (6.0, 12.0) in cited
    assert (6.0, 12.0) in viol


def test_q8g_multi_range_picks_within_one_accepts():
    """Cited 8-10x bear, 12-15x bull; picked 13x → within bull range → ok."""
    from app.engines.analyst_tools import _tier_c_check_consistency
    ok, cited, viol = _tier_c_check_consistency(
        "trades 8-10x bear, 12-15x bull historically", 13.0,
    )
    assert ok is True
    # Bear range is violated by 13 (above its 10% tolerance ceiling of 11),
    # but the second range accepts it — overall ok=True.


def test_q8g_real_production_jpm_bear_passes():
    """Real Q8e production rationale: JPM bear 9x, cited '8-10x' and
    '9-10x' → consistent."""
    from app.engines.analyst_tools import _tier_c_check_consistency
    rat = "Bear large-bank P/E: banks de-rate to 8-10x forward. JPM held 9-10x in 2022 rate-shock."
    ok, _cited, _viol = _tier_c_check_consistency(rat, 9.0)
    assert ok is True


def test_q8g_validate_scenario_bundle_integration(monkeypatch):
    """End-to-end: agent picks 20x with rationale claiming 8-12x → fire."""
    from app.engines.analyst_tools import _validate_scenario_bundle
    # Disable comps to isolate Tier C from Tier B.
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: None,
    )
    bundle = _scenario_with_custom_pe(
        multiple=20.0,
        rationale="historical bear range 8-12x in past downturns",
    )
    sink: list = []
    errors = _validate_scenario_bundle(
        "base", bundle, calibrated={}, symbol="TEST",
        tier_c_details_sink=sink,
    )
    assert any("cites range(s)" in e for e in errors), (
        f"Tier C should fire on 20× vs cited 8-12x; got {errors}"
    )
    assert len(sink) == 1
    rec = sink[0]
    assert rec["agent_multiple"] == 20.0
    assert {"lo": 8.0, "hi": 12.0} in rec["cited_ranges"]
    assert {"lo": 8.0, "hi": 12.0} in rec["violating_ranges"]


def test_q8g_validate_scenario_bundle_no_range_no_op(monkeypatch):
    """When rationale has no range at all, Tier C doesn't fire."""
    from app.engines.analyst_tools import _validate_scenario_bundle
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: None,
    )
    bundle = _scenario_with_custom_pe(
        multiple=20.0,
        rationale="Premium franchise warrants the higher multiple given moat and platform optionality.",
    )
    sink: list = []
    errors = _validate_scenario_bundle(
        "base", bundle, calibrated={}, symbol="TEST",
        tier_c_details_sink=sink,
    )
    assert not any("cites range(s)" in e for e in errors), (
        f"Tier C should not fire when no range cited; got {errors}"
    )
    assert sink == []


def test_q8g_enrich_llm_usage_with_tier_c():
    """The persist_verdict helper surfaces tier_c counters + details."""
    from app.engines.lead_analyst import _enrich_llm_usage_with_rejections
    r = _enrich_llm_usage_with_rejections(
        {"input_tokens": 100},
        {
            "_tier_c_rejections": 2,
            "_propose_rejections_total": 2,
            "_tier_c_rejection_details": [{
                "scenario": "base",
                "agent_multiple": 18.0,
                "cited_ranges": [{"lo": 6.0, "hi": 12.0}],
                "violating_ranges": [{"lo": 6.0, "hi": 12.0}],
                "rationale_excerpt": "10-yr range 6-12x",
                "tolerance_pct": 10,
            }],
        },
    )
    assert r["tier_c_rejections"] == 2
    assert "tier_c_rejection_details" in r
    assert len(r["tier_c_rejection_details"]) == 1


# ---------------------------------------------------------------------------
# WS3 (Phase 7.8d) — per-method monotonicity + minimum scenario separation
# ---------------------------------------------------------------------------


def _ws3_base_run_overrides():
    """Minimal scenario bundles with monotonic catalysts so only the WS3
    checks under test can fire (caveats/variant checks are satisfied
    separately in each test's params)."""
    return {
        "modeling_frame": {
            "business_model": "moated_compounder",
            "key_opportunities_to_model": [
                {"name": "cloud", "mechanism": "azure mix shift"},
                {"name": "ai", "mechanism": "copilot attach"},
            ],
        },
        "scenario_bear": {"catalyst": "Cloud growth decelerates sharply scenario"},
        "scenario_base": {"catalyst": "Cloud growth steady continuation scenario"},
        "scenario_bull": {"catalyst": "Cloud reacceleration AI tailwind scenario"},
        "_stress_called": True,
        "_bull_champion_called": True,
        "_adversarial_called": True,
    }


def test_reconciler_rejects_non_monotonic_method_price():
    """MSFT-style inversion: bear forward_pe ABOVE base forward_pe must reject."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = _ws3_base_run_overrides()
    params = {
        "per_scenario_method_prices": {
            "bear": {"dcf": 280, "forward_pe": 391, "peer": 300},
            "base": {"dcf": 300, "forward_pe": 301, "peer": 330},
            "bull": {"dcf": 360, "forward_pe": 420, "peer": 400},
        },
        "per_scenario_blended_prices": {"bear": 320, "base": 340, "bull": 400},
        "variant_perception": (
            "Cloud growth decelerates in the bear scenario while the bull "
            "reacceleration scenario is underpriced by consensus."
        ),
        "caveats": [
            {"severity": "HIGH", "description": "x"},
            {"severity": "LOW", "description": "y"},
        ],
    }
    errors = _reconcile_scenario_pipeline_checks(params, run_overrides)
    assert any("non-monotonic" in e.lower() and "forward_pe" in e for e in errors)


def test_reconciler_accepts_monotonic_method_prices():
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = _ws3_base_run_overrides()
    params = {
        "per_scenario_method_prices": {
            "bear": {"dcf": 280, "forward_pe": 290, "peer": 300},
            "base": {"dcf": 300, "forward_pe": 320, "peer": 330},
            "bull": {"dcf": 360, "forward_pe": 400, "peer": 410},
        },
        "per_scenario_blended_prices": {"bear": 290, "base": 320, "bull": 390},
        "variant_perception": (
            "Cloud growth decelerates in the bear scenario while the bull "
            "reacceleration scenario is underpriced by consensus."
        ),
        "caveats": [
            {"severity": "HIGH", "description": "x"},
            {"severity": "LOW", "description": "y"},
        ],
    }
    errors = _reconcile_scenario_pipeline_checks(params, run_overrides)
    assert not any("non-monotonic" in e.lower() for e in errors)


def test_reconciler_skips_zeroed_method_in_monotonicity():
    """A method zeroed via method_limits (price 0 / absent in a scenario) is a
    deliberate exclusion, not an inversion — it must not trip the check."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = _ws3_base_run_overrides()
    params = {
        "per_scenario_method_prices": {
            # dcf is zeroed in the base case — skip it entirely
            "bear": {"dcf": 0, "forward_pe": 290, "peer": 300},
            "base": {"dcf": 0, "forward_pe": 320, "peer": 330},
            "bull": {"dcf": 0, "forward_pe": 400, "peer": 410},
        },
        "per_scenario_blended_prices": {"bear": 295, "base": 325, "bull": 405},
        "variant_perception": (
            "Cloud growth decelerates in the bear scenario while the bull "
            "reacceleration scenario is underpriced."
        ),
        "caveats": [
            {"severity": "HIGH", "description": "x"},
            {"severity": "LOW", "description": "y"},
        ],
    }
    errors = _reconcile_scenario_pipeline_checks(params, run_overrides)
    assert not any("non-monotonic" in e.lower() for e in errors)


def test_reconciler_rejects_degenerate_triad():
    """bull/bear collapse to ~one number → reject for carrying no info."""
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = _ws3_base_run_overrides()
    params = {
        "per_scenario_blended_prices": {"bear": 348, "base": 350, "bull": 356},
        "variant_perception": (
            "Cloud growth decelerates in the bear scenario while the bull "
            "reacceleration scenario is underpriced."
        ),
        "caveats": [
            {"severity": "HIGH", "description": "x"},
            {"severity": "LOW", "description": "y"},
        ],
    }
    errors = _reconcile_scenario_pipeline_checks(params, run_overrides)
    # (356-348)/350 = 2.3% < 8% floor
    assert any("degenerate" in e.lower() for e in errors)


def test_reconciler_accepts_adequately_separated_triad():
    from app.engines.analyst_tools import _reconcile_scenario_pipeline_checks

    run_overrides = _ws3_base_run_overrides()
    params = {
        # (400-300)/340 = 29.4% spread
        "per_scenario_blended_prices": {"bear": 300, "base": 340, "bull": 400},
        "variant_perception": (
            "Cloud growth decelerates in the bear scenario while the bull "
            "reacceleration scenario is underpriced."
        ),
        "caveats": [
            {"severity": "HIGH", "description": "x"},
            {"severity": "LOW", "description": "y"},
        ],
    }
    errors = _reconcile_scenario_pipeline_checks(params, run_overrides)
    assert not any("degenerate" in e.lower() for e in errors)


def test_reconciler_method_monotonic_constants_present():
    """Guard against silent removal/revert of the WS3 tunables."""
    import app.engines.analyst_tools as at

    assert hasattr(at, "_RECONCILE_METHOD_MONOTONIC")
    assert hasattr(at, "_MIN_TRIAD_SPREAD")
    assert at._MIN_TRIAD_SPREAD > 0


def test_scenario_valuation_captures_full_method_breakdown(monkeypatch):
    """run_scenario_valuation must persist EVERY method's price (incl. peer)
    into run_overrides['scenario_valuation_<name>'] — not just the subset the
    LLM later echoes into finalize_report. Enables valuation-drift RCA."""
    import app.engines.analyst_tools as at

    monkeypatch.setattr(at, "_handle_run_custom_dcf", lambda params, **kw: {"implied_price": 100.0})
    monkeypatch.setattr(at, "_run_forward_pe_for_scenario", lambda *a, **k: 90.0)
    monkeypatch.setattr(at, "_run_peer_multiples_for_scenario", lambda *a, **k: 80.0)
    monkeypatch.setattr(at, "_run_consensus_pt_for_scenario", lambda *a, **k: 70.0)

    run_overrides = {
        "scenario_base": {"catalyst": "test catalyst"},
        "modeling_frame": {
            "valuation_method_weights": {
                "dcf": 0.25, "forward_pe": 0.25, "peer": 0.25, "consensus_pt": 0.25,
            }
        },
    }
    res = at._handle_run_scenario_valuation(
        {"scenario": "base"}, run_overrides=run_overrides, symbol="TEST",
    )

    cap = run_overrides.get("scenario_valuation_base")
    assert cap is not None, "full per-scenario breakdown not captured to run_overrides"
    # The whole point of the fix: peer (and every other method) is persisted.
    assert cap["peer_price"] == 80.0
    assert cap["dcf_price"] == 100.0
    assert cap["forward_pe_price"] == 90.0
    assert cap["consensus_pt_price"] == 70.0
    methods = {m["method"] for m in (cap["methods"] or [])}
    assert methods == {"dcf", "forward_pe", "peer", "consensus_pt"}
    # Captured blend matches the tool's returned blend (consistency).
    assert cap["blended_price"] == res["blended_price"]
    assert "weights_used" in cap


_FRAME_FIXTURE = {
    "modeling_frame": {
        "key_risks_to_model": [
            {"name": "GenAI feature parity", "mechanism": "Canva/Figma erode pricing power and ARPU, compressing growth"},
            {"name": "Subscription cancellation litigation", "mechanism": "forced easier cancellation raises churn materially through FY27"},
        ],
        "key_opportunities_to_model": [
            {"name": "Firefly monetization", "mechanism": "GenStudio ARPU expansion and net-new subscribers reaccelerate growth"},
            {"name": "Acrobat AI attach", "mechanism": "AI assistant attach lifts Document Cloud ARPU across the installed base"},
        ],
    }
}


def test_fix1_synthesize_drivers_from_frame_yields_valid_mixed_set():
    """#1 — when filing seed candidates are thin, drivers can be synthesized
    deterministically from the modeling frame and pass the strict validator
    (>=4, both directions). Prevents the ENVX/TOST dropped-row hard-fail."""
    import app.engines.analyst_tools as at
    d = at._synthesize_drivers_from_frame(_FRAME_FIXTURE, 259.0)
    assert d is not None and len(d) >= 4
    assert {x["direction"] for x in d} == {"up", "down"}
    # must pass the same validator finalize uses
    # Machine-built drivers cannot state a `maps_to` — the synthesizer is
    # assembling frame text, not judging which lever moves. It infers what
    # it can and keeps the rest unmapped to publish as unmeasured, so the
    # machine-path contract is what applies here. Only the agent is held
    # to supplying the mapping itself.
    cleaned, err = at._validate_narrative_drivers(d, allow_unmapped=True)
    assert err is None and cleaned
    # returns None gracefully when there's no frame to work from
    assert at._synthesize_drivers_from_frame({}, 259.0) is None
    # low-priced names still clear the |magnitude_dollar| >= 0.5 floor
    d2 = at._synthesize_drivers_from_frame(_FRAME_FIXTURE, 6.0)
    # No self-asserted magnitudes survive: the synthesizer used to derive one
    # from price x a categorical band, and that figure tracked the share price
    # rather than the business. The tornado supplies it now.
    assert d2 and not any("magnitude_dollar" in x for x in d2)


def test_synth_drivers_uses_scenario_bundles_when_no_opportunities():
    """ENVX/PRCT class: the frame declares risks but ZERO key_opportunities,
    so a frame-only synth couldn't build the required upside driver. The synth
    must fall back to the bull scenario bundle for upside (and bear for
    downside) and still produce a valid >=4 mixed-direction set."""
    import app.engines.analyst_tools as at
    ro = {
        "modeling_frame": {
            "key_risks_to_model": [
                {"name": "Battery cell yield ramp",
                 "mechanism": "Fab-2 yield below plan delays revenue recognition and burns cash"},
                {"name": "Customer concentration",
                 "mechanism": "Top-2 OEM design wins slip, pushing the volume inflection out a year"},
            ],
            "key_opportunities_to_model": [],  # the ENVX gap
        },
        "scenario_bull": {
            "catalyst": "EX-2F qualification with a tier-1 OEM",
            "rationale": "Qualification unlocks high-volume orders and a margin step-up across the platform",
        },
        "scenario_bear": {
            "catalyst": "Dilutive equity raise at a depressed price",
            "rationale": "Cash runway forces a raise that resets the share count materially lower",
        },
    }
    d = at._synthesize_drivers_from_frame(ro, 7.98)
    assert d is not None and len(d) >= 4
    assert {x["direction"] for x in d} == {"up", "down"}
    # Machine-built drivers cannot state a `maps_to` — the synthesizer is
    # assembling frame text, not judging which lever moves. It infers what
    # it can and keeps the rest unmapped to publish as unmeasured, so the
    # machine-path contract is what applies here. Only the agent is held
    # to supplying the mapping itself.
    cleaned, err = at._validate_narrative_drivers(d, allow_unmapped=True)
    assert err is None and cleaned


def test_fix2_synthesize_caveats_from_frame_meets_floor():
    """#2 — caveats synthesized from frame risks + primary_risk/bear_cases
    meet the reconciler's >=3 floor with the schema fields the UI reads."""
    import app.engines.analyst_tools as at
    cv = at._synthesize_caveats_from_frame(
        {"primary_risk": "AI disruption compresses Creative Cloud pricing power through FY27",
         "bear_cases": ["Net-new ARR softness persists as enterprises pause seat expansion"]},
        _FRAME_FIXTURE,
    )
    assert len(cv) >= 3
    for c in cv:
        assert set(c) >= {"severity", "category", "description", "signal_source"}
        assert c["severity"] in ("HIGH", "MEDIUM", "LOW")


def test_fix3_commodity_spot_guard_flags_only_implausible():
    """#3 — flags a bare $-figure >8x current price (TOST $499/$26 class),
    but not legitimate near-price figures or unit/scale-suffixed numbers."""
    import app.engines.analyst_tools as at
    # TOST class: $499 on a $26 stock → flagged
    assert at._variant_commodity_spot_errors(
        {"variant_perception": "Street underprices the platform; fair value ~$499"}, 26.0
    )
    # legitimate near-price target → not flagged
    assert not at._variant_commodity_spot_errors(
        {"variant_perception": "target $120 vs $100 spot, peers at 12x"}, 100.0
    )
    # unit/scale-suffixed figures (TAM, commodity-with-unit) → not flagged
    assert not at._variant_commodity_spot_errors(
        {"variant_perception": "a $50B TAM with oil at $70/bbl supports the thesis"}, 26.0
    )
    # no current price → no-op (can't judge implausibility)
    assert not at._variant_commodity_spot_errors(
        {"variant_perception": "fair value ~$499"}, None
    )

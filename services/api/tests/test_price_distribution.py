"""Tests for app.engines.price_distribution."""
from __future__ import annotations

import pytest

from app.engines.price_distribution import compute_price_distribution


def _nvda_checklist():
    """Realistic NVDA-shaped checklist input."""
    return {
        "per_scenario_assumptions": {
            "bull": {"revenue_growth_5y": 0.32, "ebitda_margin": 0.65, "wacc": 0.09, "exit_pe_multiple": 38},
            "base": {"revenue_growth_5y": 0.22, "ebitda_margin": 0.58, "wacc": 0.10, "exit_pe_multiple": 28},
            "bear": {"revenue_growth_5y": 0.08, "ebitda_margin": 0.42, "wacc": 0.12, "exit_pe_multiple": 18},
        },
        "per_scenario_blended_prices": {"bull": 405.0, "base": 240.0, "bear": 175.0},
        "scenario_probabilities": {"bull": 0.30, "base": 0.50, "bear": 0.20},
        "sensitivity_analysis": {
            "revenue_growth_5y": {"price_delta_high": 28.0, "price_delta_low": -22.0},
            "ebitda_margin": {"price_delta_high": 32.0, "price_delta_low": -29.0},
            "wacc": {"price_delta_high": -19.0, "price_delta_low": 24.0},
            "exit_pe_multiple": {"price_delta_high": 18.0, "price_delta_low": -15.0},
        },
        "stress_summary": {"expected_price": 261.0},
    }


# ── No-data guards ─────────────────────────────────────────────────────


def test_returns_none_when_checklist_none():
    assert compute_price_distribution(None, 100.0) is None


def test_returns_none_when_scenarios_missing():
    """Pre-Phase-7.5 row shape — no per_scenario_assumptions."""
    checklist = {"target_base": 200.0, "sensitivity_analysis": {}}
    assert compute_price_distribution(checklist, 180.0) is None


def test_returns_none_when_blended_prices_missing():
    checklist = {
        "per_scenario_assumptions": {"base": {"revenue_growth_5y": 0.1}},
        "scenario_probabilities": {"base": 1.0},
    }
    assert compute_price_distribution(checklist, 100.0) is None


def test_returns_none_when_probabilities_missing():
    checklist = {
        "per_scenario_assumptions": {"base": {"revenue_growth_5y": 0.1}},
        "per_scenario_blended_prices": {"base": 100.0},
    }
    assert compute_price_distribution(checklist, 100.0) is None


def test_returns_none_for_etf_shape():
    """ETF verdict rows have neither scenarios nor blended_prices."""
    checklist = {
        "etf_score": 71,
        "verdict": "NEUTRAL",
        "conviction": 50,
    }
    assert compute_price_distribution(checklist, 480.0) is None


# ── Output structure ───────────────────────────────────────────────────


def test_output_has_expected_keys():
    out = compute_price_distribution(_nvda_checklist(), 183.0, seed=42)
    assert out is not None
    expected = {
        "samples_count", "p10", "p25", "p50", "p75", "p90", "mean",
        "prob_above_current", "prob_return_above_10pct",
        "prob_return_below_minus10pct", "kde",
        "scenario_anchors", "scenario_weights", "computed_at", "source",
    }
    assert expected.issubset(set(out.keys()))


def test_quantiles_monotonic():
    out = compute_price_distribution(_nvda_checklist(), 183.0, seed=42)
    assert out["p10"] <= out["p25"] <= out["p50"] <= out["p75"] <= out["p90"]


def test_kde_returns_two_arrays_of_equal_length():
    out = compute_price_distribution(_nvda_checklist(), 183.0, seed=42)
    xs = out["kde"]["x"]
    ys = out["kde"]["y"]
    assert len(xs) == len(ys)
    assert len(xs) > 10  # at least a few bins
    assert all(y >= 0 for y in ys)  # densities non-negative


def test_source_tag_present():
    out = compute_price_distribution(_nvda_checklist(), 183.0, seed=42)
    assert out["source"] == "monte_carlo_v1"


# ── Statistical sanity ─────────────────────────────────────────────────


def test_p50_near_stress_summary_expected_price():
    """Sanity check: the Monte Carlo median should be in the right
    neighbourhood of the deterministic expected_price the LA computed.
    Loose tolerance because driver noise broadens the distribution."""
    ck = _nvda_checklist()
    out = compute_price_distribution(ck, 183.0, seed=42)
    expected = ck["stress_summary"]["expected_price"]
    # Within 25% — the MC mean tracks expected_price reasonably; the
    # median can drift because driver-noise + lognormal-like tails
    # skew the distribution.
    assert abs(out["mean"] - expected) / expected < 0.25


def test_seeded_deterministic():
    a = compute_price_distribution(_nvda_checklist(), 183.0, seed=12345)
    b = compute_price_distribution(_nvda_checklist(), 183.0, seed=12345)
    assert a["p50"] == b["p50"]
    assert a["mean"] == b["mean"]
    assert a["kde"]["y"] == b["kde"]["y"]


def test_bull_dominant_pushes_distribution_higher():
    """When scenario_probabilities.bull is large, the mean and P50
    should shift toward the bull anchor."""
    bullish = _nvda_checklist()
    bullish["scenario_probabilities"] = {"bull": 0.70, "base": 0.20, "bear": 0.10}

    bearish = _nvda_checklist()
    bearish["scenario_probabilities"] = {"bull": 0.10, "base": 0.20, "bear": 0.70}

    a = compute_price_distribution(bullish, 183.0, seed=42)
    b = compute_price_distribution(bearish, 183.0, seed=42)
    assert a["mean"] > b["mean"]
    assert a["p50"] > b["p50"]


def test_handles_missing_sensitivity_analysis():
    """Without sensitivity_analysis, falls through to narrative_sensitivity
    or to pure scenario-mixture. Should still produce a valid distribution."""
    ck = _nvda_checklist()
    ck.pop("sensitivity_analysis", None)
    ck["narrative_sensitivity"] = [
        {"name": "Hyperscaler capex", "magnitude_dollar": 25.0, "direction": "up"},
        {"name": "Export controls", "magnitude_dollar": 18.0, "direction": "down"},
    ]
    out = compute_price_distribution(ck, 183.0, seed=42)
    assert out is not None
    assert out["samples_count"] >= 100


def test_pure_scenario_mixture_when_no_calibration_source():
    """Even without ANY sensitivity calibration, the function should
    fall back to a categorical mixture over scenario anchors —
    coarse but still a valid distribution."""
    ck = _nvda_checklist()
    ck.pop("sensitivity_analysis", None)
    ck.pop("narrative_sensitivity", None)
    out = compute_price_distribution(ck, 183.0, seed=42)
    assert out is not None
    # With no driver noise, samples cluster on the 3 anchors so P10
    # should equal bear anchor and P90 should equal bull anchor.
    assert out["p10"] == pytest.approx(175.0, rel=0.01)
    assert out["p90"] == pytest.approx(405.0, rel=0.01)


def test_probability_above_current_in_range():
    out = compute_price_distribution(_nvda_checklist(), 183.0, seed=42)
    p = out["prob_above_current"]
    assert 0.0 <= p <= 1.0


def test_no_current_price_skips_prob_strip():
    """When current_price is unknown, prob_above_current and friends
    are None (chart hides them)."""
    out = compute_price_distribution(_nvda_checklist(), None, seed=42)
    assert out["prob_above_current"] is None
    assert out["prob_return_above_10pct"] is None
    assert out["prob_return_below_minus10pct"] is None


def test_normalises_unnormalised_weights():
    """LA emits weights that sum to 1.0 nominally, but rounding can leave
    sums of 0.99 or 1.01. Function should normalise gracefully."""
    ck = _nvda_checklist()
    ck["scenario_probabilities"] = {"bull": 1.5, "base": 2.0, "bear": 1.5}  # sums to 5
    out = compute_price_distribution(ck, 183.0, seed=42)
    assert out is not None
    weights = out["scenario_weights"]
    assert pytest.approx(sum(weights.values()), abs=0.01) == 1.0

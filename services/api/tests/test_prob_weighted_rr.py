"""WS4c — probability-weighted reward/risk ratio.

The range-based risk_reward_ratio can contradict the prob-weighted view
(a wide bull range with bear-weighted probabilities shows rr>2 while the
expected price sits below spot). _resolve_prob_weighted_rr computes
expected-upside / expected-downside using the SAME scenario_probabilities
+ blended prices that produce expected_price, so it agrees with the view.
"""
from __future__ import annotations

from app.engines.lead_analyst import _resolve_prob_weighted_rr


def test_returns_none_without_probs():
    assert _resolve_prob_weighted_rr({"target_high": 120}, 100.0) is None


def test_returns_none_without_current_price():
    v = {
        "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2},
        "per_scenario_blended_prices": {"bull": 130, "base": 110, "bear": 80},
    }
    assert _resolve_prob_weighted_rr(v, None) is None
    assert _resolve_prob_weighted_rr(v, 0) is None


def test_bullish_skew_gives_rr_above_one():
    # All scenarios above spot → expected downside ~0 → None (no measurable risk)
    v = {
        "scenario_probabilities": {"bull": 0.4, "base": 0.4, "bear": 0.2},
        "per_scenario_blended_prices": {"bull": 140, "base": 120, "bear": 105},
    }
    # spot 100: every scenario is upside → risk == 0 → None
    assert _resolve_prob_weighted_rr(v, 100.0) is None


def test_balanced_case_computes_ratio():
    # spot 100; bull 140 (+40), base 100 (0), bear 70 (-30)
    # reward = 0.3*40 + 0.4*0 + 0 = 12
    # risk   = 0.3*30 = 9
    # rr = 12/9 = 1.33
    v = {
        "scenario_probabilities": {"bull": 0.3, "base": 0.4, "bear": 0.3},
        "per_scenario_blended_prices": {"bull": 140, "base": 100, "bear": 70},
    }
    assert _resolve_prob_weighted_rr(v, 100.0) == 1.33


def test_bear_weighted_gives_rr_below_one():
    # Wide bull range but bear-weighted probs → range-rr would look good,
    # prob-weighted rr is < 1 (agrees with a NEGATIVE/cautious view).
    # spot 100; bull 160 (+60 p=0.15), base 95 (-5 p=0.35), bear 70 (-30 p=0.50)
    # reward = 0.15*60 = 9
    # risk   = 0.35*5 + 0.50*30 = 1.75 + 15 = 16.75
    # rr = 9/16.75 = 0.54
    v = {
        "scenario_probabilities": {"bull": 0.15, "base": 0.35, "bear": 0.50},
        "per_scenario_blended_prices": {"bull": 160, "base": 95, "bear": 70},
    }
    rr = _resolve_prob_weighted_rr(v, 100.0)
    assert rr is not None and rr < 1.0
    assert rr == round(9 / 16.75, 2)


def test_falls_back_to_triad_when_blended_absent():
    # No per_scenario_blended_prices → use target_high/base/low
    v = {
        "scenario_probabilities": {"bull": 0.3, "base": 0.4, "bear": 0.3},
        "target_high": 140,
        "target_base": 100,
        "target_low": 70,
    }
    assert _resolve_prob_weighted_rr(v, 100.0) == 1.33


def test_returns_none_when_fewer_than_two_scenarios():
    v = {
        "scenario_probabilities": {"bull": 1.0},
        "per_scenario_blended_prices": {"bull": 140},
    }
    assert _resolve_prob_weighted_rr(v, 100.0) is None


def test_handles_non_numeric_gracefully():
    # A malformed probability aborts the computation → None (conservative:
    # never emit a ratio derived from partial / malformed inputs).
    v = {
        "scenario_probabilities": {"bull": "x", "base": 0.4, "bear": 0.3},
        "per_scenario_blended_prices": {"bull": 140, "base": 100, "bear": 70},
    }
    assert _resolve_prob_weighted_rr(v, 100.0) is None

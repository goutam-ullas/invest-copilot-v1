from __future__ import annotations

from app.engines.scenario_consistency import (
    compute_numeric_consistency,
    attach_numeric_consistency,
)


def test_consistent_when_methods_agree():
    nc = compute_numeric_consistency(
        {"dcf": 100.0, "forward_pe": 105.0, "peer": 98.0, "consensus_pt": 102.0}
    )
    assert nc["status"] == "consistent"
    assert not nc["flags"]


def test_flags_wide_method_dispersion():
    # spread 1.8x > 1.5 band
    nc = compute_numeric_consistency({"dcf": 50.0, "forward_pe": 140.0, "peer": 60.0})
    assert nc["status"] == "review"
    assert nc["method_dispersion_pct"] == round((140 - 50) / 50, 3)
    assert any("disagree" in f for f in nc["flags"])


def test_flags_consensus_pt_drift_from_fundamentals():
    # fundamentals median = 100; consensus_pt = 160 → 60% drift > 30% band.
    nc = compute_numeric_consistency(
        {"dcf": 98.0, "forward_pe": 100.0, "peer": 102.0, "consensus_pt": 160.0}
    )
    assert nc["status"] == "review"
    assert nc["consensus_divergence_pct"] == round(60 / 100, 3)
    assert any("Sell-side PT" in f for f in nc["flags"])


def test_insufficient_when_fewer_than_two_methods():
    nc = compute_numeric_consistency({"dcf": 100.0})
    assert nc["status"] == "insufficient"


def test_none_on_bad_input():
    assert compute_numeric_consistency(None) is None
    assert compute_numeric_consistency("nope") is None


def test_ignores_nonpositive_and_nonnumeric():
    nc = compute_numeric_consistency({"dcf": 100.0, "forward_pe": 0, "peer": None, "consensus_pt": "x"})
    assert nc["status"] == "insufficient"  # only one usable method


def test_attach_mutates_per_scenario_assumptions():
    sd = {
        "per_scenario_assumptions": {"base": {"catalyst": "x"}, "bull": {"catalyst": "y"}},
        "per_scenario_method_prices": {
            "base": {"dcf": 100.0, "forward_pe": 102.0, "consensus_pt": 101.0},
            "bull": {"dcf": 50.0, "forward_pe": 140.0},  # 1.8x spread > 1.5 band
        },
        "per_scenario_blended_prices": {"base": 101.0, "bull": 100.0},
    }
    attach_numeric_consistency(sd)
    assert sd["per_scenario_assumptions"]["base"]["numeric_consistency"]["status"] == "consistent"
    assert sd["per_scenario_assumptions"]["bull"]["numeric_consistency"]["status"] == "review"

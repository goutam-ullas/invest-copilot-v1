"""The replacement for POSITIVE / NEUTRAL / NEGATIVE.

That label carried no information: on the eight demo symbols every one came
back NEUTRAL while their expected upside ran from -15.8% to +42.8%. It is not
deleted — `verdict_outcomes`, `backtest_conviction`, `eval_external_validation`
and `portfolio_strategy` all key off `view`, and 85 sealed rows depend on it —
it is demoted off the surface and replaced by a question our work can answer.
"""
from __future__ import annotations

from app.engines.valuation_matrix import build_valuation_matrix


def _mx(base: dict, spot: float):
    return build_valuation_matrix({"per_scenario_method_prices": {"base": base}}, spot)


def test_split_is_a_finding_not_a_hedge():
    """MSFT: the DCF does not reach the price and sum-of-the-parts exceeds it.
    That disagreement is the analysis, where NEUTRAL was an absence of one."""
    r = _mx({"dcf": 380.43, "forward_pe": 512.66, "segment_sotp": 740.68}, 505.43)["methods_vs_price"]
    assert r["stance"] == "split"
    assert r["methods_below"] == ["dcf"]
    assert sorted(r["methods_above"]) == ["forward_pe", "segment_sotp"]


def test_all_below_says_so_plainly():
    r = _mx({"dcf": 380.43, "forward_pe": 400.0}, 505.43)["methods_vs_price"]
    assert r["stance"] == "not_supported"
    assert "do not reach" in r["label"]


def test_all_above_says_so_plainly():
    r = _mx({"dcf": 380.43, "forward_pe": 400.0}, 300.0)["methods_vs_price"]
    assert r["stance"] == "supported"


def test_the_street_target_does_not_vote():
    """Consensus is a comparison, not our work. Letting it swing the stance
    would make the street's optimism read as our own."""
    ours_only = _mx({"dcf": 380.43, "forward_pe": 400.0}, 505.43)["methods_vs_price"]
    with_street = _mx({"dcf": 380.43, "forward_pe": 400.0, "consensus_pt": 700.0},
                      505.43)["methods_vs_price"]
    assert with_street["stance"] == ours_only["stance"] == "not_supported"
    assert "consensus_pt" not in with_street["methods_above"]


def test_it_is_absent_rather_than_guessed_without_a_price():
    assert _mx({"dcf": 380.43}, 0)["methods_vs_price"] is None


def test_a_single_method_still_answers():
    """Unlike the spread, one method is enough to say whether our work reaches
    the price — so this must not inherit the two-method floor."""
    r = _mx({"dcf": 380.43}, 505.43)["methods_vs_price"]
    assert r["stance"] == "not_supported"

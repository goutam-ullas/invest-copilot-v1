"""The published triad comes from one method; the spread is the headline.

`target_base` used to be a weighted average of DCF + Forward P/E + consensus +
peer on constants (0.35/0.25/0.25/0.15) with no stated basis anywhere. Two
things were wrong with it. `methodology_accuracy` measures the blend at MAPE
1.260 against 0.464-0.544 for the components it averaged, so combining them
roughly tripled the error. And it hid the disagreement between methods, which
is the part a reader cannot get anywhere else — on the audited MSFT run the DCF
said $352 and the forward multiple said $506, and the blend reported $424 as
though the question were settled.
"""
from __future__ import annotations

import pytest

from app.engines.analyst_tools import (
    _backfill_numerics_from_run, _pick_primary_method, _valuation_range,
)

# The audited MSFT staged run.
MSFT = {
    f"scenario_valuation_{s}": {
        "blended_price": b, "dcf_price": d, "forward_pe_price": f,
        "consensus_pt_price": 547.74,
    }
    for s, b, d, f in (("bear", 343.39, 340.49, 346.71),
                       ("base", 424.03, 352.37, 505.92),
                       ("bull", 522.39, 423.52, 635.38))
}
METHODS = {"bear": {"dcf": 340.49, "forward_pe": 346.71},
           "base": {"dcf": 352.37, "forward_pe": 505.92},
           "bull": {"dcf": 423.52, "forward_pe": 635.38}}


def test_the_triad_is_one_method_not_an_average():
    out = _backfill_numerics_from_run({}, MSFT)
    assert out["target_base"] == 352.37          # the DCF's own base
    assert out["target_base"] != 424.03          # not the blend
    assert out["target_low"] == 340.49
    assert out["target_high"] == 423.52
    assert out["triad_source"] == "single_method:dcf"
    assert out["primary_method"] == "dcf"


def test_the_spread_across_methods_is_published():
    out = _backfill_numerics_from_run({}, MSFT)
    r = out["valuation_range"]
    assert (r["low"], r["low_method"]) == (352.37, "dcf")
    assert (r["high"], r["high_method"]) == (505.92, "forward_pe")
    assert r["spread_pct"] == pytest.approx(0.4358, abs=1e-4)


def test_the_blend_is_kept_for_comparison_but_is_not_the_triad():
    """The Idea Lab re-weights methods live off this; removing it would break
    that. It simply stops being what the published valuation reports."""
    out = _backfill_numerics_from_run({}, MSFT)
    assert out["per_scenario_blended_prices"]["base"] == 424.03
    assert out["target_base"] != out["per_scenario_blended_prices"]["base"]


def test_the_street_target_is_never_our_primary_method():
    """Consensus is a comparison, not our valuation — it must never anchor
    the triad, even when it is the only other number present."""
    assert _pick_primary_method({"base": {"consensus_pt": 547.74}}) is None
    assert _pick_primary_method(
        {"base": {"consensus_pt": 547.74, "forward_pe": 505.92}}) == "forward_pe"


def test_the_street_target_is_excluded_from_the_range():
    r = _valuation_range({"base": {"dcf": 352.37, "forward_pe": 505.92,
                                   "consensus_pt": 900.0}})
    assert r["high"] == 505.92, "the street's target is not one of our methods"


def test_dcf_is_preferred_because_it_is_the_measured_one():
    assert _pick_primary_method(METHODS) == "dcf"


def test_a_declared_primary_method_wins():
    out = _backfill_numerics_from_run({"primary_method": "forward_pe"}, MSFT)
    assert out["primary_method"] == "forward_pe"
    assert out["target_base"] == 505.92


def test_a_declared_method_that_produced_no_price_is_ignored():
    out = _backfill_numerics_from_run({"primary_method": "peer"}, MSFT)
    assert out["primary_method"] == "dcf"


def test_one_method_alone_publishes_no_range():
    """A range needs two readings; one method is a point, and saying otherwise
    would manufacture a disagreement that does not exist."""
    assert _valuation_range({"base": {"dcf": 352.37}}) is None


# --- every computed method reaches the published view ----------------------

def test_sum_of_parts_joins_the_methods_and_widens_the_range():
    """The segment model valued MSFT at $740.68 while the DCF said $380.43,
    and it appeared nowhere in the per-method view — so the published range
    read $380-$513 when the analysis actually spanned $380-$741."""
    run = dict(MSFT)
    run["segment_implied_price"] = 740.68
    out = _backfill_numerics_from_run({}, run)
    assert out["per_scenario_method_prices"]["base"]["segment_sotp"] == 740.68
    r = out["valuation_range"]
    assert (r["high"], r["high_method"]) == (740.68, "segment_sotp")
    # 740.68 / 352.37 - 1 = 1.102 on this fixture's DCF base
    assert r["spread_pct"] == pytest.approx(1.102, abs=1e-3)
    # and the old range topped out at forward P/E, understating the spread
    assert r["high"] != 505.92


def test_a_base_only_method_never_anchors_the_triad():
    """Sum-of-parts produces one valuation with no bear or bull of its own, so
    it cannot supply a triad — even when it is the only other method present."""
    run = {"scenario_valuation_base": {"dcf_price": 380.43, "blended_price": 400.0},
           "segment_implied_price": 740.68}
    out = _backfill_numerics_from_run({}, run)
    assert out["primary_method"] == "dcf"
    assert _pick_primary_method({"base": {"segment_sotp": 740.68}}) is None


def test_the_street_target_is_not_listed_among_our_methods():
    """It already appears in `comparison`. Listing it in both made it read as
    an ingredient of our work, which is what this whole change removes."""
    from app.engines.valuation_matrix import build_valuation_matrix
    vm = build_valuation_matrix(
        {"per_scenario_method_prices": {
            "base": {"dcf": 380.43, "consensus_pt": 547.74, "segment_sotp": 740.68}}},
        505.43)
    assert "consensus_pt" not in [m["family"] for m in vm["methods"]]
    assert vm["comparison"]["consensus_pt"]["mean"] == 547.74


def test_dropping_consensus_from_methods_does_not_lose_it_from_the_page():
    """When no sell_side_pt is stored, the per-scenario consensus still has to
    reach `comparison` — otherwise removing it from `methods` deletes it."""
    from app.engines.valuation_matrix import build_valuation_matrix
    vm = build_valuation_matrix(
        {"per_scenario_method_prices": {"base": {"dcf": 380.43, "consensus_pt": 547.74}}},
        505.43)
    assert vm["comparison"]["consensus_pt"]["mean"] == 547.74

"""Scenario prices composed from named drivers, sized by the engine.

Four deterministic sources were tried on live kernels and each failed: frontier
positions (no spread by construction — NVDA's bear priced $368 above its bull
$184), cohort percentiles (p50 CAGR is 0.4%, pricing NVDA at −69%), the
company's own dispersion (+912% on NVDA, whose sigma is 49pp against a convex
DCF) and that dispersion clamped to the cohort (collapses — cohort p90 sits
below every mega-cap's required path).

So the spread comes from the BUSINESS: the model names a driver, its direction
and the model input it acts through, and the tornado supplies the measured span.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import scenario_composer as SC


def _d(name, direction, move, band="medium", maps_to="base_growth", prob=None):
    return {"name": name, "direction": direction, "maps_to": maps_to,
            "mechanism": f"{name} mechanism", "probability_band": band,
            **({"probability": prob} if prob is not None else {}),
            "impact": {"move_pct": move, "span_pct": abs(move)}}


PRICED = [
    _d("Datacenter growth FY27", "up", 12.0, "high"),
    _d("Networking attach", "up", 6.0, "medium"),
    _d("Hyperscaler in-house silicon", "down", -9.0, "high", "margin_y5"),
    _d("ASP discount", "down", -4.0, "low", "margin_y5"),
]


def test_reads_the_PRICED_key_not_the_raw_one():
    """The raw `narrative_sensitivity` is the agent's submission and carries no
    magnitudes BY DESIGN. Reading it returns a spread of exactly zero, which
    looks identical to a working composer — it did, on all eight symbols, until
    the key was corrected."""
    raw_only = {"narrative_sensitivity": [dict(d, impact=None) for d in PRICED]}
    assert SC.compose(raw_only, 100.0)["ok"] is False

    out = SC.compose({"narrative_sensitivity_priced": PRICED}, 100.0)
    assert out["ok"] is True
    assert out["drivers_used"] == 4


def test_bull_above_base_above_bear():
    out = SC.compose({"narrative_sensitivity_priced": PRICED}, 100.0)
    px = {s["kind"]: s["price"] for s in out["scenarios"]}
    assert px["bull"] > px["base"] > px["bear"], px


def test_bull_is_every_favourable_driver_landing():
    out = SC.compose({"narrative_sensitivity_priced": PRICED}, 100.0)
    bull = next(s for s in out["scenarios"] if s["kind"] == "bull")
    # compounded: 1.12 * 1.06
    assert bull["price"] == pytest.approx(118.72, abs=0.01)
    assert {d["name"] for d in bull["drivers"]} == {
        "Datacenter growth FY27", "Networking attach"}


def test_bear_is_every_adverse_driver_landing():
    out = SC.compose({"narrative_sensitivity_priced": PRICED}, 100.0)
    bear = next(s for s in out["scenarios"] if s["kind"] == "bear")
    assert bear["price"] == pytest.approx(87.36, abs=0.01)   # 0.91 * 0.96


def test_base_is_probability_weighted_not_the_midpoint():
    """A 20%-likely upside and an 80%-likely downside must not average out."""
    lopsided = [
        _d("unlikely upside", "up", 50.0, prob=0.2),
        _d("likely downside", "down", -20.0, prob=0.8),
    ]
    out = SC.compose({"narrative_sensitivity_priced": lopsided}, 100.0)
    px = {s["kind"]: s["price"] for s in out["scenarios"]}
    midpoint = (px["bull"] + px["bear"]) / 2
    assert px["base"] < midpoint, "base ignored the probabilities"
    # 1 + 0.5*0.2 = 1.10 ; 1 + (-0.20*0.8) = 0.84
    assert px["base"] == pytest.approx(100 * 1.10 * 0.84, abs=0.01)


def test_a_driver_with_no_measured_span_is_reported_not_guessed():
    mixed = PRICED + [{"name": "unmeasurable", "direction": "up",
                       "maps_to": None, "impact": {}}]
    out = SC.compose({"narrative_sensitivity_priced": mixed}, 100.0)
    assert out["drivers_used"] == 4
    assert out["drivers_unpriced"] == ["unmeasurable"]


def test_no_priced_drivers_REFUSES_rather_than_inventing_a_spread():
    """MSFT and TSM produce no tornado rows, so nothing can be composed. The
    honest answer is to decline — a bear equal to a bull equal to spot reads as
    an analysis and is not one."""
    for ck in ({}, {"narrative_sensitivity_priced": []},
               {"narrative_sensitivity_priced": [{"name": "x", "impact": {}}]}):
        out = SC.compose(ck, 100.0)
        if out.get("ok"):
            px = {s["kind"]: s["price"] for s in out["scenarios"]}
            assert px["bull"] != px["bear"], "invented a zero spread"
        else:
            assert out["reason"] in ("no_priced_drivers", "no_base_price")


def test_no_base_price_is_refused():
    assert SC.compose({"narrative_sensitivity_priced": PRICED}, None)["ok"] is False
    assert SC.compose({"narrative_sensitivity_priced": PRICED}, 0)["ok"] is False


def test_composition_compounds_rather_than_adds():
    """Two independent +10% drivers give +21%, and a -50% driver cannot take the
    price below zero."""
    two_up = [_d("a", "up", 10.0), _d("b", "up", 10.0)]
    out = SC.compose({"narrative_sensitivity_priced": two_up}, 100.0)
    bull = next(s for s in out["scenarios"] if s["kind"] == "bull")
    assert bull["price"] == pytest.approx(121.0, abs=0.01)

    deep = [_d("x", "down", -50.0), _d("y", "down", -50.0)]
    bear = next(s for s in SC.compose({"narrative_sensitivity_priced": deep}, 100.0)["scenarios"]
                if s["kind"] == "bear")
    assert bear["price"] > 0


# ---------------------------------------------------------------------------
# Composition over LEVERS
# ---------------------------------------------------------------------------

from app.engines.expectations.scenario_composer import compose_levers as _cl


def _lever(name, up, down, drivers, **kw):
    return {"lever": name, "label": name, "up_pct": up, "down_pct": down,
            "shock": {"basis": "a stated shock"}, "drivers": drivers, **kw}


def test_a_lever_moves_AT_MOST_ONCE_per_side():
    """The defect this replaces.

    Two favourable drivers on one input used to multiply that input's move
    twice, as though the model responded to each separately. It does not — it
    has one growth input, and moving it once is the whole of what it can say.
    """
    levers = [_lever("base_growth", 12.0, -9.0, [
        {"name": "datacenter demand", "direction": "up", "probability_band": "high"},
        {"name": "CoWoS capacity", "direction": "up", "probability_band": "high"},
    ])]
    out = _cl(levers, 100.0)
    bull = [s for s in out["scenarios"] if s["kind"] == "bull"][0]
    assert bull["price"] == pytest.approx(112.0, abs=0.01)      # not 125.44
    assert len(bull["levers"]) == 1


def test_a_lever_with_drivers_BOTH_ways_appears_on_both_sides():
    # It can help or hurt, and which one happens is exactly what the reader is
    # being asked to judge.
    levers = [_lever("margin_y5", 7.9, -8.1, [
        {"name": "software monetisation", "direction": "up"},
        {"name": "custom silicon", "direction": "down"},
    ])]
    out = _cl(levers, 100.0)
    prices = {s["kind"]: s["price"] for s in out["scenarios"]}
    assert prices["bull"] == pytest.approx(107.9, abs=0.01)
    assert prices["bear"] == pytest.approx(91.9, abs=0.01)


def test_the_helping_leg_is_not_always_the_UP_leg():
    """Shocking WACC up takes the price down. Reading the leg that matches the
    shock rather than the one that matches the driver's direction would report
    a rate rise as upside."""
    levers = [_lever("wacc", -8.6, 9.9,
                     [{"name": "rates fall", "direction": "up"}])]
    out = _cl(levers, 100.0)
    bull = [s for s in out["scenarios"] if s["kind"] == "bull"][0]
    assert bull["price"] == pytest.approx(109.9, abs=0.01)


def test_a_lever_at_a_BOUND_contributes_nothing_and_is_reported():
    levers = [
        _lever("margin_y5", 7.9, -8.1, [{"name": "mix", "direction": "up"}]),
        {"lever": "base_growth", "label": "Revenue growth", "drivers": [
            {"name": "datacenter demand", "direction": "up"}],
         "unavailable": {"reason": "at_model_bound", "detail": "caps growth at 40%"}},
    ]
    out = _cl(levers, 100.0)
    bull = [s for s in out["scenarios"] if s["kind"] == "bull"][0]
    assert [l["lever"] for l in bull["levers"]] == ["margin_y5"]
    assert out["at_bound"][0]["lever"] == "base_growth"


def test_every_lever_at_a_bound_is_a_refusal_not_a_flat_line():
    # Silently treating an unavailable lever as neutral would publish three
    # identical prices as a scenario analysis.
    levers = [{"lever": "base_growth", "drivers": [{"name": "x", "direction": "up"}],
               "unavailable": {"reason": "at_model_bound", "detail": "d"}}]
    out = _cl(levers, 100.0)
    assert out["ok"] is False and out["reason"] == "no_priced_levers"
    assert out["at_bound"] == ["base_growth"]


def test_each_side_carries_the_shock_that_produced_it():
    levers = [_lever("base_growth", 12.0, -9.0, [{"name": "d", "direction": "up"}])]
    out = _cl(levers, 100.0)
    bull = [s for s in out["scenarios"] if s["kind"] == "bull"][0]
    assert bull["levers"][0]["shock"] == "a stated shock"
    assert bull["levers"][0]["drivers"] == ["d"]

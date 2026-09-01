"""Levers carry the numbers; drivers act through them.

The defect these replace: a magnitude attached to a named driver, taken from
the input it mapped to, so every driver sharing an input got the same number.
Export control escalation and an inference demand wave were both 1.8% on NVDA
because both mapped to terminal growth.

What must hold now: the number belongs to the lever, a lever at a model bound
says so rather than reporting zero, and composition cannot count one lever
twice.
"""
from __future__ import annotations

import pytest

from app.engines import levers as L
from app.engines import lever_shocks as LS


# ---------------------------------------------------------------------------
# The shock table
# ---------------------------------------------------------------------------

def test_growth_is_shocked_by_its_OWN_dispersion():
    # A flat 10% of the value is arbitrary in a way that happens to look tidy.
    s = LS.shock_for("base_growth", {"rev_std_dev": 0.495})
    assert s["unit"] == "absolute" and s["size"] == 0.495
    assert "standard deviation" in s["basis"]


def test_absolute_not_relative_where_the_input_has_a_natural_unit():
    """A margin moving "10% of itself" is a different event at 60% than at 6%.

    One standard deviation is the same kind of event at both, which is what
    makes two levers comparable at all.
    """
    s = LS.shock_for("margin_y5", {"ebitda_margin_std_dev": 0.041})
    assert s["unit"] == "absolute"
    assert LS.apply_shock(0.617, s, -1) == pytest.approx(0.576, abs=1e-6)
    assert LS.apply_shock(0.060, s, -1) == pytest.approx(0.019, abs=1e-6)


def test_conventions_are_declared_as_conventions():
    # A round number a reader can argue with beats a derived one they cannot see.
    assert "convention" in LS.shock_for("wacc", {})["basis"]
    assert LS.shock_for("wacc", {})["size"] == pytest.approx(0.01)


def test_an_input_with_no_measured_dispersion_says_so(monkeypatch):
    # It falls back to the uniform shock and does NOT borrow the word
    # "calibrated" for a number that was not calibrated.
    s = LS.shock_for("base_growth", {})            # no rev_std_dev
    assert s["profile"] == "uniform"
    assert "no dispersion measured" in s["basis"]


# ---------------------------------------------------------------------------
# Levers
# ---------------------------------------------------------------------------

def _hist(**kw):
    h = {"rev_cagr_5y": 0.683, "ebitda_margin_latest": 0.617,
         "ebitda_margin_avg": 0.541, "rev_std_dev": 0.495,
         "ebitda_margin_std_dev": 0.041, "years_available": 5}
    h.update(kw)
    return h


def _wire(monkeypatch, price_fn):
    monkeypatch.setattr("app.engines.forward_model._extract_historical",
                        lambda s, c=None: _hist())
    monkeypatch.setattr("app.engines.analyst_tools._fetch_market_cap", lambda s, c: 4.4e12)
    monkeypatch.setattr("app.engines.forward_model._compute_wacc",
                        lambda s, c, m, **k: {"wacc": 0.1157})
    monkeypatch.setattr("app.engines.analyst_tools._baseline_terminal_growth", lambda h: 0.025)
    monkeypatch.setattr("app.engines.analyst_tools._baseline_exit_multiple", lambda h: 14.0)
    monkeypatch.setattr("app.engines.forward_model._project_scenario", price_fn)


def test_the_UNIFORM_profile_reproduces_the_defect_and_now_names_it(monkeypatch):
    """The original bug, preserved as a test.

    Under a flat 10% shock NVDA's growth moves 68.3% -> 75.1% or 61.5%, and
    both clamp to the model's 40% cap, so both legs return the baseline. The
    engine reported 0.0% and the most important variable in the company read as
    irrelevant. It now reports the BOUND by name and publishes no number.
    """
    _wire(monkeypatch, lambda h, sc, ca, wacc=None, **k: {"implied_price": 338.87})
    out = L.measure("NVDA", None, profile="uniform")
    g = [x for x in out["levers"] if x["lever"] == "base_growth"][0]
    assert g.get("unavailable", {}).get("reason") == "at_model_bound"
    assert "caps base-case growth at 40%" in g["unavailable"]["detail"]
    assert "up_pct" not in g, "a lever at a bound must publish no number at all"


def test_the_CALIBRATED_shock_recovers_the_number_the_uniform_one_lost(monkeypatch):
    """One standard deviation of NVDA's own growth is 49.5 points, which takes
    68.3% to 18.8% — inside the cap. The downside the flat shock could not
    reach is the largest in the model."""
    def price(h, sc, ca, wacc=None, **k):
        g = h.get("rev_cagr_5y", 0.683)
        return {"implied_price": 338.87 if g > 0.40 else 130.0}
    _wire(monkeypatch, price)
    uniform = L.measure("NVDA", None, profile="uniform")["levers"]
    calibrated = L.measure("NVDA", None, profile="calibrated")["levers"]
    u = [x for x in uniform if x["lever"] == "base_growth"][0]
    c = [x for x in calibrated if x["lever"] == "base_growth"][0]
    assert "unavailable" in u                      # flat shock: nothing to say
    assert c["down_pct"] < -50                     # calibrated: a real number


def test_a_lever_clamped_on_ONE_side_still_reports_the_other(monkeypatch):
    # Down is reachable (68.3 - 49.5 = 18.8%, inside the cap); up is not.
    def price(h, sc, ca, wacc=None, **k):
        g = h.get("rev_cagr_5y", 0.683)
        return {"implied_price": 338.87 if g > 0.40 else 130.0}
    _wire(monkeypatch, price)
    out = L.measure("NVDA", None)
    g = [x for x in out["levers"] if x["lever"] == "base_growth"][0]
    assert "unavailable" not in g
    assert g["up_pct"] == pytest.approx(0.0, abs=0.01)
    assert g["down_pct"] < -50
    assert g["partial"]["side"] == "up"


def test_the_shock_that_produced_each_number_travels_with_it(monkeypatch):
    # A reader should see "one standard deviation of its own growth", not an
    # unexplained percentage.
    _wire(monkeypatch, lambda h, sc, ca, wacc=None, **k: {"implied_price": 300.0})
    out = L.measure("NVDA", None)
    for lev in out["levers"]:
        assert lev["shock"]["basis"]


def test_drivers_are_grouped_UNDER_the_lever_they_act_through():
    levers = [{"lever": "terminal_growth", "label": "Terminal growth"},
              {"lever": "wacc", "label": "Cost of capital"}]
    drivers = [
        {"name": "Export control escalation", "maps_to": "terminal_growth", "direction": "down"},
        {"name": "Inference demand wave", "maps_to": "terminal_growth", "direction": "up"},
        {"name": "Rate environment", "maps_to": "wacc", "direction": "down"},
    ]
    out = L.attach_drivers(levers, drivers)
    tg = [x for x in out if x["lever"] == "terminal_growth"][0]
    assert [d["name"] for d in tg["drivers"]] == [
        "Export control escalation", "Inference demand wave"]
    # And crucially: ONE number for the lever, not one per driver.
    assert "move_pct" not in tg["drivers"][0]


def test_a_driver_acting_through_no_model_input_is_kept_separately():
    # A real business driver we cannot price is a different thing from a bad one.
    drivers = [{"name": "n-2 node pricing", "maps_to": None, "direction": "up"},
               {"name": "Rates", "maps_to": "wacc", "direction": "down"}]
    assert [d["name"] for d in L.unmapped(drivers)] == ["n-2 node pricing"]
    assert L.attach_drivers([{"lever": "wacc", "label": "x"}], drivers)[0]["drivers"][0]["name"] == "Rates"


def test_no_dcf_inputs_is_a_reason_not_an_exception(monkeypatch):
    monkeypatch.setattr("app.engines.forward_model._extract_historical", lambda s, c=None: None)
    out = L.measure("TSM", None)
    assert out["ok"] is False and out["reason"] == "no_dcf_inputs"

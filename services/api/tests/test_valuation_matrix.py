"""Each method's valuation stands on its own; the disagreement is the output.

The pipeline combined a DCF, a forward multiple, a PEG and the street's price
target with hardcoded weights (0.35/0.25/0.15/0.25/0.10, no stated basis) and
published the average as the valuation. It was not more accurate — the blend
measures MAPE 1.260 against 0.464-0.544 for its own components — and it hid the
spread between methods, which is the part a user cannot get elsewhere.

Fixture is the real shape of the audited 2026-08-26 MSFT run.
"""
from __future__ import annotations

import pytest

from app.engines.valuation_matrix import build_valuation_matrix

SPOT = 491.71

CHECKLIST = {
    "per_scenario_method_prices": {
        "base": {"dcf": 394.09, "forward_pe": 511.76},
        "bear": {"dcf": 314.35, "forward_pe": 365.95},
        "bull": {"dcf": 550.81, "forward_pe": 615.40},
    },
    "per_scenario_assumptions": {
        "base": {"growth_cagr": 0.138, "margin_y5": 0.5703, "terminal_growth": 0.035,
                 "wacc_risk_premium_bps": 40, "forward_pe_multiple": 26.0},
        "bear": {"growth_cagr": 0.085, "margin_y5": 0.515, "forward_pe_multiple": 19.5},
        "bull": {"growth_cagr": 0.186, "margin_y5": 0.5956, "forward_pe_multiple": 30.0},
    },
    "modeling_frame": {"method_limits": [
        {"method": "consensus_pt",
         "why": "anchors to spot rather than to fundamentals and adds little independent information"},
    ]},
    "sell_side_pt": 547.74, "sell_side_pt_low": 400.0, "sell_side_pt_high": 690.0,
}


def _m(checklist=None, spot=SPOT):
    return build_valuation_matrix(checklist if checklist is not None else CHECKLIST, spot)


def test_every_method_keeps_its_own_number():
    out = _m()
    fams = {m["family"]: m for m in out["methods"]}
    assert set(fams) == {"dcf", "forward_pe"}
    assert fams["dcf"]["by_scenario"] == {"bear": 314.35, "base": 394.09, "bull": 550.81}
    assert fams["forward_pe"]["by_scenario"]["base"] == 511.76


def test_nothing_is_averaged_into_a_single_headline():
    """The regression this replaces: a blended number quoted to the cent."""
    out = _m()
    assert "blended" not in out
    assert "blended_target" not in out
    for m in out["methods"]:
        assert "weight" not in m, "a weight implies the numbers get combined again"


def test_consensus_sits_beside_the_methods_never_inside_them():
    out = _m()
    families = {m["family"] for m in out["methods"]}
    assert "consensus_pt" not in families, "the street's target is not one of our methods"
    assert out["comparison"]["consensus_pt"]["mean"] == 547.74
    assert "not blended" in out["comparison"]["consensus_pt"]["note"]


def test_each_method_carries_the_assumptions_that_produced_it():
    fams = {m["family"]: m for m in _m()["methods"]}
    dcf_base = fams["dcf"]["assumptions"]["base"]
    assert dcf_base["growth_cagr"] == 0.138 and dcf_base["margin_y5"] == 0.5703
    # A forward multiple is not driven by a terminal growth rate; showing it
    # there would imply an input the method never used.
    assert "terminal_growth" not in fams["forward_pe"]["assumptions"]["base"]
    assert fams["forward_pe"]["assumptions"]["base"]["forward_pe_multiple"] == 26.0


def test_each_method_declares_what_its_number_means():
    fams = {m["family"]: m for m in _m()["methods"]}
    assert fams["dcf"]["horizon_months"] == 0, "a DCF is a present value"
    assert fams["forward_pe"]["horizon_months"] == 12
    assert fams["dcf"]["claims"] and fams["forward_pe"]["claims"]


def test_disagreement_is_a_field_not_something_averaged_away():
    d = _m()["disagreement"]
    assert d["base_case_low"] == {"family": "dcf", "price": 394.09}
    assert d["base_case_high"] == {"family": "forward_pe", "price": 511.76}
    assert d["spread_pct"] == pytest.approx(511.76 / 394.09 - 1, abs=1e-4)
    # 394.09 < 491.71 < 511.76 — the methods disagree about direction here.
    assert d["straddles_spot"] is True


def test_straddles_spot_is_false_when_they_agree_on_direction():
    ck = {**CHECKLIST, "per_scenario_method_prices": {
        "base": {"dcf": 300.0, "forward_pe": 340.0}}}
    assert _m(ck)["disagreement"]["straddles_spot"] is False


def test_vs_spot_is_reported_per_method():
    fams = {m["family"]: m for m in _m()["methods"]}
    assert fams["dcf"]["vs_spot"]["base"] == pytest.approx(394.09 / SPOT - 1, abs=1e-4)


def test_a_method_limit_is_surfaced_not_buried():
    """The agent already reasons about why a method is weak; that reasoning is
    more useful to a reader than the weight it silently produced."""
    ck = {**CHECKLIST, "per_scenario_method_prices": {
        "base": {"dcf": 394.09, "peer": 500.0}},
        "modeling_frame": {"method_limits": [{"method": "peer", "why": "only two clean comparables"}]}}
    fams = {m["family"]: m for m in _m(ck)["methods"]}
    assert fams["peer"]["limits"] == "only two clean comparables"


def test_track_record_says_not_measured_rather_than_guessing():
    for m in _m()["methods"]:
        tr = m["track_record"]
        assert tr["measured"] is False
        assert tr["note"] == "not yet measured"
        assert "mean_abs_error_pct" not in tr


def test_returns_none_when_there_is_no_matrix_to_show():
    assert build_valuation_matrix(None, SPOT) is None
    assert build_valuation_matrix({}, SPOT) is None
    assert build_valuation_matrix({"per_scenario_method_prices": {}}, SPOT) is None


def test_survives_a_partial_run():
    """One method, one scenario, no consensus, no spot — still a valid artifact."""
    out = build_valuation_matrix({"per_scenario_method_prices": {"base": {"dcf": 100.0}}}, None)
    assert out["methods"][0]["family"] == "dcf"
    assert out["disagreement"] is None      # needs two methods to disagree
    assert out["comparison"] is None
    assert out["spot"] is None


# ---------------------------------------------------------------------------
# Wiring — the engine working is not the same as it being reachable
# ---------------------------------------------------------------------------

def test_persist_verdict_writes_the_matrix():
    """The verdict sealer worked for four weeks with no caller. Assert the call
    site exists rather than trusting that it does."""
    import inspect
    from app.engines import lead_analyst
    src = inspect.getsource(lead_analyst)
    assert "build_valuation_matrix" in src
    assert 'checklist["valuation_by_method"]' in src


def test_the_endpoint_is_registered():
    from app.main import app
    paths = [r.path for r in app.routes if "valuation-methods" in getattr(r, "path", "")]
    assert paths == ["/engines/research/valuation-methods/{symbol}"]


def test_the_endpoint_publishes_no_blended_headline():
    """The whole point. If a single combined number creeps back into the
    response shape, this change has been undone."""
    import inspect
    from app.routes import engines
    src = inspect.getsource(engines.get_valuation_by_method)
    for banned in ("blended_target", "blended_valuation", "target_base"):
        assert banned not in src, f"{banned} is back in the per-method response"

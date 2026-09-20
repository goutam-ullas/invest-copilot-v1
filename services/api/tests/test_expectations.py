"""What the Price Needs, release 1: the sentence, the ruler, the path and the
yardsticks are deterministic views of the read, in positional words."""
from __future__ import annotations

import re

import pytest

from app.compliance.perimeter import assert_no_recommendation
from app.engines.drivers import expectations as X


def _read(bar=0.2246, trend=0.40, last=1.17, others_priced=False, cons=None, lean="higher"):
    def row(label, unit="pct", kind="growth", pi=None, t=0.40, rep=None, period="2026-07-26", consensus=None):
        return {"label": label, "unit": unit, "kind": kind,
                "reported": {"value": rep, "period_end": period, "n_observations": 8, "source": "press_release"},
                "trend": {"path": [t, t * 0.815, t * 0.669, t * 0.55, t * 0.46]},
                "consensus": {"path": consensus or [None] * 5},
                "price_implied": {"value": pi, "basis": "solved" if pi is not None else "no value between -50% and +150%"},
                "evidence_implied": {"lean": lean}}
    return {"ok": True, "symbol": "NVDA",
            "price": {"spot": 218.36, "at_trend": 361.0, "needs_common_growth_delta": {"value": -0.068}},
            "drivers": {
                "data_center_revenue_growth": row("Data Center Revenue", pi=bar, t=trend, rep=last, consensus=cons),
                "gaming_revenue_growth": row("Gaming revenue", pi=0.9 if others_priced else None, rep=0.41),
                "gaap_gross_margin": row("GAAP Gross Margin", unit="ratio", kind="margin", t=0.75, rep=0.75),
            },
            "sensitivities": [
                {"driver_id": "data_center_revenue_growth", "shock_size": 0.05, "price_up": 498.23, "price_down": 260.66, "span_pct": 0.658},
                {"driver_id": "gaming_revenue_growth", "shock_size": 0.05, "price_up": 370.9, "price_down": 351.3, "span_pct": 0.054},
                {"driver_id": "gaap_gross_margin", "shock_size": 0.05, "price_up": 400.0, "price_down": 320.0, "span_pct": 0.22},
            ],
            "evidence": {"data_center_revenue_growth": {"lean": lean, "for": 14, "against": 9}},
            "watches": [{"driver_id": "data_center_revenue_growth", "label": "Data-center overcapacity", "total": 5, "answered": 2, "fired": 0}]}


def test_the_sentence_names_the_driver_the_horizon_and_both_comparators():
    s = X.sentence(_read())
    t = s["text"]
    assert t.startswith("For today's price to be right, Data Center Revenue has to grow about +22% next year, easing toward the long run after that")
    assert "below its trend (+40%)" in t and "well below the last print (+117%, July 2026)" in t
    assert t.endswith("No other line can reach the price on its own.")
    assert s["sub"] == "A 5-point move lower on that line prices the model at $261; a 5-point move higher, $498."
    assert s["parts"]["driver_id"] == "data_center_revenue_growth" and s["parts"]["vs_print"] == "well below"


def test_the_sentence_handles_every_sign_and_names_other_lines_that_reach():
    above = X.sentence(_read(bar=0.55, trend=0.40, last=0.30))["text"]
    assert "above its trend (+40%)" in above and "well above the last print (+30%" in above
    at = X.sentence(_read(bar=0.40, trend=0.40, last=0.405))["text"]
    assert "at its trend" in at and "at the last print" in at
    two = X.sentence(_read(others_priced=True))["text"]
    assert two.endswith("1 other line could reach it alone: Gaming revenue.")
    none = _read(); none["drivers"]["data_center_revenue_growth"]["price_implied"]["value"] = None
    cd = X.sentence(none)["text"]
    assert cd.startswith("For today's price to be right, every growth line has to run about 7 points a year below its own trend")


def test_the_words_are_positional_never_a_verdict():
    for r in (_read(), _read(bar=0.55, trend=0.40, last=0.30), _read(others_priced=True)):
        s = X.sentence(r)
        assert_no_recommendation(s["text"] + " " + (s["sub"] or ""))
        for bad in ("cheap", "expensive", "demanding", "perfection", "buy", "sell"):
            assert bad not in s["text"].lower()
        for line in X.against(r)["lines"]:
            assert line["state"] in X.STATES
            assert not re.search(r"\d+(\.\d+)?%", line["state"])       # a magnitude never reaches the state word


def test_the_ruler_orders_by_sensitivity_and_flags_the_lines_that_cannot_reach_alone():
    rows = X.ruler(_read(cons=[0.34, 0.3, 0.25, 0.2, 0.18]))
    assert [r["driver_id"] for r in rows] == ["data_center_revenue_growth", "gaap_gross_margin", "gaming_revenue_growth"]
    top = rows[0]
    assert top["price_needs"] == pytest.approx(0.2246) and top["trend"] == 0.40 and top["street"] == 0.34
    assert top["last_print"] == {"value": 1.17, "period_end": "2026-07-26", "n": 8}
    assert "forecast" in top["street_basis"]
    assert rows[1]["alone_unreachable"] and rows[1]["price_needs"] is None and rows[1]["unit"] == "ratio"
    assert rows[1]["scale"]["min"] < 0.75 < rows[1]["scale"]["max"] and rows[1]["print_off_scale"] is False
    # The scale is set by the bar, trend and street; NVDA's +117% print sits off it, marked.
    assert top["scale"]["max"] < 1.17 and top["print_off_scale"] is True
    assert top["scale"]["min"] <= 0.2246 and top["scale"]["max"] >= 0.40


def test_unobserved_base_line_blocks_growth_twin_from_carrying_the_read():
    r = _read()
    r["drivers"] = {
        "edge_computing_revenue_growth": {
            "label": "Edge Computing revenue growth", "unit": "pct", "kind": "growth",
            "reported": {"value": 0.40, "period_end": "2026-04-26", "n_observations": 1, "source": "company_segments"},
            "trend": {"path": [0.40, 0.35, 0.30, 0.25, 0.20]},
            "consensus": {"path": [None] * 5},
            "price_implied": {"value": 1.38, "basis": "solved"},
            "evidence_implied": {"lean": "higher"},
        },
        "edge_computing_revenue": {
            "label": "Edge Computing revenue", "unit": "usd", "kind": "level",
            "reported": {"value": None, "period_end": None, "n_observations": 0},
            "trend": {"path": [], "unpriceable": True},
            "consensus": {"path": []},
            "price_implied": {"value": None, "basis": "unpriceable until observed"},
            "evidence_implied": {},
        },
    }
    r["sensitivities"] = [{"driver_id": "edge_computing_revenue_growth", "shock_size": 0.05, "price_up": 300, "price_down": 200, "span_pct": 0.5}]
    admissions = X.driver_admissions(r)
    assert admissions["edge_computing_revenue_growth"]["status"] == "base_line_unobserved"
    s = X.sentence(r)
    assert s["parts"].get("driver_id") is None
    rows = X.ruler(r)
    assert rows[0]["driver_id"] == "edge_computing_revenue_growth"
    assert rows[0]["price_needs"] is None
    assert rows[0]["blocked_price_needs"] == pytest.approx(1.38)
    assert rows[0]["analysis_admission"] == "base_line_unobserved"


def test_issuer_invalid_driver_cannot_carry_the_price_needs_read():
    r = _read()
    r["drivers"] = {
        "edge_computing_revenue_growth": {
            "label": "Edge Computing revenue growth", "unit": "pct", "kind": "growth",
            "reported": {"value": 0.40, "period_end": None, "n_observations": 0},
            "trend": {"path": [0.40, 0.35, 0.30, 0.25, 0.20]},
            "consensus": {"path": [None] * 5},
            "price_implied": {"value": 1.38, "basis": "solved"},
            "evidence_implied": {"lean": "higher"},
        },
    }
    r["sensitivities"] = [{"driver_id": "edge_computing_revenue_growth", "shock_size": 0.05, "price_up": 300, "price_down": 200, "span_pct": 0.5}]
    admissions = X.driver_admissions(r)
    assert admissions["edge_computing_revenue_growth"]["status"] == "driver_missing_dated_print"
    assert admissions["edge_computing_revenue_growth"]["issuer_driver_validity"]["price_needs_allowed"] is False
    s = X.sentence(r)
    assert s["parts"].get("driver_id") is None
    rows = X.ruler(r)
    assert rows[0]["driver_id"] == "edge_computing_revenue_growth"
    assert rows[0]["price_needs"] is None
    assert rows[0]["blocked_price_needs"] == pytest.approx(1.38)
    assert rows[0]["analysis_admission"] == "driver_missing_dated_print"


def test_ratio_driver_can_carry_the_price_needs_level():
    r = _read()
    r["drivers"]["data_center_revenue_growth"]["price_implied"]["value"] = None
    r["drivers"]["gaap_gross_margin"]["price_implied"]["value"] = 0.504
    r["drivers"]["gaap_gross_margin"]["kind"] = "margin"
    r["sensitivities"] = [
        {"driver_id": "gaap_gross_margin", "shock_size": 0.05, "price_up": 400.0, "price_down": 320.0, "span_pct": 0.9},
        {"driver_id": "data_center_revenue_growth", "shock_size": 0.05, "price_up": 300.0, "price_down": 250.0, "span_pct": 0.3},
    ]
    s = X.sentence(r)
    assert s["parts"]["driver_id"] == "gaap_gross_margin"
    assert "GAAP Gross Margin has to hold at about 50.4% for the whole horizon" in s["text"]
    rows = X.ruler(r)
    assert rows[0]["driver_id"] == "gaap_gross_margin"
    assert rows[0]["price_needs"] == pytest.approx(0.504)
    assert rows[0]["unpriceable"] is False


def test_the_path_fades_the_bar_like_the_trend_and_carries_the_last_print():
    p = X.path(_read())
    assert p["driver_id"] == "data_center_revenue_growth" and p["years"] == [1, 2, 3, 4, 5]
    assert p["price_needs"][0] == pytest.approx(0.2246)
    assert p["price_needs"][4] == pytest.approx(0.2246 * 0.46)                 # the trend's own fade ratio, no kernel context
    assert p["trend"][0] == 0.40 and p["street"] is None
    assert p["last_print"] == {"value": 1.17, "period_end": "2026-07-26"}
    ctx = {"baseline": {"terminal_growth": 0.03}}
    with_ctx = X.path(_read(), ctx)
    assert with_ctx["price_needs"][0] == pytest.approx(0.2246) and with_ctx["price_needs"][-1] < 0.2246   # the kernel's fade


def test_against_the_bar_uses_the_six_words_and_says_what_is_not_observable():
    a = X.against(_read(cons=[0.34, 0.3, 0.25, 0.2, 0.18]))
    by = {l["yardstick"]: l for l in a["lines"]}
    assert by["The last print"]["state"] == "cleared" and "+117%" in by["The last print"]["detail"]
    assert by["The street"]["state"] == "above" and "forecast" in by["The street"]["detail"]
    assert by["Filings and calls"]["state"] == "lean higher" and "14 claims for, 9 against" in by["Filings and calls"]["detail"]
    assert by["The watch: Data-center overcapacity"]["state"] == "not observable"
    below = X.against(_read(last=0.10))
    assert [l for l in below["lines"] if l["yardstick"] == "The last print"][0]["state"] == "below"
    assert a["vocabulary"] == list(X.STATES)


def test_build_never_raises_and_attaches_all_four_parts():
    out = X.build({"drivers": {"x": {"trend": {}}}, "sensitivities": None})
    assert set(out) >= {"sentence", "ruler", "path", "against"}
    out = X.build(_read())
    assert out["sentence"]["text"] and len(out["ruler"]) == 3 and out["path"] and out["against"]


def test_the_shock_in_the_sub_line_never_shows_four_decimals():
    r = _read()
    r["sensitivities"][0]["shock_size"] = 0.203408
    assert X.sentence(r)["sub"].startswith("A 20.3-point move lower on that line")
    r["sensitivities"][0]["shock_size"] = 0.05
    assert X.sentence(r)["sub"].startswith("A 5-point move lower on that line")


def test_the_sub_line_names_a_local_bracket_when_it_cannot_explain_spot():
    r = _read()
    r["price"]["spot"] = 900.0
    r["sensitivities"][0]["price_down"] = 40.0
    r["sensitivities"][0]["price_up"] = 44.0
    sub = X.sentence(r)["sub"]
    assert sub.startswith("A local 5-point lower/higher bracket runs $40 to $44")
    assert "full price-needs point" in sub


def test_the_path_carries_the_streets_total_revenue_growth_for_a_segment_driver():
    """2026-09-13: a segment line has no street path; the street's total growth rides beside it, named as the total."""
    from app.engines.drivers import expectations as X
    read = {"symbol": "UBER", "sensitivities": [{"driver_id": "mobility_growth", "price_up": 60, "price_down": 52}],
            "price": {"spot": 71.67, "at_trend": 56.16, "street_total": {"path": [0.111, 0.155, 0.13] + [None] * 7, "basis": "street revenue estimates for 2026-12-31, 2027-12-31, 2028-12-31 chained from the latest reported revenue"}},
            "drivers": {"mobility_growth": {"label": "Mobility revenue", "unit": "pct", "reported": {"value": 0.18, "period_end": "2025-12-31", "n_observations": 8, "source": "company_segments"},
                                            "trend": {"path": [0.18, 0.15, 0.13, 0.11, 0.10, 0.09, 0.08, 0.07, 0.06, 0.06]},
                                            "price_implied": {"value": 0.457}, "consensus": {"path": [None] * 10}}}}
    p = X.path(read, None)
    assert p and p["driver_id"] == "mobility_growth"
    assert p["street_total"][:3] == [0.111, 0.155, 0.13] and p["street"] is None
    assert "street revenue estimates" in p["street_total_basis"]

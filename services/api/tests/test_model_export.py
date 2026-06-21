"""Tests for the full-model spreadsheet export.

Tier-1 foundation: the additive `return_projection` hook on `_project_scenario`
MUST be byte-identical to the pre-change behaviour when the flag is off (the
load-bearing rule — `_project_scenario` has positional call sites that must not
break). These tests need no DB: they call the pure projection function with a
synthetic `historical` dict.
"""
from __future__ import annotations

import copy

from app.engines.forward_model import _project_scenario


def _synthetic_historical() -> dict:
    return {
        "rev_cagr_5y": 0.12,
        "rev_std_dev": 0.05,
        "ebitda_margin_avg": 0.28,
        "ebitda_margin_latest": 0.30,
        "ebitda_margin_trend": 0.005,
        "capex_pct_rev_avg": 0.05,
        "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21,
        "share_growth_annual": 0.01,
        "latest_revenue": 50_000.0,
        "shares_outstanding": 1_000.0,
        "total_debt": 8_000.0,
        "cash": 3_000.0,
        "sector": "Technology",
        "hist_roic": 0.18,
        "da_pct_rev": 0.04,
    }


def test_return_projection_is_byte_identical_when_off():
    """Flag-off result has no `_projection` key and equals the flag-on result
    minus that key — proving the additive contract + that the 3 positional
    callers are unaffected."""
    hist = _synthetic_historical()
    for scenario in ("bear", "base", "bull"):
        off = _project_scenario(copy.deepcopy(hist), scenario, None, wacc=0.09)
        on = _project_scenario(copy.deepcopy(hist), scenario, None, wacc=0.09,
                               return_projection=True)
        assert "_projection" not in off
        assert "_projection" in on
        # Every other key identical (the additive guarantee).
        on_without = {k: v for k, v in on.items() if k != "_projection"}
        assert on_without == off, f"{scenario}: return_projection changed the core result"


def test_projection_shape_and_reconciliation():
    """The `_projection` block has the year-by-year table + terminal + bridge,
    and the bridge reconciles: pv_fcfs + pv_terminal - net_debt == intrinsic_equity."""
    hist = _synthetic_historical()
    r = _project_scenario(copy.deepcopy(hist), "base", None, wacc=0.09,
                          return_projection=True)
    proj = r["_projection"]
    years = proj["years"]
    assert len(years) == r["projection_years"]
    assert years[0]["year"] == 1
    # Each row carries the cells the spreadsheet needs.
    for row in years:
        for key in ("year", "growth", "revenue", "margin", "ebitda",
                    "reinvestment", "fcf", "wacc", "discount_factor", "pv_fcf"):
            assert key in row
    # Terminal decomposition present + weights sum to 1.
    term = proj["terminal"]
    assert abs(term["tv_weight_gordon"] + term["tv_weight_exit"] - 1.0) < 1e-9
    assert term["terminal_value"] == r["terminal_value"]
    # Equity bridge reconciles to the headline intrinsic value (rounding-tolerant).
    bridge = proj["bridge"]
    recomputed = bridge["pv_fcfs"] + bridge["pv_terminal"] - bridge["net_debt"]
    assert abs(recomputed - bridge["intrinsic_equity"]) <= 2.0
    assert bridge["intrinsic_equity"] == r["intrinsic_value"]
    # The summary `present_value_fcfs` equals the bridge pv_fcfs.
    assert bridge["pv_fcfs"] == r["present_value_fcfs"]

"""Every tornado assumption must actually move the valuation.

Audited defect: the tornado wrote its shocks into the `historical` dict, but
_project_scenario reads `terminal_growth` and `exit_multiple` from its separate
`assumptions` argument (`a = assumptions or {}`). Two of five rows therefore
reported span 0.00 in BOTH directions, and the chart ranked two real levers as
irrelevant. `base_growth` / `margin_y5` / `wacc` only appeared to work because
those are read from `historical` or passed directly.

A tornado that reports an input as irrelevant when it is merely unwired is worse
than no tornado, so these assert on movement, not on the call shape.
"""
from __future__ import annotations

import pytest

from app.engines.analyst_tools import _baseline_exit_multiple, _baseline_terminal_growth
from app.engines.forward_model import _project_scenario


def _hist():
    return {
        "shares_outstanding": 7_400_000_000.0,
        "latest_revenue": 281_700_000_000.0,
        "ebitda_margin_avg": 0.45,
        "ebitda_margin_latest": 0.46,
        "capex_pct_rev_avg": 0.20,
        "nwc_delta_approx": 0.01,
        "effective_tax_rate": 0.18,
        "total_debt": 97_000_000_000.0,
        "cash_and_equivalents": 75_000_000_000.0,
        "rev_cagr_5y": 0.14,
        "sector": "Technology",
        "hist_roic": 0.28,
        "share_growth_annual": -0.008,
    }


def _price(assumptions=None, wacc=0.085):
    return _project_scenario(_hist(), "base", None, wacc=wacc,
                             assumptions=assumptions or None).get("implied_price")


@pytest.mark.parametrize("key,baseline_fn", [
    ("terminal_growth", _baseline_terminal_growth),
    ("exit_multiple", _baseline_exit_multiple),
])
def test_assumption_moves_the_price_in_both_directions(key, baseline_fn):
    base_price = _price()
    cur = baseline_fn(_hist())
    up = _price({key: cur * 1.10})
    down = _price({key: max(0.0 if key == "terminal_growth" else 1.0, cur * 0.90)})
    assert base_price and up and down
    assert up != pytest.approx(base_price, rel=1e-9), f"{key}: +10% shock moved nothing"
    assert down != pytest.approx(base_price, rel=1e-9), f"{key}: -10% shock moved nothing"
    assert up > down, f"{key}: shock direction is inverted"


def test_baselines_match_what_the_model_would_have_used():
    """If the baseline drifts from _project_scenario's default, the reported
    percentage moves are measured against the wrong anchor."""
    h = _hist()
    tg = _baseline_terminal_growth(h)
    # Passing the baseline explicitly must reproduce the unshocked price.
    assert _price({"terminal_growth": tg}) == pytest.approx(_price(), rel=1e-6)
    xm = _baseline_exit_multiple(h)
    assert _price({"exit_multiple": xm}) == pytest.approx(_price(), rel=1e-6)


def test_shocking_via_historical_is_the_bug_and_stays_dead():
    """Pin the actual regression: writing into `historical` must NOT move the
    price, which is why the shock has to go through `assumptions`."""
    h = _hist()
    h["terminal_growth"] = 0.99          # absurd value, wrong channel
    h["exit_multiple"] = 99.0
    via_historical = _project_scenario(h, "base", None, wacc=0.085).get("implied_price")
    assert via_historical == pytest.approx(_price(), rel=1e-9), (
        "historical now feeds these keys — update the tornado, this test's premise changed"
    )

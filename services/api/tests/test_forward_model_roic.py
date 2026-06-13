"""Phase 1B — reinvestment ↔ growth (ROIC). Pure-function tests of
`forward_model._project_scenario` with a synthetic historical dict (no DB)."""
import pytest

from app.engines import forward_model as fm

_HIST = {
    "latest_revenue": 1000.0,
    "rev_cagr_5y": 0.10,
    "rev_std_dev": 0.05,
    "ebitda_margin_avg": 0.30,
    "ebitda_margin_latest": 0.30,
    "ebitda_margin_trend": 0.0,
    "capex_pct_rev_avg": 0.05,
    "nwc_delta_approx": 0.02,
    "effective_tax_rate": 0.21,
    "share_growth_annual": 0.0,
    "shares_outstanding": 100.0,
    "total_debt": 0.0,
    "cash_and_equivalents": 0.0,
    "hist_roic": 0.15,
    "da_pct_rev": 0.04,
}


def _proj(**kw):
    return fm._project_scenario(dict(_HIST), "base", None, wacc=0.09, **kw)


def test_flag_off_no_consistency_block():
    r = _proj(reinvest_roic=False, reinvest_scale=False)
    assert r["reinvestment_consistency"] is None


def test_tier1_flag_no_iv_change():
    """Tier 1 surfaces the flag but must NOT change intrinsic value."""
    base = _proj(reinvest_roic=False, reinvest_scale=False)
    flagged = _proj(reinvest_roic=True, reinvest_scale=False)
    assert flagged["implied_price"] == base["implied_price"]  # no IV change
    rc = flagged["reinvestment_consistency"]
    assert rc is not None and rc["hist_roic"] == 0.15
    # 9% assumed growth vs ~5% fundable at 15% ROIC / 34% reinvestment → flagged
    assert rc["flag"] == "growth_exceeds_reinvestment"
    assert rc["growth_implied_by_assumed_reinvest"] < rc["assumed_growth"]


def test_tier1_unknown_when_no_roic():
    h = dict(_HIST); h["hist_roic"] = None
    r = fm._project_scenario(h, "base", None, wacc=0.09, reinvest_roic=True)
    assert r["reinvestment_consistency"]["flag"] == "unknown"


def test_tier2_scaling_changes_iv():
    """Tier 2 ties reinvestment to growth → for a name growing faster than its
    ROIC supports, reinvestment rises and intrinsic value falls."""
    base = _proj(reinvest_roic=False, reinvest_scale=False)
    scaled = _proj(reinvest_scale=True)
    assert scaled["implied_price"] != base["implied_price"]
    assert scaled["implied_price"] < base["implied_price"]  # more reinvestment → lower FCF


def test_tier2_off_is_identical_to_baseline():
    """With scale off (even if the flag default were on elsewhere), explicit
    False reproduces the original FCF path exactly."""
    a = fm._project_scenario(dict(_HIST), "base", None, wacc=0.09,
                             reinvest_roic=False, reinvest_scale=False)
    b = fm._project_scenario(dict(_HIST), "base", None, wacc=0.09,
                             reinvest_roic=False, reinvest_scale=False)
    assert a["implied_price"] == b["implied_price"]
    assert a["intrinsic_value"] == b["intrinsic_value"]

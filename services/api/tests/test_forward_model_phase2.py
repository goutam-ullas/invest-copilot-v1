"""Phase 2 — growth path v2 (per-year array + continuous fade + smooth horizon),
mid-year discounting, normalized terminal margin. Pure-function tests of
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


def _proj(hist=None, **kw):
    return fm._project_scenario(dict(hist or _HIST), "base", None, wacc=0.09, **kw)


def _baseline():
    # everything explicitly off → legacy behavior
    return _proj(reinvest_roic=False, reinvest_scale=False, growth_path_v2=False,
                 midyear=False, normalized_terminal_margin=False)


def test_baseline_reproducible():
    a, b = _baseline(), _baseline()
    assert a["implied_price"] == b["implied_price"]


def test_midyear_raises_iv():
    base = _baseline()
    mid = _proj(midyear=True)
    assert mid["implied_price"] > base["implied_price"]  # ~+(1+wacc)^0.5


def test_growth_v2_fade_lowers_iv_for_grower():
    """Continuous fade from year 1 toward terminal is more conservative than a
    flat explicit rate, so a grower's IV comes down."""
    base = _baseline()
    v2 = _proj(growth_path_v2=True)
    assert v2["projection_years"] == 5
    assert v2["implied_price"] < base["implied_price"]


def test_smooth_horizon_removes_cliff():
    """Legacy cliffs 5→10 at 15%; v2 glides (≈7y at 14%, ≈8y at 16%)."""
    h14 = dict(_HIST); h14["rev_cagr_5y"] = 0.14 / 0.9   # effective ≈ 0.14
    h16 = dict(_HIST); h16["rev_cagr_5y"] = 0.16 / 0.9   # effective ≈ 0.16
    assert _proj(h14, growth_path_v2=False)["projection_years"] == 5
    assert _proj(h16, growth_path_v2=False)["projection_years"] == 10
    assert _proj(h14, growth_path_v2=True)["projection_years"] == 7
    assert _proj(h16, growth_path_v2=True)["projection_years"] == 8


def test_growth_path_array_honored():
    """An explicit per-year array drives the projection — all-zeros → flat
    revenue → much lower IV than the growing baseline."""
    base = _baseline()
    zeros = _proj(growth_path=[0.0, 0.0, 0.0, 0.0, 0.0], growth_path_v2=True)
    assert zeros["implied_price"] < base["implied_price"]


def test_normalized_terminal_margin():
    base = _baseline()
    # equal margin → ~no change
    same = _proj(assumptions={"terminal_margin": 0.30}, normalized_terminal_margin=True)
    assert abs(same["implied_price"] - base["implied_price"]) / base["implied_price"] < 0.02
    # lower normalized terminal margin → lower terminal value → lower IV
    lower = _proj(assumptions={"terminal_margin": 0.12}, normalized_terminal_margin=True)
    assert lower["implied_price"] < base["implied_price"]


def test_sector_exit_multiple_fallback():
    """Phase 3A — uncalibrated exit-multiple fallback is sector + ROIC aware,
    replacing the flat 18x/14x."""
    assert _baseline()["exit_multiple_used"] == 14.0          # mature default
    assert _proj(sector_exit_multiple=True)["exit_multiple_used"] == 13.0  # no sector → 13
    h = dict(_HIST); h["sector"] = "Energy"
    assert _proj(h, sector_exit_multiple=True)["exit_multiple_used"] == 7.0  # energy 7, roic 0.15 no tilt
    # a calibrated exit_multiple still wins over the sector fallback
    cal = _proj(assumptions={"exit_multiple": 22.0}, sector_exit_multiple=True)
    assert cal["exit_multiple_used"] == 22.0


def test_all_flags_off_equals_explicit_legacy():
    """No params (all None → module flags, all default off in test env) == explicit-off."""
    assert _proj()["implied_price"] == _baseline()["implied_price"]

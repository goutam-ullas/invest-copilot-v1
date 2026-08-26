"""The reverse-DCF must have somewhere to put a valuation premium other than `g`.

Audited defect: `forward_model._reverse_dcf` held share count fixed, used a pure
Gordon terminal at a module constant, and held margin flat — so a premium name's
entire multiple landed in revenue growth. The audited MSFT run implied 29.1%/yr
for five years against ~12-14% realistic.

Equivalent repairs exist for the OTHER reverse DCF (app/evals/expectations_inversion)
behind XE_INVERSION_*; those flags never reached this code path.
"""
from __future__ import annotations

import importlib

import pytest


def _fm(monkeypatch, buyback="0", exit_mult="0"):
    """Reimport forward_model with the gates set, since they are module-level."""
    monkeypatch.setenv("REVERSE_DCF_BUYBACK_ENABLED", buyback)
    monkeypatch.setenv("REVERSE_DCF_EXIT_MULTIPLE_ENABLED", exit_mult)
    import app.engines.forward_model as fm
    return importlib.reload(fm)


def _hist(**over):
    h = {
        "shares_outstanding": 7_400_000_000.0,
        "latest_revenue": 281_700_000_000.0,
        "ebitda_margin_avg": 0.45,
        "capex_pct_rev_avg": 0.20,
        "nwc_delta_approx": 0.01,
        "effective_tax_rate": 0.18,
        "total_debt": 97_000_000_000.0,
        "cash_and_equivalents": 75_000_000_000.0,
        "rev_cagr_5y": 0.14,
        "sector": "Technology",
        "hist_roic": 0.28,
        "share_growth_annual": -0.008,   # ~0.8%/yr retired
    }
    h.update(over)
    return h


def test_flags_off_is_unchanged(monkeypatch):
    """Off must be bit-identical to the pre-fix solve: shares fixed, pure Gordon."""
    fm = _fm(monkeypatch, "0", "0")
    out = fm._reverse_dcf(_hist(), 0.085, 491.71)
    assert out is not None
    g_off = out["implied_revenue_cagr"]

    # Recompute the OLD arithmetic independently and require an exact match.
    h = _hist()
    shares, rev0 = h["shares_outstanding"], h["latest_revenue"]
    net_debt = h["total_debt"] - h["cash_and_equivalents"]
    wacc, tg = 0.085, fm.WACC_TERMINAL_GROWTH_BASE
    de = (lambda t: t - 0.5) if fm.DCF_MIDYEAR_DISCOUNTING_ENABLED else (lambda t: t)

    def old_price(g):
        rev, pv, last = rev0, 0.0, 0.0
        for t in range(1, 6):
            rev *= (1.0 + g)
            fcf = rev * h["ebitda_margin_avg"] * (1 - h["effective_tax_rate"]) \
                - rev * h["capex_pct_rev_avg"] - rev * h["nwc_delta_approx"]
            pv += fcf / ((1 + wacc) ** de(t)); last = fcf
        tge = min(tg, wacc - 0.01)
        tv = last * (1 + tge) / (wacc - tge)
        return (pv + tv / ((1 + wacc) ** de(5)) - net_debt) / shares

    lo, hi = -0.20, 0.50
    for _ in range(50):
        mid = (lo + hi) / 2
        if old_price(mid) < 491.71: lo = mid
        else: hi = mid
        if abs(hi - lo) < 0.0001: break
    assert g_off == pytest.approx(round((lo + hi) / 2, 4), abs=1e-4)


def test_buyback_channel_lowers_the_implied_bar(monkeypatch):
    """Retiring shares accretes per-share value, so less has to come from `g`."""
    g_off = _fm(monkeypatch, "0", "0")._reverse_dcf(_hist(), 0.085, 491.71)["implied_revenue_cagr"]
    g_bb  = _fm(monkeypatch, "1", "0")._reverse_dcf(_hist(), 0.085, 491.71)["implied_revenue_cagr"]
    assert g_bb < g_off, "buyback channel did not reduce the implied growth bar"


def test_dilution_raises_it_symmetrically(monkeypatch):
    """The sign must work both ways — a diluting name needs MORE growth."""
    dil = _hist(share_growth_annual=+0.02)
    g_off = _fm(monkeypatch, "0", "0")._reverse_dcf(dil, 0.085, 491.71)["implied_revenue_cagr"]
    g_on  = _fm(monkeypatch, "1", "0")._reverse_dcf(dil, 0.085, 491.71)["implied_revenue_cagr"]
    assert g_on > g_off, "dilution should raise the bar, not lower it"


def test_exit_multiple_channel_lowers_the_implied_bar(monkeypatch):
    """A quality name's richer terminal multiple gets somewhere to live."""
    g_off = _fm(monkeypatch, "0", "0")._reverse_dcf(_hist(), 0.085, 491.71)["implied_revenue_cagr"]
    g_ex  = _fm(monkeypatch, "0", "1")._reverse_dcf(_hist(), 0.085, 491.71)["implied_revenue_cagr"]
    assert g_ex < g_off


def test_channels_compose(monkeypatch):
    g_off  = _fm(monkeypatch, "0", "0")._reverse_dcf(_hist(), 0.085, 491.71)["implied_revenue_cagr"]
    g_both = _fm(monkeypatch, "1", "1")._reverse_dcf(_hist(), 0.085, 491.71)["implied_revenue_cagr"]
    assert g_both < g_off
    assert g_both > -0.20, "solve collapsed to the bisection floor"


def test_blend_weight_does_not_depend_on_the_solved_growth(monkeypatch):
    """is_high_growth must be frozen from HISTORICAL growth. Deriving it from the
    solved `g` puts a step discontinuity in a function the bisection assumes is
    monotonic — the failure mode recorded when the XE kernel was repaired."""
    fm = _fm(monkeypatch, "1", "1")
    # Two prices that straddle the 15% growth line; the solve must stay smooth.
    prev = None
    for price in (300.0, 400.0, 491.71, 600.0, 700.0):
        g = fm._reverse_dcf(_hist(), 0.085, price)["implied_revenue_cagr"]
        if prev is not None:
            assert g >= prev - 1e-6, f"implied growth fell as price rose ({price})"
        prev = g


def test_solver_still_converges(monkeypatch):
    fm = _fm(monkeypatch, "1", "1")
    out = fm._reverse_dcf(_hist(), 0.085, 491.71)
    assert out["implied_price_check"] == pytest.approx(491.71, rel=0.02), \
        "solved price does not reproduce the input price"

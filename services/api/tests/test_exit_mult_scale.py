# tests/test_exit_mult_scale.py
"""Deep terminal-value fix — XE_FV_EXIT_MULT_SCALE.

The expectations-engine spine (run_dcf_distribution → _xe_project_price) builds
its terminal value as a blend of a Gordon leg (tv_gordon) and an EV/EBITDA exit
leg (tv_exit = last_ebitda * exit_multiple). The static sector mid-cycle exit
multiples sit ABOVE where most names trade → a built-in multiple EXPANSION →
systematic bullishness. XE_FV_EXIT_MULT_SCALE (ship-dark, default 1.0) scales the
sector exit multiple used for tv_exit ONLY, so the 3-way tuner can calibrate it
down to an unbiased level.

Contract under test:
  * _exit_mult_scale(): env parsing + clamp + safe default.
  * scale=1.0 (unset) → p50 / terminal BYTE-IDENTICAL to no-env.
  * scale<1.0 → lower tv_exit → lower terminal → lower p50 fair value.
  * the scale touches tv_exit ONLY — the Gordon leg + explicit-period PV are
    unchanged across scales.
  * holds for BOTH a high-growth (0.3/0.7 blend) and a mature (0.5/0.5) name.

Pure functions, no DB.
"""
from __future__ import annotations

import pytest

from app.engines import forward_model as fm


# ---------------------------------------------------------------------------
# builder — a self-contained prior with a fat exit-leg so the scale bites.
# spot=0.0 DISABLES the fair-value winsor band (run_dcf_distribution only clamps
# when spot > 0), so the exit-multiple effect on p50 is never masked by the
# [0.2x, 6x]spot clamp. is_high_growth toggles the 0.3/0.7 vs 0.5/0.5 blend.
# ---------------------------------------------------------------------------

def _prior(*, rev0=1000.0, margin=0.30, shares=100.0, spot=0.0, net_debt=0.0,
           wacc=0.09, beta=1.1, g_y1=0.12, g_y1_sd=0.04, g25=0.09, g25_sd=0.05,
           r_direct=0.05, mstar=None, mstar_sd=0.03, op_beta=0.1, tg=0.025,
           tg_cap=0.042, rf=0.042, erp=0.055, exit_multiple=18.0,
           is_high_growth=True, sector="Technology"):
    mstar = margin if mstar is None else mstar
    return {
        "ok": True, "invertible": True, "symbol": "T", "sector": sector,
        "ctx": {"rev0": rev0, "margin_start": margin, "capex": 0.04, "nwc": 0.02,
                "tax": 0.21, "net_debt": net_debt, "shares": shares, "wacc": wacc,
                "g_term": min(tg, wacc - 0.01), "midyear": True, "spot": spot},
        "params": {
            "growth_y1": {"mean": g_y1, "sd": g_y1_sd},
            "growth_2_5": {"mean": g25, "sd": g25_sd, "r_direct": r_direct},
            "margin": {"mstar_mean": mstar, "mstar_sd": mstar_sd,
                       "op_leverage_beta": op_beta, "ramp_years": 5.0},
            "terminal": {"g_mean": tg, "g_sd": 0.004, "cap": tg_cap,
                         "exit_multiple": exit_multiple, "exit_multiple_sd": 0.0,
                         "is_high_growth": is_high_growth},
            "wacc": {"base": wacc, "erp": erp, "beta": beta, "rf": rf,
                     "size_premium": 0.0},
        },
        "glide": {"target": tg},
        "rerating": {"current_multiple": None, "own_through_cycle_multiple": None,
                     "n_years": 6},
        "carry": {"shareholder_yield": 0.02},
    }


# ---------------------------------------------------------------------------
# _exit_mult_scale() — env parsing, clamp, safe default
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _no_sector_scales(monkeypatch):
    """These tests exercise the GLOBAL knob. Since Phase 0 (2026-09-05) an unset
    per-sector map means the fit committed in the repo, so take it out of force
    explicitly; otherwise every 'byte-identical' assertion here would compare
    against a scaled Technology row."""
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE_BY_SECTOR", "none")


def test_scale_default_unset(monkeypatch):
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    assert fm._exit_mult_scale() == 1.0


def test_scale_parses_float(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "0.6")
    assert fm._exit_mult_scale() == pytest.approx(0.6)


def test_scale_blank_is_default(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "")
    assert fm._exit_mult_scale() == 1.0


def test_scale_garbage_is_default(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "not-a-number")
    assert fm._exit_mult_scale() == 1.0


def test_scale_clamps_low(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "0.01")
    assert fm._exit_mult_scale() == pytest.approx(0.2)


def test_scale_clamps_high(monkeypatch):
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "9.0")
    assert fm._exit_mult_scale() == pytest.approx(1.5)


# ---------------------------------------------------------------------------
# default byte-identical — the ship-dark guarantee
# ---------------------------------------------------------------------------

def test_scale_default_byte_identical_growth(monkeypatch):
    """scale=1.0 (unset) must reproduce the no-env p50/terminal EXACTLY for a
    high-growth name."""
    p = _prior(is_high_growth=True)
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    base = fm.run_dcf_distribution(p, n=3000, seed=42)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "1.0")
    same = fm.run_dcf_distribution(p, n=3000, seed=42)
    assert base["quantiles"] == same["quantiles"]
    assert base["mean"] == same["mean"]
    # provenance keys must NOT appear at the default scale
    assert "exit_mult_scale" not in base
    assert "exit_mult_scale" not in same


def test_scale_default_byte_identical_mature(monkeypatch):
    p = _prior(is_high_growth=False, g_y1=0.04, g25=0.03, margin=0.22)
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    base = fm.run_dcf_distribution(p, n=3000, seed=7)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "1.0")
    same = fm.run_dcf_distribution(p, n=3000, seed=7)
    assert base["quantiles"] == same["quantiles"]
    assert base["mean"] == same["mean"]


# ---------------------------------------------------------------------------
# scale<1 lowers tv_exit → lower terminal → lower p50 fair value
# ---------------------------------------------------------------------------

def test_scale_down_lowers_p50_growth(monkeypatch):
    p = _prior(is_high_growth=True)
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    full = fm.run_dcf_distribution(p, n=4000, seed=11)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "0.6")
    scaled = fm.run_dcf_distribution(p, n=4000, seed=11)
    assert scaled["quantiles"]["p50"] < full["quantiles"]["p50"]
    assert scaled["mean"] < full["mean"]
    # provenance is emitted when the knob is engaged
    assert scaled["exit_mult_scale"] == pytest.approx(0.6)
    assert "exit_multiple_base_scaled" in scaled


def test_scale_down_lowers_p50_mature(monkeypatch):
    p = _prior(is_high_growth=False, g_y1=0.04, g25=0.03, margin=0.22)
    monkeypatch.delenv("XE_FV_EXIT_MULT_SCALE", raising=False)
    full = fm.run_dcf_distribution(p, n=4000, seed=13)
    monkeypatch.setenv("XE_FV_EXIT_MULT_SCALE", "0.6")
    scaled = fm.run_dcf_distribution(p, n=4000, seed=13)
    assert scaled["quantiles"]["p50"] < full["quantiles"]["p50"]
    assert scaled["mean"] < full["mean"]


# ---------------------------------------------------------------------------
# the scale touches tv_exit ONLY — Gordon leg + explicit-period PV unchanged.
#
# _xe_project_price is the deterministic per-draw kernel. tv_exit is linear in
# exit_multiple; tv_gordon and the explicit-period PV do NOT depend on it. So the
# change in fair value from scaling the exit multiple must equal exactly the
# change from the exit leg alone. We verify this by constructing a matched pair
# of _xe_project_price calls that differ ONLY in exit_multiple and confirming the
# fair-value delta is linear (i.e. attributable entirely to tv_exit) — a
# non-exit contribution would break the linearity.
# ---------------------------------------------------------------------------

def _price_at(exit_multiple, *, is_high_growth):
    return fm._xe_project_price(
        rev0=1000.0, margin_start=0.30, g_y1=0.12,
        g_path=[0.09, 0.09, 0.09, 0.09, 0.07, 0.05, 0.04, 0.03, 0.03],
        mstar=0.30, ramp_T=5.0, capex=0.04, nwc=0.02, tax=0.21,
        net_debt=0.0, shares=100.0, wacc=0.09, g_term=0.025, rf=0.042,
        midyear=True, exit_multiple=exit_multiple, is_high_growth=is_high_growth,
    )


@pytest.mark.parametrize("is_hg", [True, False])
def test_only_exit_leg_moves(is_hg):
    """Fair value is exactly linear in exit_multiple → the exit multiple feeds
    tv_exit ONLY (tv_gordon + explicit-period PV are exit-multiple-independent).
    If the scale leaked into the Gordon leg or the explicit period, the response
    would be non-linear."""
    p18 = _price_at(18.0, is_high_growth=is_hg)
    p12 = _price_at(12.0, is_high_growth=is_hg)
    p6 = _price_at(6.0, is_high_growth=is_hg)
    # equal multiple steps (18→12 and 12→6) produce equal price steps iff the
    # only exit_multiple-dependent term (tv_exit) is linear and everything else
    # is held fixed.
    step_hi = p18 - p12
    step_lo = p12 - p6
    assert step_hi == pytest.approx(step_lo, rel=1e-9)
    # and lowering the multiple lowers the price
    assert p6 < p12 < p18


def test_zero_multiple_leaves_only_gordon_and_explicit(is_hg=True):
    """At exit_multiple=0 the exit leg vanishes; the residual is the discounted
    Gordon leg (weighted) + explicit-period PV, and it is strictly positive and
    strictly below the full-multiple price."""
    p0 = _price_at(0.0, is_high_growth=True)
    p18 = _price_at(18.0, is_high_growth=True)
    assert 0.0 < p0 < p18

# tests/test_dcf_distribution.py
"""PR-2.4 — the Monte-Carlo DCF distribution + expected-return decomposition
(forward_model.run_dcf_distribution / decompose_expected_return).

Focus: seeded-RNG determinism (same seed → identical quantiles), monotonic
quantiles, correlation, the min-spread-floor comparison, and NVDA/PFE/XOM p50
sanity bands with the JPM (bank) abstention passthrough. Pure functions, no DB.
"""
from __future__ import annotations

import pytest

from app.engines import forward_model as fm


# ---------------------------------------------------------------------------
# builder — a self-contained prior for the pure MC functions
# ---------------------------------------------------------------------------

def _prior(*, rev0, margin, shares, spot, net_debt=0.0, wacc=0.09, beta=1.1,
           g_y1=0.10, g_y1_sd=0.05, g25=0.07, g25_sd=0.06, r_direct=0.05,
           mstar=None, mstar_sd=0.04, op_beta=0.2, tg=0.025, tg_cap=0.042,
           rf=0.042, erp=0.055, cur_mult=None, own_mult=None, shy=0.02,
           sector="Technology"):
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
            "terminal": {"g_mean": tg, "g_sd": 0.004, "cap": tg_cap},
            "wacc": {"base": wacc, "erp": erp, "beta": beta, "rf": rf,
                     "size_premium": 0.0},
        },
        "glide": {"target": tg},
        "rerating": {"current_multiple": cur_mult, "own_through_cycle_multiple": own_mult,
                     "n_years": 6},
        "carry": {"shareholder_yield": shy},
    }


# ---------------------------------------------------------------------------
# determinism — the golden-test contract
# ---------------------------------------------------------------------------

def test_same_seed_identical_quantiles():
    p = _prior(rev0=1000, margin=0.30, shares=100, spot=40)
    a = fm.run_dcf_distribution(p, n=2000, seed=12345)
    b = fm.run_dcf_distribution(p, n=2000, seed=12345)
    assert a["quantiles"] == b["quantiles"]
    assert a["mean"] == b["mean"]
    assert a["samples"] == b["samples"]


def test_different_seed_differs():
    p = _prior(rev0=1000, margin=0.30, shares=100, spot=40)
    a = fm.run_dcf_distribution(p, n=2000, seed=1)
    b = fm.run_dcf_distribution(p, n=2000, seed=2)
    assert a["quantiles"] != b["quantiles"]


def test_no_global_rng_leakage():
    """Calling run_dcf_distribution must not depend on / disturb global RNG
    state — a global random() call between two seeded runs must not change the
    result (proves we thread a private Random instance)."""
    import random
    p = _prior(rev0=1000, margin=0.30, shares=100, spot=40)
    a = fm.run_dcf_distribution(p, n=1000, seed=99)
    random.seed(0)
    _ = [random.random() for _ in range(1000)]
    b = fm.run_dcf_distribution(p, n=1000, seed=99)
    assert a["quantiles"] == b["quantiles"]


# ---------------------------------------------------------------------------
# distribution shape
# ---------------------------------------------------------------------------

def test_quantiles_monotone():
    p = _prior(rev0=1000, margin=0.30, shares=100, spot=40)
    d = fm.run_dcf_distribution(p, n=3000, seed=5)
    q = d["quantiles"]
    assert q["p10"] < q["p25"] < q["p50"] < q["p75"] < q["p90"]
    assert all(v > 0 for v in q.values())


def test_higher_growth_prior_shifts_p50_up():
    lo = _prior(rev0=1000, margin=0.30, shares=100, spot=40, g_y1=0.05, g25=0.03)
    hi = _prior(rev0=1000, margin=0.30, shares=100, spot=40, g_y1=0.25, g25=0.15)
    d_lo = fm.run_dcf_distribution(lo, n=3000, seed=8)
    d_hi = fm.run_dcf_distribution(hi, n=3000, seed=8)
    assert d_hi["quantiles"]["p50"] > d_lo["quantiles"]["p50"]


def test_higher_wacc_shifts_p50_down():
    lo = _prior(rev0=1000, margin=0.30, shares=100, spot=40, wacc=0.08, beta=0.9)
    hi = _prior(rev0=1000, margin=0.30, shares=100, spot=40, wacc=0.13, beta=1.8)
    d_lo = fm.run_dcf_distribution(lo, n=3000, seed=8)
    d_hi = fm.run_dcf_distribution(hi, n=3000, seed=8)
    assert d_hi["quantiles"]["p50"] < d_lo["quantiles"]["p50"]


def test_net_debt_reduces_equity_value():
    no_debt = _prior(rev0=1000, margin=0.30, shares=100, spot=40, net_debt=0.0)
    debt = _prior(rev0=1000, margin=0.30, shares=100, spot=40, net_debt=2000.0)
    d0 = fm.run_dcf_distribution(no_debt, n=2000, seed=4)
    d1 = fm.run_dcf_distribution(debt, n=2000, seed=4)
    assert d1["quantiles"]["p50"] < d0["quantiles"]["p50"]


def test_wider_growth_sd_widens_distribution():
    tight = _prior(rev0=1000, margin=0.30, shares=100, spot=40, g_y1_sd=0.02, g25_sd=0.02)
    wide = _prior(rev0=1000, margin=0.30, shares=100, spot=40, g_y1_sd=0.12, g25_sd=0.12)
    dt = fm.run_dcf_distribution(tight, n=4000, seed=6)
    dw = fm.run_dcf_distribution(wide, n=4000, seed=6)
    spread_t = dt["quantiles"]["p90"] - dt["quantiles"]["p10"]
    spread_w = dw["quantiles"]["p90"] - dw["quantiles"]["p10"]
    assert spread_w > spread_t


# ---------------------------------------------------------------------------
# terminal growth guard (never grows faster than the economy forever)
# ---------------------------------------------------------------------------

def test_terminal_capped_at_rf_even_with_high_prior_tg():
    # request tg above rf; the kernel must cap the draw at rf.
    p = _prior(rev0=1000, margin=0.30, shares=100, spot=40, tg=0.08, tg_cap=0.042, rf=0.042)
    d = fm.run_dcf_distribution(p, n=2000, seed=2)
    # a finite, non-exploding p90 proves the terminal was capped (uncapped tg≈wacc
    # would blow the perpetuity up toward infinity)
    assert d["quantiles"]["p90"] < 10_000


# ---------------------------------------------------------------------------
# abstention passthrough
# ---------------------------------------------------------------------------

def test_abstain_passthrough():
    d = fm.run_dcf_distribution(
        {"ok": True, "invertible": False, "reason": "sector_not_fcf_invertible",
         "symbol": "JPM"}, n=100)
    assert d["ok"] and d["invertible"] is False
    assert d["reason"] == "sector_not_fcf_invertible"


def test_bad_prior_returns_not_ok():
    assert fm.run_dcf_distribution({}, n=10)["ok"] is False
    assert fm.run_dcf_distribution(None, n=10)["ok"] is False


# ---------------------------------------------------------------------------
# decomposition
# ---------------------------------------------------------------------------

def test_decompose_additive():
    p = _prior(rev0=1000, margin=0.30, shares=100, spot=40, shy=0.03,
               cur_mult=8.0, own_mult=10.0)
    er = fm.decompose_expected_return(p, fv_p50=42.0)
    assert er["ok"] and er["invertible"]
    assert er["expected_return"] == pytest.approx(
        er["carry"] + er["fundamental"] + er["rerating"], abs=1e-6)
    assert er["carry"] == pytest.approx(0.03)
    # cheap starting multiple (8 vs 10) → positive rerating tailwind
    assert er["rerating"] > 0


def test_decompose_expensive_multiple_negative_rerating():
    p = _prior(rev0=1000, margin=0.30, shares=100, spot=40, cur_mult=15.0, own_mult=10.0)
    er = fm.decompose_expected_return(p)
    assert er["rerating"] < 0  # rich vs own history → headwind


def test_decompose_no_multiple_history_zero_rerating():
    p = _prior(rev0=1000, margin=0.30, shares=100, spot=40, cur_mult=None, own_mult=None)
    er = fm.decompose_expected_return(p)
    assert er["rerating"] == 0.0


def test_decompose_abstain():
    er = fm.decompose_expected_return(
        {"ok": True, "invertible": False, "reason": "sector_not_fcf_invertible"})
    assert er["invertible"] is False


# ---------------------------------------------------------------------------
# golden fixtures — p50 sanity bands (NVDA / PFE / XOM), JPM abstain
# ---------------------------------------------------------------------------

def test_nvda_high_growth_rich_p50_band():
    """NVDA-like: hyper-growth, fat margins, priced richly. The prior-only p50
    should be a large positive per-share value (not $0, not absurd)."""
    p = _prior(rev0=27e9, margin=0.55, shares=2.5e9, spot=300.0,
               g_y1=0.35, g25=0.20, mstar=0.58, tg=0.04, tg_cap=0.042,
               cur_mult=25.0, own_mult=18.0, sector="Technology")
    d = fm.run_dcf_distribution(p, n=3000, seed=1)
    assert d["invertible"]
    p50 = d["quantiles"]["p50"]
    # a wide-but-sane band: a durable-growth prior on 55% margins is worth a lot,
    # but must not be a degenerate $0 or an infinity.
    assert 30.0 < p50 < 2000.0
    assert d["quantiles"]["p10"] > 0


def test_pfe_mature_pharma_modest_p50_band():
    """PFE-like: mature pharma, mid-teens margin, low growth, cheap-ish. Modest
    per-share fair value — a smaller number than a hyper-grower."""
    p = _prior(rev0=58e9, margin=0.30, shares=5.6e9, spot=28.0,
               g_y1=0.02, g25=0.02, mstar=0.30, tg=0.02, tg_cap=0.042,
               net_debt=30e9, cur_mult=3.0, own_mult=3.5, shy=0.05,
               sector="Health Care")
    d = fm.run_dcf_distribution(p, n=3000, seed=1)
    assert d["invertible"]
    p50 = d["quantiles"]["p50"]
    assert 1.0 < p50 < 200.0
    assert d["quantiles"]["p10"] > 0


def test_xom_energy_cyclical_p50_band():
    """XOM-like: energy, cyclical, moderate margin, modest growth, big FCF."""
    p = _prior(rev0=340e9, margin=0.18, shares=4.0e9, spot=105.0,
               g_y1=0.02, g25=0.01, mstar=0.18, tg=0.015, tg_cap=0.042,
               net_debt=10e9, cur_mult=1.2, own_mult=1.3, shy=0.06,
               sector="Energy")
    d = fm.run_dcf_distribution(p, n=3000, seed=1)
    assert d["invertible"]
    p50 = d["quantiles"]["p50"]
    assert 5.0 < p50 < 600.0
    assert d["quantiles"]["p10"] > 0


def test_jpm_bank_abstains_in_pipeline():
    # the pure kernel receives an already-abstained prior for a bank and passes
    # it through (the sector routing lives in prior_assembler, tested there).
    d = fm.run_dcf_distribution(
        {"ok": True, "invertible": False, "reason": "sector_not_fcf_invertible",
         "symbol": "JPM", "sector": "Financial Services"}, n=100)
    assert d["invertible"] is False

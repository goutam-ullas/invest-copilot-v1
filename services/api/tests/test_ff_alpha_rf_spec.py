"""Tests for the excess-return specification in app/evals/ff_alpha.py (C.2).

THE DEFECT. `regress_on_ff` never subtracted the risk-free rate. That is correct for a
self-financing long/short book -- and wrong for a funded long-only absolute return, because
`mkt_rf` is an EXCESS return. Regressing a raw total return against it puts rf into the
intercept:

    r_t = rf_t + a + b*mkt_rf_t + e   =>   alpha_reported = alpha_true + mean(rf)

Mean rf over 2005-2026 is ~1.72%/yr, which is how the QV long-only book's absolute alpha came
to be recorded as -0.02% (t -0.01) when the correct figure is about -1.77%/yr.

These tests use a SYNTHETIC series with a known true alpha, so the assertion is against
arithmetic rather than against another run of the same code.
"""
from __future__ import annotations

import math

import pytest

from app.evals import ff_alpha as fa


def _synthetic_ff(n=120, rf_monthly=0.0025, mkt_monthly=0.006):
    """Flat rf and a market factor with a deterministic wiggle, so OLS is well-conditioned."""
    ff = {}
    for i in range(n):
        ym = f"{2005 + i // 12:04d}{(i % 12) + 1:02d}"
        ff[ym] = {"mkt_rf": mkt_monthly + 0.02 * math.sin(i / 3.0),
                  "smb": 0.001 * math.cos(i / 5.0), "hml": 0.001 * math.sin(i / 7.0),
                  "rmw": 0.001 * math.cos(i / 11.0), "cma": 0.001 * math.sin(i / 13.0),
                  "mom": 0.001 * math.cos(i / 17.0), "rf": rf_monthly}
    return ff


def _ym_key(ym: str) -> str:
    """ff is keyed YYYYMM; a strategy series is keyed YYYY-MM (ff_alpha._yyyymm slices [:4]+[5:7])."""
    return f"{ym[:4]}-{ym[4:]}"


def _funded_long_only(ff, true_alpha_monthly=0.0, beta=1.0, noise=0.008):
    """A FUNDED long-only series: rf + alpha + beta*mkt_rf + idiosyncratic noise.

    The noise is deterministic (reproducible) but near-orthogonal to the factor sinusoids, and
    it is NOT optional: with a noiseless DGP the residual variance collapses, the intercept's
    standard error goes to ~0, and a t-stat assertion becomes meaningless.
    """
    out = {}
    for i, (ym, f) in enumerate(sorted(ff.items())):
        e = noise * math.sin(i * 2.399963229728653)      # golden angle -> low serial correlation
        out[_ym_key(ym)] = f["rf"] + true_alpha_monthly + beta * f["mkt_rf"] + e
    return out


# --------------------------------------------------------------------- the defect
def test_raw_spec_overstates_long_only_alpha_by_exactly_rf():
    """A zero-alpha funded book must report alpha ~= mean(rf) under the raw spec."""
    ff = _synthetic_ff()
    series = _funded_long_only(ff, true_alpha_monthly=0.0)
    d = fa.regress_on_ff(series, ff)                       # default: raw
    assert d["ok"]
    # monthly rf 0.0025 -> the intercept should sit there, not at zero
    assert d["alpha_monthly"] == pytest.approx(0.0025, abs=1e-4)
    assert d["subtract_rf"] is False


def test_excess_spec_recovers_the_true_zero_alpha():
    ff = _synthetic_ff()
    series = _funded_long_only(ff, true_alpha_monthly=0.0)
    d = fa.regress_on_ff(series, ff, subtract_rf=True)
    # noise 0.008 over 120 obs -> intercept SE ~7e-4; allow ~2 SE
    assert d["alpha_monthly"] == pytest.approx(0.0, abs=2e-3)
    assert abs(d["alpha_t"]) < 2.0          # a true zero alpha must not read as significant
    assert d["subtract_rf"] is True


def test_the_gap_between_specs_is_mean_rf():
    """The whole bug, in one assertion."""
    ff = _synthetic_ff()
    series = _funded_long_only(ff, true_alpha_monthly=0.0)
    raw = fa.regress_on_ff(series, ff)["alpha_monthly"]
    exc = fa.regress_on_ff(series, ff, subtract_rf=True)["alpha_monthly"]
    # EXACT regardless of noise: subtracting a constant shifts only the intercept
    assert raw - exc == pytest.approx(0.0025, abs=1e-9)


def test_excess_spec_recovers_a_nonzero_true_alpha():
    """Not inert: a book with real alpha must still show it under the excess spec."""
    ff = _synthetic_ff()
    series = _funded_long_only(ff, true_alpha_monthly=0.001)     # ~1.2%/yr
    d = fa.regress_on_ff(series, ff, subtract_rf=True)
    assert d["alpha_monthly"] == pytest.approx(0.001, abs=2e-3)
    assert d["alpha_annualized_pct"] > 0.5      # a real positive alpha still shows


# ------------------------------------------------- self-financing series are unaffected
def test_active_series_is_unaffected_by_the_flag():
    """book - benchmark has no rf component, so both specs must agree to within mean(rf)...

    and specifically the RAW spec is the correct one for it. Guards against someone
    "fixing" active series by subtracting rf a second time.
    """
    ff = _synthetic_ff()
    book = _funded_long_only(ff, true_alpha_monthly=0.0012, beta=1.0)
    bench = _funded_long_only(ff, true_alpha_monthly=0.0, beta=1.0)
    active = {ym: book[ym] - bench[ym] for ym in book}
    d_raw = fa.regress_on_ff(active, ff)
    d_exc = fa.regress_on_ff(active, ff, subtract_rf=True)
    assert d_raw["alpha_monthly"] == pytest.approx(0.0012, abs=1e-9)     # correct; noise cancels
    # subtracting rf from an already-self-financing series introduces the error
    assert d_exc["alpha_monthly"] == pytest.approx(0.0012 - 0.0025, abs=1e-9)


def test_default_preserves_existing_behaviour():
    """Every existing caller regresses L/S or active series; the default must not move them."""
    ff = _synthetic_ff()
    ls = {_ym_key(ym): 0.001 + 0.1 * f["mkt_rf"] for ym, f in ff.items()}
    assert fa.regress_on_ff(ls, ff)["alpha_monthly"] == pytest.approx(0.001, abs=1e-6)


# ------------------------------------------------------------------------- plumbing
def test_spec_is_recorded_in_the_result():
    ff = _synthetic_ff()
    series = _funded_long_only(ff)
    assert "self-financing" in fa.regress_on_ff(series, ff)["spec"]
    assert "excess" in fa.regress_on_ff(series, ff, subtract_rf=True)["spec"]


def test_book_alpha_forwards_the_flag():
    ff = _synthetic_ff()
    series = _funded_long_only(ff, true_alpha_monthly=0.0)
    raw = fa.book_alpha(series, "x", ff)
    exc = fa.book_alpha(series, "x", ff, subtract_rf=True)
    assert raw["vs_FF5_plus_MOM"]["subtract_rf"] is False
    assert exc["vs_FF5_plus_MOM"]["subtract_rf"] is True
    assert exc["vs_FF5_plus_MOM"]["alpha_monthly"] < raw["vs_FF5_plus_MOM"]["alpha_monthly"]
    # FF5-only leg must get the same treatment, not just the headline regression
    assert exc["vs_FF5_only"]["subtract_rf"] is True

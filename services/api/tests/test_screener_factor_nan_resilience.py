"""Regression: factor scoring must not silently zero out the universe
when a non-primary input column is NaN universe-wide.

Pre-2026-05-22 production state had:
  * trend_pct = NaN for every row (history-enrich block was skipped)
  * rev_cagr_3y = NaN for every row (SEC-facts block was skipped)

These NaN columns propagated through the linear blends:
    momentum_raw = 0.85·mom_12m + 0.15·trend_pct      → NaN universe-wide
    growth_raw   = rev_cagr_3y                          → NaN universe-wide

`safe_zscore` saw `sd = NaN`, returned all-zeros, and the screener
silently emitted `score_momentum = 0` and `score_growth = 0` for ALL
500 symbols. The bug then propagated into scenario_prior, where the
center-score weights for momentum (0.30) and growth (0.20) — the two
strongest predictors — contributed nothing.

This test reproduces both columns being NaN, runs the in-line blends
the way screener.py does, and verifies that:
  * momentum_raw is NOT all-NaN when trend_pct is all-NaN
    (mom_12m primary signal flows through)
  * growth_raw falls back to eps_cagr_3y when rev_cagr_3y is all-NaN
  * safe_zscore on the resulting non-NaN series produces non-zero
    output (signal preserved end-to-end)
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.engines.screener_modules.math_utils import safe_zscore


def _build_inputs(n: int = 20, trend_all_nan: bool = True,
                  rev_all_nan: bool = True) -> pd.DataFrame:
    """Mimic the screener's row state when SCREENER_SKIP_HISTORY_ENRICH=1
    AND SCREENER_SKIP_SEC_FACTS=1 (production default)."""
    np.random.seed(42)
    return pd.DataFrame({
        "mom_12m": np.random.uniform(-0.5, 1.5, n),
        "trend_pct": [np.nan] * n if trend_all_nan else np.random.uniform(0.3, 0.9, n),
        "rev_cagr_3y": [np.nan] * n if rev_all_nan else np.random.uniform(0.05, 0.30, n),
        "eps_cagr_3y": np.random.uniform(0.05, 0.40, n),
    })


def _compute_momentum_raw(res: pd.DataFrame) -> pd.Series:
    """Reproduce screener.py's blend (post-fix)."""
    return (
        0.85 * pd.to_numeric(res["mom_12m"], errors="coerce")
        + 0.15 * pd.to_numeric(res["trend_pct"], errors="coerce").fillna(0.0)
    )


def _compute_growth_raw(res: pd.DataFrame) -> pd.Series:
    """Reproduce screener.py's blend (post-fix)."""
    rev = pd.to_numeric(res["rev_cagr_3y"], errors="coerce")
    eps = pd.to_numeric(res["eps_cagr_3y"], errors="coerce")
    return rev.fillna(eps)


def test_momentum_raw_handles_universe_wide_nan_trend_pct():
    """The critical regression: when trend_pct is NaN for every row,
    momentum_raw must NOT cascade to NaN — the 0.85·mom_12m term
    should survive."""
    df = _build_inputs(n=30, trend_all_nan=True)
    mr = _compute_momentum_raw(df)
    # No NaNs in the blend output
    assert not mr.isna().any(), \
        "momentum_raw must not be NaN when trend_pct is universe-wide NaN"
    # And the variance should match mom_12m's variance (scaled by 0.85)
    assert mr.std() > 0


def test_score_momentum_non_zero_when_trend_pct_missing():
    """End-to-end: with trend_pct=NaN universe-wide, score_momentum
    (z-score of momentum_raw) must still vary across symbols."""
    df = _build_inputs(n=30, trend_all_nan=True)
    mr = _compute_momentum_raw(df)
    scores = safe_zscore(mr).fillna(0.0)
    # Not all zero
    assert not (scores == 0).all(), \
        "score_momentum collapsed to all-zero — the bug returned"
    # Reasonable spread
    assert scores.std() > 0.1


def test_growth_raw_falls_back_to_eps_cagr_when_rev_cagr_missing():
    """When rev_cagr_3y is NaN universe-wide, growth_raw should fall
    back to eps_cagr_3y so the growth feature isn't lost."""
    df = _build_inputs(n=30, rev_all_nan=True)
    gr = _compute_growth_raw(df)
    assert not gr.isna().any(), \
        "growth_raw must not be NaN when rev_cagr_3y is universe-wide NaN"
    # Should equal the eps_cagr_3y series (the fallback)
    pd.testing.assert_series_equal(
        gr, df["eps_cagr_3y"], check_names=False,
    )


def test_score_growth_non_zero_with_eps_fallback():
    df = _build_inputs(n=30, rev_all_nan=True)
    gr = _compute_growth_raw(df)
    scores = safe_zscore(gr).fillna(0.0)
    assert not (scores == 0).all()
    assert scores.std() > 0.1


def test_momentum_raw_unchanged_when_trend_pct_present():
    """When trend_pct IS present, the fix must NOT alter the blend's
    behavior — the 0.15·trend_pct contribution still applies."""
    df = _build_inputs(n=20, trend_all_nan=False)
    mr_with_trend = _compute_momentum_raw(df)
    # Compare with a control where we manually compute the legacy form
    mr_legacy = (
        0.85 * df["mom_12m"]
        + 0.15 * df["trend_pct"]
    )
    pd.testing.assert_series_equal(
        mr_with_trend, mr_legacy, check_names=False,
    )


def test_growth_raw_uses_rev_when_available_eps_when_not():
    """Mix of rev_cagr_3y present + missing → row-level fallback to eps."""
    df = pd.DataFrame({
        "rev_cagr_3y": [0.10, np.nan, 0.20],
        "eps_cagr_3y": [0.05, 0.30, 0.15],
    })
    gr = _compute_growth_raw(df)
    # Row 0: rev present → 0.10
    # Row 1: rev NaN → fall back to eps 0.30
    # Row 2: rev present → 0.20
    pd.testing.assert_series_equal(
        gr,
        pd.Series([0.10, 0.30, 0.20]),
        check_names=False,
    )


def test_both_trend_and_rev_nan_universe_wide_no_regression():
    """Production scenario: both columns NaN. Both raws must survive
    without NaN poisoning, both z-scores must be non-zero universe-wide."""
    df = _build_inputs(n=50, trend_all_nan=True, rev_all_nan=True)
    mr = _compute_momentum_raw(df)
    gr = _compute_growth_raw(df)
    assert not mr.isna().any()
    assert not gr.isna().any()
    mr_scores = safe_zscore(mr).fillna(0.0)
    gr_scores = safe_zscore(gr).fillna(0.0)
    assert not (mr_scores == 0).all(), "score_momentum bug returned"
    assert not (gr_scores == 0).all(), "score_growth bug returned"

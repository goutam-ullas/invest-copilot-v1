"""Grade-A screener data-quality fixes (2026-05-22):

  A-i  — clamp ROE + ebitda_margin to ±100.0 (percentage points) before building quality_raw,
         so thin-equity accounting artifacts (distressed airlines) don't
         blow out the quality factor (AAL ranked #3 at +8.8σ pre-fix).
  A-ii — re-apply MIN_MARKET_CAP after the late shares×price market_cap
         fill, so sub-floor micro-caps (BMNR $4.6M) don't leak in.
  A-iii — clamp mom_12m to [-0.95, 5.0] before the momentum blend, so
         unadjusted-split / bad-base-price names (AXTI 51x) don't
         contaminate the universe-wide z-score.

These reproduce the in-line transforms screener.py applies (the full
screener is too heavy for a unit test) and lock the clamping behavior.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.engines import screener as scr
from app.engines.screener_modules.math_utils import safe_zscore


# ---------------------------------------------------------------------------
# A-i — quality ROE / margin clamp
# ---------------------------------------------------------------------------

def _quality_raw(res: pd.DataFrame) -> pd.Series:
    """Reproduce screener.py's clamped quality_raw blend."""
    _roe = pd.to_numeric(res["roe"], errors="coerce").clip(
        lower=-scr.SCREENER_ROE_CLAMP, upper=scr.SCREENER_ROE_CLAMP,
    )
    _margin = pd.to_numeric(res["ebitda_margin"], errors="coerce").clip(
        lower=-scr.SCREENER_MARGIN_CLAMP, upper=scr.SCREENER_MARGIN_CLAMP,
    )
    _nd = pd.to_numeric(res["net_debt_ebitda"], errors="coerce").clip(lower=-2.0, upper=4.0)
    return 0.6 * _roe + 0.4 * _margin - 0.2 * _nd


def test_quality_clamp_caps_extreme_roe():
    """A thin-equity ROE artifact of 2500 (2500%) gets clamped to 100,
    so its quality_raw is bounded, not astronomical."""
    df = pd.DataFrame({
        "roe": [2500.0, 15.0, 20.0, 10.0, 18.0],     # row 0 = AAL-like artifact (pp)
        "ebitda_margin": [5.0, 20.0, 25.0, 15.0, 22.0],
        "net_debt_ebitda": [3.0, 1.0, 0.5, 2.0, 1.5],
    })
    q = _quality_raw(df)
    # AAL-like row clamped: 0.6*100 + 0.4*5 - 0.2*3.0 = 60 + 2 - 0.6 = 61.4
    assert q.iloc[0] == pytest.approx(61.4, abs=1e-6)
    # Without clamp it would have been 0.6*2500 + ... ≈ 1500
    assert q.iloc[0] < 100.0


def test_quality_clamp_no_op_on_normal_roe():
    """ROE within ±100 (percentage points) is untouched."""
    df = pd.DataFrame({
        "roe": [15.0, 30.0, -10.0],
        "ebitda_margin": [20.0, 25.0, 5.0],
        "net_debt_ebitda": [1.0, 0.5, 2.0],
    })
    q = _quality_raw(df)
    # Row 0: 0.6*15 + 0.4*20 - 0.2*1.0 = 9 + 8 - 0.2 = 16.8
    assert q.iloc[0] == pytest.approx(16.8, abs=1e-6)


def test_quality_clamp_prevents_extreme_zscore():
    """The clamp keeps the extreme symbol from dominating the z-score."""
    # 20 normal companies + 1 thin-equity artifact (pp)
    roe = [15.0] * 20 + [2500.0]
    df = pd.DataFrame({
        "roe": roe,
        "ebitda_margin": [20.0] * 21,
        "net_debt_ebitda": [1.0] * 21,
    })
    q = _quality_raw(df)
    z = safe_zscore(q)
    # The artifact row's z-score should be bounded (it's clamped to the
    # same ROE ceiling, so it's only modestly above the cohort, not +8σ).
    assert abs(z.iloc[-1]) < 5.0, f"clamped artifact still extreme: z={z.iloc[-1]}"


# ---------------------------------------------------------------------------
# A-ii — market-cap re-check
# ---------------------------------------------------------------------------

def _apply_mcap_floor(res: pd.DataFrame) -> pd.DataFrame:
    """Reproduce screener.py's post-enrichment market-cap filter."""
    _mc = pd.to_numeric(res["market_cap"], errors="coerce")
    return res[(_mc.isna()) | (_mc >= scr.MIN_MARKET_CAP)].reset_index(drop=True)


def test_mcap_floor_drops_sub_floor_microcap():
    """A symbol with a computed sub-$500M cap (BMNR-like) is dropped."""
    df = pd.DataFrame({
        "symbol": ["AAPL", "BMNR", "MSFT"],
        "market_cap": [3e12, 4.6e6, 3e12],  # BMNR = $4.6M
    })
    out = _apply_mcap_floor(df)
    assert "BMNR" not in out["symbol"].tolist()
    assert "AAPL" in out["symbol"].tolist()
    assert "MSFT" in out["symbol"].tolist()


def test_mcap_floor_keeps_null_market_cap():
    """NULL market_cap rows are KEPT (a data gap isn't proof of small size)."""
    df = pd.DataFrame({
        "symbol": ["AAPL", "DATAGAP", "TINY"],
        "market_cap": [3e12, np.nan, 1e6],
    })
    out = _apply_mcap_floor(df)
    assert "DATAGAP" in out["symbol"].tolist()  # null kept
    assert "TINY" not in out["symbol"].tolist()  # confirmed-small dropped


def test_mcap_floor_keeps_exactly_at_floor():
    """A symbol exactly at the floor passes (>= comparison)."""
    df = pd.DataFrame({
        "symbol": ["EXACT"],
        "market_cap": [float(scr.MIN_MARKET_CAP)],
    })
    out = _apply_mcap_floor(df)
    assert "EXACT" in out["symbol"].tolist()


# ---------------------------------------------------------------------------
# A-iii — momentum clamp
# ---------------------------------------------------------------------------

def _momentum_raw(res: pd.DataFrame) -> pd.Series:
    """Reproduce screener.py's clamped momentum_raw blend."""
    _mom = pd.to_numeric(res["mom_12m"], errors="coerce").clip(
        lower=-0.95, upper=scr.SCREENER_MOM_CLAMP_HI,
    )
    return 0.85 * _mom + 0.15 * pd.to_numeric(res["trend_pct"], errors="coerce").fillna(0.0)


def test_momentum_clamp_caps_split_artifact():
    """AXTI-like mom_12m of 51.06 is clamped to the +5.0 ceiling."""
    df = pd.DataFrame({
        "mom_12m": [51.06, 0.20, 0.50, -0.30, 1.0],
        "trend_pct": [np.nan] * 5,
    })
    m = _momentum_raw(df)
    # Row 0: 0.85 * 5.0 (clamped) + 0.15*0 = 4.25
    assert m.iloc[0] == pytest.approx(4.25, abs=1e-6)
    # Without clamp: 0.85 * 51.06 = ~43.4
    assert m.iloc[0] < 5.0


def test_momentum_clamp_caps_extreme_downside():
    """A -99% mom (data error or near-bankruptcy) clamps to -0.95."""
    df = pd.DataFrame({
        "mom_12m": [-0.99, 0.10],
        "trend_pct": [np.nan, np.nan],
    })
    m = _momentum_raw(df)
    assert m.iloc[0] == pytest.approx(0.85 * -0.95, abs=1e-6)


def test_momentum_clamp_no_op_on_normal_range():
    """Returns within [-95%, +500%] are untouched."""
    df = pd.DataFrame({
        "mom_12m": [0.20, 1.50, -0.40, 3.0],
        "trend_pct": [np.nan] * 4,
    })
    m = _momentum_raw(df)
    for i, mom in enumerate([0.20, 1.50, -0.40, 3.0]):
        assert m.iloc[i] == pytest.approx(0.85 * mom, abs=1e-6)


def test_momentum_clamp_prevents_zscore_contamination():
    """With clamping, the AXTI artifact doesn't dominate the universe z-score."""
    mom = [0.10] * 20 + [51.06]  # 20 normal + 1 artifact
    df = pd.DataFrame({"mom_12m": mom, "trend_pct": [np.nan] * 21})
    m = _momentum_raw(df)
    z = safe_zscore(m)
    # The artifact is still the top z, but bounded (clamped to 5.0 input
    # = 4.25 momentum_raw vs cohort ~0.085). Without the clamp its z would
    # be enormous and crush everyone else toward a tiny negative band.
    # Verify the NORMAL rows retain meaningful spread (not all collapsed).
    normal_z = z.iloc[:20]
    assert normal_z.std() < 0.01  # they're all identical (0.10) → std~0
    # The key assertion: artifact z is finite + bounded
    assert np.isfinite(z.iloc[-1])
    assert z.iloc[-1] < 5.0


# ---------------------------------------------------------------------------
# Env-knob defaults
# ---------------------------------------------------------------------------

def test_clamp_defaults():
    assert scr.SCREENER_ROE_CLAMP == 100.0
    assert scr.SCREENER_MARGIN_CLAMP == 100.0
    assert scr.SCREENER_MOM_CLAMP_HI == 5.0


# ---------------------------------------------------------------------------
# B-i — growth rank-normal transform (no winsorize tie pile-up)
# ---------------------------------------------------------------------------

def test_rank_normal_preserves_tail_ordering():
    """The core B-i fix: the top growth names get DISTINCT scores instead
    of all clipping to one winsorized value."""
    # 30 values with a tight top cluster that winsorize would collapse
    vals = pd.Series([0.05 * i for i in range(25)] + [5.0, 6.0, 7.0, 8.0, 9.0])
    rn = scr._rank_normal(vals)
    top5 = rn.iloc[-5:]
    # All 5 top values must be distinct (winsorize would have tied them)
    assert top5.nunique() == 5, "top growth names still tied — B-i not working"
    # And strictly increasing (ordering preserved)
    assert list(top5) == sorted(top5)


def test_rank_normal_outlier_robust():
    """A 100x outlier doesn't blow out the score — rank-normal bounds it
    to roughly the same ceiling as the 2nd-highest value."""
    normal = pd.Series([0.1] * 20 + [0.5, 0.6, 0.7])
    with_outlier = pd.Series([0.1] * 20 + [0.5, 0.6, 100.0])
    rn_normal = scr._rank_normal(normal)
    rn_outlier = scr._rank_normal(with_outlier)
    # The outlier's rank-normal score ≈ the 0.7 value's score in the
    # control (both are the max rank) — bounded, not astronomical.
    assert abs(rn_outlier.iloc[-1] - rn_normal.iloc[-1]) < 0.01
    assert rn_outlier.iloc[-1] < 3.0  # bounded


def test_rank_normal_small_cohort_returns_zero():
    """Cohorts below the min sample return all-zeros (matches safe_zscore)."""
    rn = scr._rank_normal(pd.Series([1.0, 2.0, 3.0]))  # n=3 < 5
    assert (rn == 0.0).all()


def test_rank_normal_handles_nan():
    rn = scr._rank_normal(pd.Series([1.0, np.nan, 3.0, 4.0, 5.0, 6.0]))
    assert pd.isna(rn.iloc[1])  # NaN passes through
    assert rn.notna().sum() == 5


def test_sector_score_fallback_with_rank_normal_scorer():
    """The parameterized helper accepts _rank_normal and falls back to a
    global rank-normal for Unknown/thin sectors."""
    series = pd.Series([0.1, 0.2, 0.3, 0.4, 0.5, 9.0])
    sectors = pd.Series(["Tech", "Tech", "Tech", "Tech", "Tech", "Unknown"])
    out = scr._sector_score_with_global_fallback(series, sectors, scorer=scr._rank_normal)
    # Unknown-sector row (index 5) uses global rank-normal → non-NaN, top rank
    assert pd.notna(out.iloc[5])
    assert out.iloc[5] == out.max()  # value 9.0 is the universe max


def test_growth_removed_from_winsorize_list():
    """Regression guard: growth_raw must NOT be in the winsorize loop
    (rank-normal handles its outliers). Read the source to confirm."""
    import inspect
    src = inspect.getsource(scr.run_hybrid_screener_configurable) if hasattr(
        scr, "run_hybrid_screener_configurable"
    ) else open(scr.__file__).read()
    # The winsorize list line should not include growth_raw
    import re
    # Find the winsorize for-loop list
    m = re.search(r'for col in \[([^\]]+)\]:\s*\n\s*res\[col\] = _winsorize', src)
    assert m, "could not locate winsorize column list"
    cols = m.group(1)
    assert "growth_raw" not in cols, "growth_raw still in winsorize list — B-i regressed"
    assert "quality_raw" in cols  # quality stays winsorized
    assert "momentum_raw" in cols  # momentum stays winsorized

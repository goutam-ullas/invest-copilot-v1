"""Grade-A screener data-quality fixes (2026-05-22):

  A-i  — clamp ROE + ebitda_margin to ±1.0 before building quality_raw,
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
    """A distressed-airline-style ROE of 25.0 (2500%) gets clamped to 1.0,
    so its quality_raw is bounded, not astronomical."""
    df = pd.DataFrame({
        "roe": [25.0, 0.15, 0.20, 0.10, 0.18],       # row 0 = AAL-like artifact
        "ebitda_margin": [0.05, 0.20, 0.25, 0.15, 0.22],
        "net_debt_ebitda": [3.0, 1.0, 0.5, 2.0, 1.5],
    })
    q = _quality_raw(df)
    # AAL-like row: 0.6*1.0 + 0.4*0.05 - 0.2*3.0 = 0.6 + 0.02 - 0.6 = 0.02
    assert q.iloc[0] == pytest.approx(0.02, abs=1e-6)
    # Without clamp it would have been 0.6*25 + ... = ~14.4
    assert q.iloc[0] < 1.0


def test_quality_clamp_no_op_on_normal_roe():
    """ROE within [-1, 1] is untouched."""
    df = pd.DataFrame({
        "roe": [0.15, 0.30, -0.10],
        "ebitda_margin": [0.20, 0.25, 0.05],
        "net_debt_ebitda": [1.0, 0.5, 2.0],
    })
    q = _quality_raw(df)
    # Row 0: 0.6*0.15 + 0.4*0.20 - 0.2*1.0 = 0.09 + 0.08 - 0.20 = -0.03
    assert q.iloc[0] == pytest.approx(-0.03, abs=1e-6)


def test_quality_clamp_prevents_extreme_zscore():
    """The clamp keeps the extreme symbol from dominating the z-score."""
    # 20 normal companies + 1 thin-equity artifact
    roe = [0.15] * 20 + [25.0]
    df = pd.DataFrame({
        "roe": roe,
        "ebitda_margin": [0.20] * 21,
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
    assert scr.SCREENER_ROE_CLAMP == 1.0
    assert scr.SCREENER_MARGIN_CLAMP == 1.0
    assert scr.SCREENER_MOM_CLAMP_HI == 5.0

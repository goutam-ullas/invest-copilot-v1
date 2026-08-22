"""Indicator primitives. Everything is computed on the *underlying index*, not on
the leveraged fund, so signals are not polluted by the 3x daily-reset path.

All series are strictly causal: value at t uses only data at or before t.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def sma(px: pd.Series, n: int) -> pd.Series:
    return px.rolling(n, min_periods=n).mean()


def ema(px: pd.Series, n: int) -> pd.Series:
    return px.ewm(span=n, adjust=False, min_periods=n).mean()


def roc(px: pd.Series, n: int) -> pd.Series:
    """Rate of change: simple n-day percentage return."""
    return px.pct_change(n)


def velocity(px: pd.Series, n: int = 21) -> pd.Series:
    """First derivative: per-day slope of smoothed log price, annualised.

    Smoothing first is what separates velocity from a raw 1-day return -- it is
    the *trend speed*, not today's noise.
    """
    logp = np.log(px)
    smooth = logp.ewm(span=n, adjust=False, min_periods=n).mean()
    return smooth.diff() * TRADING_DAYS


def acceleration(px: pd.Series, n: int = 21, k: int = 10) -> pd.Series:
    """Second derivative: change in velocity over k days, annualised per year.

    Positive = trend is still building; negative = trend is decaying even if
    velocity is still positive. This is the early-warning term.
    """
    v = velocity(px, n)
    return v.diff(k) * (TRADING_DAYS / k)


def zscore(px: pd.Series, n: int = 20) -> pd.Series:
    """Distance from the n-day mean in n-day standard deviations."""
    m = px.rolling(n, min_periods=n).mean()
    s = px.rolling(n, min_periods=n).std()
    return (px - m) / s.replace(0.0, np.nan)


def realized_vol(ret: pd.Series, n: int = 20) -> pd.Series:
    """Annualised realised volatility of a return series."""
    return ret.rolling(n, min_periods=n).std() * np.sqrt(TRADING_DAYS)


def build_features(px: pd.Series, r_idx: pd.Series, r_tqqq: pd.Series) -> pd.DataFrame:
    f = pd.DataFrame(index=px.index)
    for n in (20, 50, 100, 200):
        f[f"sma{n}"] = sma(px, n)
    for n in (3, 5, 10, 21, 63, 126, 252):
        f[f"roc{n}"] = roc(px, n)
    f["vel21"] = velocity(px, 21)
    f["vel63"] = velocity(px, 63)
    f["acc21"] = acceleration(px, 21, 10)
    f["acc63"] = acceleration(px, 63, 21)
    f["z20"] = zscore(px, 20)
    f["z10"] = zscore(px, 10)
    f["vol20_idx"] = realized_vol(r_idx, 20)
    f["vol20_letf"] = realized_vol(r_tqqq, 20)
    f["px"] = px
    return f

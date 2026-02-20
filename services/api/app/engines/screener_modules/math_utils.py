from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd


def to_float(x: Any) -> Optional[float]:
    try:
        if x is None:
            return None
        v = float(x)
        if not np.isfinite(v):
            return None
        return v
    except Exception:
        return None


def safe_div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None:
        return None
    if b == 0:
        return None
    return a / b


def safe_zscore(s: pd.Series) -> pd.Series:
    """Z-score with safe fallback. Missing values remain NaN."""
    s = pd.to_numeric(s, errors="coerce")
    if s.size < 5:
        return pd.Series(np.zeros(len(s)), index=s.index)
    mu = s.mean(skipna=True)
    sd = s.std(skipna=True)
    if sd is None or sd == 0 or not np.isfinite(sd):
        return pd.Series(np.zeros(len(s)), index=s.index)
    return (s - mu) / sd


def winsorize(s: pd.Series, p_lo: float, p_hi: float) -> pd.Series:
    s2 = pd.to_numeric(s, errors="coerce")
    if s2.dropna().empty:
        return s2
    lo = s2.quantile(p_lo)
    hi = s2.quantile(p_hi)
    return s2.clip(lower=lo, upper=hi)


def risk_band(vol_1y: Any) -> str:
    v = to_float(vol_1y)
    if v is None:
        return "unknown"
    if v < 0.25:
        return "low"
    if v < 0.45:
        return "medium"
    return "high"

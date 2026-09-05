"""Pure basis and fixed-DV01 risk helpers for MF-Direct recovery."""

from __future__ import annotations

import math

import pandas as pd


def negative_yield_price_proxy(yield_percent: pd.Series, *, duration: float) -> pd.Series:
    values = yield_percent.astype(float).dropna()
    if len(values) < 2 or duration <= 0 or not math.isfinite(duration):
        raise ValueError("yield history and duration are invalid")
    returns = -duration * values.diff() / 100.0
    if (returns.dropna() <= -1.0).any():
        raise ValueError("yield proxy produced an invalid return")
    index = (1.0 + returns.fillna(0.0)).cumprod() * 100.0
    return index


def annual_risk_from_fixed_dv01(
    yield_percent: pd.Series,
    *,
    dv01_usd: float,
    usd_per_eur: float,
) -> float:
    values = yield_percent.astype(float).dropna()
    if len(values) < 3 or dv01_usd <= 0 or usd_per_eur <= 0:
        raise ValueError("fixed-DV01 inputs are invalid")
    daily_change_bps = values.diff().dropna() * 100.0
    return float(daily_change_bps.std(ddof=1) * math.sqrt(252.0) * dv01_usd / usd_per_eur)


def sign_agreement(left: pd.Series, right: pd.Series) -> float:
    aligned = pd.concat([left, right], axis=1).dropna()
    if aligned.empty:
        raise ValueError("series do not overlap")
    def sign(value: float) -> int:
        return 1 if value > 0 else -1 if value < 0 else 0

    return float((aligned.iloc[:, 0].map(sign) == aligned.iloc[:, 1].map(sign)).mean())

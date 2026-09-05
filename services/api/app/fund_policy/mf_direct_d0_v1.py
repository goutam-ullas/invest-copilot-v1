"""Pure discovery-grade direct managed-futures trend calculations."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd


HORIZONS = (63, 126, 252)
TARGET_VOLATILITY = 0.10
GROSS_NOTIONAL_CAP = 4.0


def _validate(prices: pd.DataFrame, classes: Mapping[str, Sequence[str]]) -> None:
    members = [symbol for values in classes.values() for symbol in values]
    if len(classes) != 4 or len(members) != len(set(members)) or set(members) != set(prices.columns):
        raise ValueError("classes must partition the price columns into four groups")
    if prices.empty or not prices.index.is_monotonic_increasing or prices.index.has_duplicates:
        raise ValueError("prices must have a nonempty unique sorted index")


def build_strategy(
    prices: pd.DataFrame,
    classes: Mapping[str, Sequence[str]],
    *,
    one_way_cost_bps: float,
) -> dict[str, object]:
    _validate(prices, classes)
    if one_way_cost_bps < 0:
        raise ValueError("cost cannot be negative")
    numeric = prices.astype(float)
    originally_valid = numeric.gt(0) & np.isfinite(numeric)
    clean = numeric.where(originally_valid).ffill(limit=3)
    returns = clean.pct_change(fill_method=None)
    returns = returns.where(originally_valid & originally_valid.shift(1, fill_value=False))

    direction = sum(
        np.sign(clean.shift(1).div(clean.shift(1 + horizon)) - 1.0)
        for horizon in HORIZONS
    ) / len(HORIZONS)
    volatility = returns.shift(1).rolling(60, min_periods=45).std(ddof=1) * math.sqrt(252.0)
    volatility = volatility.clip(lower=0.05, upper=1.0)

    raw_weights = pd.DataFrame(0.0, index=clean.index, columns=clean.columns)
    for members in classes.values():
        active = direction[list(members)].notna() & volatility[list(members)].notna()
        count = active.sum(axis=1).replace(0, np.nan)
        raw_weights[list(members)] = (
            0.25 * direction[list(members)].div(volatility[list(members)]).div(count, axis=0)
        ).where(active, 0.0)

    raw_active = raw_weights.abs().sum(axis=1).gt(0)
    raw_return = (raw_weights * returns.fillna(0.0)).sum(axis=1).where(raw_active)
    forecast_volatility = raw_return.shift(1).rolling(60, min_periods=45).std(ddof=1) * math.sqrt(252.0)
    forecast_valid = forecast_volatility.gt(0) & np.isfinite(forecast_volatility)
    scale = (TARGET_VOLATILITY / forecast_volatility.where(forecast_valid)).clip(lower=0.25, upper=3.0).fillna(0.0)
    weights = raw_weights.mul(scale, axis=0)
    gross = weights.abs().sum(axis=1)
    cap_scale = (GROSS_NOTIONAL_CAP / gross.replace(0, np.nan)).clip(upper=1.0).fillna(1.0)
    weights = weights.mul(cap_scale, axis=0)
    gross = weights.abs().sum(axis=1)

    turnover = 0.5 * weights.sub(weights.shift(1).fillna(0.0)).abs().sum(axis=1)
    gross_return = (weights * returns.fillna(0.0)).sum(axis=1)
    cost = turnover * one_way_cost_bps / 10_000.0
    net_return = gross_return - cost
    eligible = gross.gt(1e-12)
    return {
        "net_returns": net_return.where(eligible).dropna(),
        "gross_returns": gross_return.where(eligible).dropna(),
        "turnover": turnover.where(eligible).dropna(),
        "costs": cost.where(eligible).dropna(),
        "gross_notional": gross.where(eligible).dropna(),
        "weights": weights.loc[eligible],
        "invalid_price_counts": {symbol: int((~originally_valid[symbol]).sum()) for symbol in prices.columns},
    }


def performance(returns: pd.Series, *, periods_per_year: int = 252) -> dict[str, float | int]:
    values = returns.dropna().astype(float)
    if values.empty or (values <= -1).any() or not np.isfinite(values).all():
        raise ValueError("returns are invalid")
    wealth = (1.0 + values).cumprod()
    drawdown = wealth / wealth.cummax() - 1.0
    years = len(values) / periods_per_year
    volatility = float(values.std(ddof=1) * math.sqrt(periods_per_year)) if len(values) > 1 else 0.0
    return {
        "observations": len(values),
        "cagr": float(wealth.iloc[-1] ** (1.0 / years) - 1.0),
        "annualized_volatility": volatility,
        "sharpe": float(values.mean() / values.std(ddof=1) * math.sqrt(periods_per_year)) if volatility else 0.0,
        "maximum_drawdown": float(drawdown.min()),
    }


def compound_monthly(returns: pd.Series) -> pd.Series:
    return (1.0 + returns).resample("ME").prod() - 1.0

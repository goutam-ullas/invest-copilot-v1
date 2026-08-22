"""Pure return measurement for the timing-valid EOD long/cash successor."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import pandas as pd


TRADING_DAYS = 252


def execute_long_cash(
    signal: pd.Series,
    risky_return: pd.Series,
    cash_return: pd.Series,
    *,
    cost_bps: float,
) -> pd.DataFrame:
    common = signal.index.intersection(risky_return.index).intersection(cash_return.index)
    formed = signal.reindex(common).fillna(0.0).clip(0.0, 1.0)
    position = formed.shift(1).fillna(0.0)
    turnover = position.diff().abs().fillna(position.abs())
    gross = position * risky_return.reindex(common) + (1.0 - position) * cash_return.reindex(common)
    cost = turnover * cost_bps / 10_000.0
    return pd.DataFrame({
        "formed_signal": formed,
        "position": position,
        "turnover": turnover,
        "gross_return": gross,
        "cost": cost,
        "return": gross - cost,
    }, index=common)


def metrics(returns: pd.Series, cash_return: pd.Series) -> dict[str, float]:
    values = returns.dropna()
    if len(values) < TRADING_DAYS:
        raise ValueError("at least one year of daily observations required")
    cash = cash_return.reindex(values.index).fillna(0.0)
    wealth = (1.0 + values).cumprod()
    years = (values.index[-1] - values.index[0]).days / 365.25
    cagr = float(wealth.iloc[-1] ** (1.0 / years) - 1.0)
    volatility = float(values.std() * math.sqrt(TRADING_DAYS))
    sharpe = float((values - cash).mean() / values.std() * math.sqrt(TRADING_DAYS)) if volatility else 0.0
    drawdown = wealth / wealth.cummax() - 1.0
    return {
        "cagr": cagr,
        "annualized_volatility": volatility,
        "cash_excess_sharpe": sharpe,
        "maximum_drawdown": float(drawdown.min()),
    }


def split_metrics(returns: pd.Series, cash_return: pd.Series) -> list[dict[str, float | str]]:
    midpoint = len(returns) // 2
    output = []
    for label, values in (("first_half", returns.iloc[:midpoint]), ("second_half", returns.iloc[midpoint:])):
        output.append({"period": label, **metrics(values, cash_return)})
    return output


def gate(
    candidate: dict[str, float],
    benchmark: dict[str, float],
    splits: Sequence[dict[str, float | str]],
    high_cost_candidate: dict[str, float],
) -> dict[str, bool | str]:
    checks = {
        "positive_full_sample_excess_cagr": candidate["cagr"] > benchmark["cagr"],
        "higher_full_sample_sharpe": candidate["cash_excess_sharpe"] > benchmark["cash_excess_sharpe"],
        "shallower_full_sample_drawdown": candidate["maximum_drawdown"] > benchmark["maximum_drawdown"],
        "positive_cagr_both_halves": all(float(row["cagr"]) > 0 for row in splits),
        "survives_50bp_one_way_cost": high_cost_candidate["cagr"] > 0,
    }
    return {"status": "PASS_DIAGNOSTIC" if all(checks.values()) else "FAIL_DIAGNOSTIC", **checks}

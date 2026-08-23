"""Pure measurement helpers for the size-controlled US QV frontier-shift test."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from datetime import date, timedelta

import numpy as np


PERIODS_PER_YEAR = 4


def previous_value(series: Mapping[str, float], when: date) -> tuple[str, float]:
    keys = sorted(series)
    index = bisect_right(keys, when.isoformat()) - 1
    if index < 0:
        raise ValueError(f"no observation on or before {when}")
    key = keys[index]
    return key, float(series[key])


def next_value(series: Mapping[str, float], when: date) -> tuple[str, float]:
    keys = sorted(series)
    index = bisect_left(keys, when.isoformat())
    if index >= len(keys):
        raise ValueError(f"no observation on or after {when}")
    key = keys[index]
    return key, float(series[key])


def usd_return_to_eur(usd_return: float, usd_per_eur_entry: float, usd_per_eur_exit: float) -> float:
    if usd_return <= -1 or usd_per_eur_entry <= 0 or usd_per_eur_exit <= 0:
        raise ValueError("invalid return or FX level")
    return (1.0 + usd_return) * usd_per_eur_entry / usd_per_eur_exit - 1.0


def net_arm_return(
    gross_return: float,
    turnover: float,
    *,
    one_way_cost_bps: float = 30.0,
    annual_fee_bps: float = 0.0,
) -> float:
    return gross_return - turnover * one_way_cost_bps / 10_000.0 - annual_fee_bps / 10_000.0 / PERIODS_PER_YEAR


def compound(values: Sequence[float]) -> float:
    wealth = 1.0
    for value in values:
        if not math.isfinite(value) or value <= -1:
            raise ValueError("invalid periodic return")
        wealth *= 1.0 + value
    return wealth - 1.0


def metrics(returns: Sequence[float], cash_returns: Sequence[float]) -> dict[str, float]:
    values = np.asarray(returns, dtype=float)
    cash = np.asarray(cash_returns, dtype=float)
    if values.ndim != 1 or len(values) < 8 or values.shape != cash.shape:
        raise ValueError("equal return and cash paths with at least eight observations required")
    if np.any(values <= -1) or not np.all(np.isfinite(values)) or not np.all(np.isfinite(cash)):
        raise ValueError("invalid return path")
    wealth = np.cumprod(1.0 + values)
    years = len(values) / PERIODS_PER_YEAR
    cagr = float(wealth[-1] ** (1.0 / years) - 1.0)
    volatility = float(np.std(values, ddof=1) * math.sqrt(PERIODS_PER_YEAR))
    excess = values - cash
    sharpe = float(np.mean(excess) / np.std(values, ddof=1) * math.sqrt(PERIODS_PER_YEAR)) if volatility else 0.0
    peaks = np.maximum.accumulate(np.concatenate(([1.0], wealth)))
    drawdown = wealth / peaks[1:] - 1.0
    return {
        "cagr": cagr,
        "annualized_volatility": volatility,
        "cash_excess_sharpe": sharpe,
        "maximum_drawdown": float(np.min(drawdown)),
    }


def risk_match_to_base(
    candidate: Sequence[float],
    cash: Sequence[float],
    target_volatility: float,
    tolerance: float = 0.0025,
) -> tuple[list[float] | None, dict[str, float | str]]:
    candidate_values = np.asarray(candidate, dtype=float)
    cash_values = np.asarray(cash, dtype=float)
    candidate_volatility = float(np.std(candidate_values, ddof=1) * math.sqrt(PERIODS_PER_YEAR))
    if abs(candidate_volatility - target_volatility) <= tolerance:
        return candidate_values.tolist(), {
            "status": "FEASIBLE_WITHIN_TOLERANCE",
            "scale": 1.0,
            "achieved_volatility": candidate_volatility,
            "target_volatility": target_volatility,
            "tolerance": tolerance,
        }
    excess = candidate_values - cash_values
    excess_volatility = float(np.std(excess, ddof=1) * math.sqrt(PERIODS_PER_YEAR))
    if excess_volatility <= 0:
        return None, {"status": "INFEASIBLE_ZERO_EXCESS_VOLATILITY"}
    scale = target_volatility / excess_volatility
    if scale > 1.0 + 1e-12:
        return None, {"status": "INFEASIBLE_UNLEVERED", "required_scale": scale}
    matched = cash_values + scale * excess
    achieved = float(np.std(matched, ddof=1) * math.sqrt(PERIODS_PER_YEAR))
    if abs(achieved - target_volatility) > tolerance:
        return None, {
            "status": "INFEASIBLE_MATCH_TOLERANCE",
            "scale": scale,
            "achieved_volatility": achieved,
            "target_volatility": target_volatility,
            "tolerance": tolerance,
        }
    return matched.tolist(), {
        "status": "FEASIBLE",
        "scale": scale,
        "achieved_volatility": achieved,
        "target_volatility": target_volatility,
        "tolerance": tolerance,
    }


def portfolio_fx_dates(anchor_text: str, fx: Mapping[str, float]) -> dict[str, float | str]:
    """Use one portfolio-level US-session convention for each quarterly QV arm."""

    anchor = date.fromisoformat(anchor_text)
    entry_date, entry = next_value(fx, anchor + timedelta(days=1))
    exit_date, exit_value = previous_value(fx, date.fromisoformat(entry_date) + timedelta(days=90))
    return {
        "entry_date": entry_date,
        "exit_date": exit_date,
        "usd_per_eur_entry": entry,
        "usd_per_eur_exit": exit_value,
    }

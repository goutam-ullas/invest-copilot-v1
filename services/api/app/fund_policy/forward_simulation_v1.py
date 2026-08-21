"""Pure helpers for the unconditional F8 forward simulation."""

from __future__ import annotations

import math
from typing import Sequence


def annual_to_monthly_log(annual_return: float) -> float:
    annual_return = float(annual_return)
    if not math.isfinite(annual_return) or annual_return <= -1:
        raise ValueError("annual return is invalid")
    return math.log1p(annual_return) / 12


def portfolio_return(sleeve_returns: Sequence[float], weights: Sequence[float]) -> float:
    if len(sleeve_returns) != len(weights) or not sleeve_returns:
        raise ValueError("return and weight vectors differ")
    if not math.isclose(math.fsum(weights), 1.0, rel_tol=0, abs_tol=1e-12):
        raise ValueError("weights must sum to one")
    result = math.fsum(float(value) * float(weight) for value, weight in zip(sleeve_returns, weights, strict=True))
    if not math.isfinite(result) or result <= -1:
        raise ValueError("portfolio return is invalid")
    return result


def path_statistics(monthly_returns: Sequence[float], annual_inflation: float) -> dict[str, float]:
    if not monthly_returns:
        raise ValueError("path is empty")
    wealth = 1.0
    peak = 1.0
    maximum_drawdown = 0.0
    for value in monthly_returns:
        value = float(value)
        if not math.isfinite(value) or value <= -1:
            raise ValueError("path return is invalid")
        wealth *= 1 + value
        peak = max(peak, wealth)
        maximum_drawdown = min(maximum_drawdown, wealth / peak - 1)
    years = len(monthly_returns) / 12
    nominal_cagr = wealth ** (1 / years) - 1
    real_cagr = (1 + nominal_cagr) / (1 + float(annual_inflation)) - 1
    return {"nominal_cagr": nominal_cagr, "real_cagr": real_cagr, "maximum_drawdown": maximum_drawdown}


__all__ = ("annual_to_monthly_log", "path_statistics", "portfolio_return")

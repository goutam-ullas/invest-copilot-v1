"""Pure calculations for the bounded managed-futures mechanism falsification."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from statistics import mean, stdev


DOSES = (0.05, 0.10, 0.15, 0.20)
POINTS = ("R10", "R12", "R14")


def performance_metrics(returns: Sequence[float], cash: Sequence[float]) -> dict[str, float | int]:
    if not returns or len(returns) != len(cash):
        raise ValueError("returns and cash must be nonempty and aligned")
    if any(not math.isfinite(value) or value <= -1 for value in returns):
        raise ValueError("returns must be finite and greater than -100%")
    wealth = peak = 1.0
    maximum_drawdown = 0.0
    for value in returns:
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        maximum_drawdown = min(maximum_drawdown, wealth / peak - 1.0)
    years = len(returns) / 12.0
    volatility = stdev(returns) * math.sqrt(12.0) if len(returns) > 1 else 0.0
    annual_excess = mean(value - risk_free for value, risk_free in zip(returns, cash, strict=True)) * 12.0
    return {
        "observations": len(returns),
        "cagr": wealth ** (1.0 / years) - 1.0,
        "annualized_volatility": volatility,
        "cash_excess_sharpe": annual_excess / volatility if volatility else 0.0,
        "maximum_drawdown": maximum_drawdown,
    }


def funded_trend_return(
    *, excess_return: float, cash_return: float, annual_fee: float, signal_multiplier: float = 1.0
) -> float:
    if annual_fee < 0 or signal_multiplier < 0:
        raise ValueError("fee and signal multiplier must be nonnegative")
    return cash_return + signal_multiplier * excess_return - annual_fee / 12.0


def blend(base: Sequence[float], managed_futures: Sequence[float], dose: float) -> list[float]:
    if len(base) != len(managed_futures) or not 0 <= dose <= 1:
        raise ValueError("series must align and dose must be in [0, 1]")
    return [(1.0 - dose) * left + dose * right for left, right in zip(base, managed_futures, strict=True)]


def evaluate(
    *,
    base_returns: Mapping[str, Sequence[float]],
    cash_returns: Sequence[float],
    trend_excess_returns: Sequence[float],
    annual_fee: float,
    signal_multiplier: float = 1.0,
) -> dict[str, object]:
    if set(base_returns) != set(POINTS):
        raise ValueError("base returns must contain exactly R10, R12 and R14")
    if len(cash_returns) != len(trend_excess_returns):
        raise ValueError("trend and cash series differ")
    trend = [
        funded_trend_return(
            excess_return=value,
            cash_return=cash,
            annual_fee=annual_fee,
            signal_multiplier=signal_multiplier,
        )
        for value, cash in zip(trend_excess_returns, cash_returns, strict=True)
    ]
    points: dict[str, object] = {}
    for point in POINTS:
        base = list(base_returns[point])
        if len(base) != len(cash_returns):
            raise ValueError("base and trend series differ")
        baseline = performance_metrics(base, cash_returns)
        doses: dict[str, object] = {}
        for dose in DOSES:
            metrics = performance_metrics(blend(base, trend, dose), cash_returns)
            metrics["delta_cagr"] = float(metrics["cagr"]) - float(baseline["cagr"])
            metrics["delta_volatility"] = float(metrics["annualized_volatility"]) - float(baseline["annualized_volatility"])
            metrics["delta_cash_excess_sharpe"] = float(metrics["cash_excess_sharpe"]) - float(baseline["cash_excess_sharpe"])
            metrics["delta_maximum_drawdown"] = float(metrics["maximum_drawdown"]) - float(baseline["maximum_drawdown"])
            doses[f"{int(dose * 100)}pct"] = metrics
        points[point] = {"baseline": baseline, "doses": doses}
    return {
        "annual_fee": annual_fee,
        "signal_multiplier": signal_multiplier,
        "managed_futures": performance_metrics(trend, cash_returns),
        "points": points,
    }


def supportive(result: Mapping[str, object]) -> bool:
    """Frozen screen: broad 10% utility without material drawdown impairment."""
    points = result["points"]
    assert isinstance(points, Mapping)
    for point in POINTS:
        point_result = points[point]
        assert isinstance(point_result, Mapping)
        dose = point_result["doses"]["10pct"]
        if dose["delta_cash_excess_sharpe"] <= 0 or dose["delta_maximum_drawdown"] < -0.02:
            return False
    return True

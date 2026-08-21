"""Frozen Program A v2 starting-condition translator and portfolio recurrence."""

from __future__ import annotations

import math
from typing import Mapping, Sequence

import numpy as np


SLEEVES = ("global_equity", "nominal_bonds", "inflation_linked_bonds", "gold", "broad_commodities", "cash")
COST_BPS = np.asarray((14.0, 14.0, 15.0, 14.0, 22.5, 12.0))
UNCERTAINTY = np.asarray((0.030, 0.015, 0.015, 0.040, 0.040, 0.005))


def outcome_column(sleeve: str) -> str:
    if sleeve not in SLEEVES:
        raise ValueError(f"unknown sleeve: {sleeve}")
    panel_name = "nominal_government_bonds" if sleeve == "nominal_bonds" else sleeve
    return f"return_{panel_name}"


def anchor_weights(source_order: Sequence[str], weights: Sequence[float]) -> np.ndarray:
    if len(source_order) != len(weights) or set(source_order) != set(SLEEVES):
        raise ValueError("frontier composition does not match the six canonical sleeves")
    mapping = dict(zip(source_order, weights, strict=True))
    result = np.asarray([mapping[sleeve] for sleeve in SLEEVES], dtype=float)
    if np.any(result < 0) or not math.isclose(float(result.sum()), 1.0, abs_tol=1e-12):
        raise ValueError("frontier weights must be long-only and fully invested")
    return result


def payout_proxy(monthly: Mapping[str, Mapping[str, tuple[float, float]]]) -> dict[str, float]:
    months = sorted(monthly)
    output = {}
    for position in range(12, len(months)):
        prior, month = months[position - 12], months[position]
        symbols = ("SPY", "EFA") if month < "2003-05" else ("SPY", "EFA", "EEM")
        weights = np.asarray((0.55 / 0.90, 0.35 / 0.90)) if len(symbols) == 2 else np.asarray((0.55, 0.35, 0.10))
        values = []
        for symbol in symbols:
            if symbol not in monthly[prior] or symbol not in monthly[month]:
                break
            price_prior, total_prior = monthly[prior][symbol]
            price_now, total_now = monthly[month][symbol]
            values.append((total_now / total_prior) / (price_now / price_prior) - 1.0)
        if len(values) == len(symbols):
            output[month] = float(weights @ np.asarray(values))
    return output


def central_returns(*, payout: float, payout_median: float | None, inflation: float, nominal_yield: float, cash_rate: float) -> np.ndarray:
    valuation = 0.0 if payout_median is None else max(-0.01, min(0.01, 0.25 * (payout - payout_median)))
    return np.asarray((
        payout + inflation + 0.015 + valuation - 0.0017,
        nominal_yield - 0.0009,
        nominal_yield - 0.0009,
        inflation - 0.0012,
        cash_rate + inflation - 0.015,
        cash_rate - 0.0010,
    ))


def shrunk_covariance(history: Sequence[Sequence[float]]) -> np.ndarray:
    values = np.asarray(history, dtype=float)
    if values.ndim != 2 or values.shape[1] != len(SLEEVES) or not 12 <= values.shape[0] <= 36:
        raise ValueError("covariance history must contain 12-36 six-sleeve rows")
    sample = np.cov(values, rowvar=False, ddof=1)
    return 0.5 * sample + 0.5 * np.diag(np.diag(sample))


def annual_volatility(weights: np.ndarray, covariance: np.ndarray) -> float:
    variance = float(weights @ covariance @ weights)
    if variance < -1e-14 or not math.isfinite(variance):
        raise ValueError("portfolio variance is invalid")
    return math.sqrt(max(0.0, variance) * 12.0)


def choose_transfer(anchor: Sequence[float], expected: Sequence[float], covariance: np.ndarray) -> dict[str, object]:
    base = np.asarray(anchor, dtype=float)
    view = np.asarray(expected, dtype=float)
    if base.shape != (6,) or view.shape != (6,) or not math.isclose(float(base.sum()), 1.0, abs_tol=1e-12):
        raise ValueError("translator inputs differ")
    base_vol = annual_volatility(base, covariance)
    candidates = []
    for donor in range(6):
        if base[donor] < 0.05 - 1e-12:
            continue
        for receiver in range(6):
            if donor == receiver:
                continue
            target = base.copy(); target[donor] -= 0.05; target[receiver] += 0.05
            risk_gap = abs(annual_volatility(target, covariance) - base_vol)
            if risk_gap > 0.0075 + 1e-12:
                continue
            delta = target - base
            cost = float(np.abs(delta) @ COST_BPS / 10000.0)
            robust = float(delta @ view - 0.5 * (np.abs(delta) @ UNCERTAINTY) - cost)
            candidates.append((robust, risk_gap, cost, f"{SLEEVES[donor]}->{SLEEVES[receiver]}", target))
    if not candidates:
        return {"status": "ABSTAIN_NO_MATCHED_RISK_TRANSFER"}
    winner = sorted(candidates, key=lambda item: (-item[0], item[1], item[2], item[3]))[0]
    if winner[0] <= 0:
        return {"status": "ABSTAIN_NO_ROBUST_ADVANTAGE", "best_robust_advantage": winner[0]}
    return {"status": "TRANSFER", "direction": winner[3], "target": winner[4].tolist(), "robust_advantage": winner[0], "risk_gap": winner[1], "transition_cost": winner[2]}


def trade_cost(pretrade: Sequence[float], target: Sequence[float]) -> float:
    return float(np.abs(np.asarray(target) - np.asarray(pretrade)) @ COST_BPS / 10000.0)


def execute_rebalance(
    pretrade: Sequence[float], target: Sequence[float], returns: Sequence[float]
) -> tuple[float, np.ndarray, float, float]:
    before = np.asarray(pretrade, dtype=float)
    after = np.asarray(target, dtype=float)
    sleeve_returns = np.asarray(returns, dtype=float)
    if before.shape != (6,) or after.shape != (6,) or sleeve_returns.shape != (6,):
        raise ValueError("rebalance inputs must contain six sleeves")
    if not math.isclose(float(after.sum()), 1.0, abs_tol=1e-12) or np.any(after < 0):
        raise ValueError("rebalance target must be long-only and fully invested")
    turnover = 0.5 * float(np.abs(after - before).sum())
    cost = trade_cost(before, after)
    net_return = float(after @ sleeve_returns) - cost
    return net_return, drift(after, sleeve_returns), turnover, cost


def drift(weights: Sequence[float], returns: Sequence[float]) -> np.ndarray:
    gross = np.asarray(weights) * (1.0 + np.asarray(returns))
    if np.any(gross < 0) or float(gross.sum()) <= 0:
        raise ValueError("invalid gross drift")
    return gross / gross.sum()


def band_trigger(pretrade: Sequence[float], anchor: Sequence[float], month: str) -> bool:
    if month.endswith("-01"):
        return True
    for current, target in zip(pretrade, anchor):
        absolute = abs(float(current) - float(target))
        relative = math.inf if target == 0 else absolute / float(target)
        if absolute > 0.02 and relative > 0.20:
            return True
    return False


__all__ = (
    "COST_BPS", "SLEEVES", "UNCERTAINTY", "anchor_weights", "annual_volatility", "band_trigger",
    "central_returns", "choose_transfer", "drift", "execute_rebalance", "payout_proxy",
    "outcome_column", "shrunk_covariance", "trade_cost",
)

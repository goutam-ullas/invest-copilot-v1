"""Pure modern cash-hurdle convention bridge for the seven-point frontier."""

from __future__ import annotations

import math
from typing import Any, Sequence

from app.fund_policy import d2_v6_modern_owner_economics as d2
from app.fund_policy import strategic_owner_economics_d2a as d2a
from app.fund_policy import strategic_owner_economics_d2b as d2b
from app.fund_policy import v6_modern_seven_point as ledger_api


HORIZONS = (84, 120)
SPREAD = 0.025


class D2CashHurdleBridgeError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise D2CashHurdleBridgeError(message)


def _wealth(values: Sequence[float]) -> float:
    _require(bool(values), "return path is empty")
    parsed = [float(value) for value in values]
    _require(all(math.isfinite(value) and value > -1.0 for value in parsed), "return path differs")
    return math.prod(1.0 + value for value in parsed)


def _distinct_paths(paths: Sequence[Sequence[float]]) -> list[list[float]]:
    distinct: dict[tuple[float, ...], list[float]] = {}
    for path in paths:
        key = tuple(float(value) for value in path)
        _require(all(math.isfinite(value) and value > -1.0 for value in key), "return path differs")
        distinct.setdefault(key, list(key))
    _require(bool(distinct), "no complete path exists")
    return list(distinct.values())


def _horizon(paths: Sequence[Sequence[float]], cash: Sequence[float], months: int) -> dict[str, Any]:
    _require(months in HORIZONS and len(cash) == d2.RETURN_COUNT, "horizon input differs")
    cash_windows = d2._windows(cash, months)
    additive: list[bool] = []
    multiplicative: list[bool] = []
    ratios: list[float] = []
    for path in paths:
        for candidate, cash_window in zip(d2._windows(path, months), cash_windows, strict=True):
            candidate_wealth = _wealth(candidate)
            cash_wealth = _wealth(cash_window)
            additive.append(
                d2.annualized_geometric_return(candidate)
                >= d2.annualized_geometric_return(cash_window) + SPREAD
            )
            multiplicative.append(candidate_wealth >= cash_wealth * (1.0 + SPREAD) ** (months / 12.0))
            ratios.append(candidate_wealth / (cash_wealth * (1.0 + SPREAD) ** (months / 12.0)) - 1.0)
    count = len(multiplicative)
    disagreements = sum(left != right for left, right in zip(additive, multiplicative, strict=True))
    return {
        "horizon_months": months,
        "distinct_path_count": len(paths),
        "overlapping_window_count": count,
        "maximum_nonoverlapping_complete_windows_per_path": d2.RETURN_COUNT // months,
        "independence_claimed": False,
        "additive_percentage_point": {
            "success_count": sum(additive),
            "clearance_rate": sum(additive) / count,
        },
        "multiplicative_wealth": {
            "success_count": sum(multiplicative),
            "clearance_rate": sum(multiplicative) / count,
            "minimum_terminal_wealth_margin": min(ratios),
            "median_terminal_wealth_margin": d2._percentile(ratios, 0.5),
            "maximum_terminal_wealth_margin": max(ratios),
        },
        "classification_disagreement_count": disagreements,
    }


def build(
    ledger: ledger_api.V6ModernLedger,
    eonia_raw: bytes,
    estr_raw: bytes,
) -> dict[str, Any]:
    """Build a descriptive bridge from caller-supplied authenticated inputs."""

    ledger_api.validate_ledger(ledger)
    months, cash = d2b.build_monthly_cash_returns(eonia_raw, estr_raw)
    _require(months == d2a._month_range(d2.FIRST_RETURN_MONTH, d2.RETURN_COUNT), "cash period differs")
    point_paths, failures = d2._extract_paths(ledger)
    _require(not failures, "incomplete point paths")
    results = []
    for point_id in ledger_api.POINT_IDS:
        paths = point_paths[point_id]
        _require(paths is not None, "point path unavailable")
        distinct = _distinct_paths(paths)
        results.append({
            "point_id": point_id,
            "historical_identifier_count": len(paths),
            "distinct_economic_path_count": len(distinct),
            "horizons": {str(horizon): _horizon(distinct, cash, horizon) for horizon in HORIZONS},
        })
    return {
        "schema_version": "1.0",
        "artifact": "d2_modern_cash_hurdle_convention_bridge",
        "status": "RESEARCH_COMPLETE_NO_SELECTION",
        "period": {"first_month": d2.FIRST_RETURN_MONTH, "last_month": d2.LAST_RETURN_MONTH},
        "point_order": list(ledger_api.POINT_IDS),
        "points": results,
        "common_economic_convention": "portfolio_wealth_at_least_cash_proxy_wealth_times_1.025_power_years",
        "source_boundary": {
            "modern_cash": "governed EONIA then ESTR-plus-8.5bp policy-cash series",
            "century_cash": "JST country bill-rate proxy or D4G Netherlands bill proxy",
            "source_equivalence_claimed": False,
        },
        "authority": {
            "selection": False,
            "allocation": False,
            "deployment": False,
            "orders": False,
            "trades": False,
        },
    }


__all__ = ("D2CashHurdleBridgeError", "build")

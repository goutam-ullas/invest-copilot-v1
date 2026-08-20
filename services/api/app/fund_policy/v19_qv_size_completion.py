"""Pure construction for the V19 US quality/value versus size decomposition."""

from __future__ import annotations

import math
from statistics import mean, stdev
from typing import Any, Mapping, Sequence

from app.fund_policy.d5_factor_satellite_f2a_us_pit import score_common_universe


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def score_with_size(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    scores = score_common_universe(rows)
    market_caps = {
        str(row["ticker"]): float(row["market_cap"])
        for row in rows if row.get("ticker") and _finite(row.get("market_cap")) and row["market_cap"] > 0
    }
    return [{**row, "market_cap": market_caps[row["ticker"]]} for row in scores if row["ticker"] in market_caps]


def construct_arms(scored: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, float]] | None:
    if len(scored) < 60:
        return None
    ordered_size = sorted(scored, key=lambda row: (float(row["market_cap"]), str(row["ticker"])))
    small = ordered_size[: len(ordered_size) // 2]
    broad_qv = sorted(scored, key=lambda row: (float(row["qv_score"]), str(row["ticker"])))
    small_qv = sorted(small, key=lambda row: (float(row["qv_score"]), str(row["ticker"])))

    def equal(rows: Sequence[Mapping[str, Any]]) -> dict[str, float]:
        return {str(row["ticker"]): 1 / len(rows) for row in rows}

    return {
        "broad_equal": equal(scored),
        "size_only": equal(small),
        "broad_qv": equal(broad_qv[-max(1, len(broad_qv) // 3):]),
        "size_conditioned_qv": equal(small_qv[-max(1, len(small_qv) // 3):]),
    }


def attach_arm_outcomes(
    arms: Mapping[str, Mapping[str, float]], outcomes: Mapping[str, Any], fills: set[str],
) -> dict[str, dict[str, float]] | None:
    result = {}
    for name, weights in arms.items():
        names = set(weights) & fills
        if len(names) < 0.8 * len(weights) or any(not _finite(outcomes.get(ticker)) for ticker in names):
            return None
        normalized = {ticker: 1 / len(names) for ticker in names}
        result[name] = {
            "return": sum(normalized[ticker] * float(outcomes[ticker]) for ticker in normalized),
            "weights": normalized,
        }
    return result


def _drawdown(series: Sequence[float]) -> float:
    wealth = peak = 1.0
    worst = 0.0
    for value in series:
        wealth *= 1 + value
        peak = max(peak, wealth)
        worst = min(worst, wealth / peak - 1)
    return worst


def summarize_active(
    gross: Sequence[float], turnover_differential: Sequence[float], *,
    fee_bps: float = 25.0, periods_per_year: int = 4,
) -> dict:
    if len(gross) < 24 or len(gross) != len(turnover_differential):
        raise ValueError("aligned monthly evidence required")
    net = [
        value - turnover * 30 / 10_000 - fee_bps / 10_000 / periods_per_year
        for value, turnover in zip(gross, turnover_differential, strict=True)
    ]
    net_2x = [
        value - turnover * 60 / 10_000 - fee_bps / 10_000 / periods_per_year
        for value, turnover in zip(gross, turnover_differential, strict=True)
    ]
    midpoint = len(net) // 2
    annual = mean(net) * periods_per_year
    first = mean(net[:midpoint]) * periods_per_year
    second = mean(net[midpoint:]) * periods_per_year
    te = stdev(net) * math.sqrt(periods_per_year)
    passed = annual > 0 and first > 0 and second > 0 and mean(net_2x) * periods_per_year > 0
    return {
        "observation_count": len(net),
        "annualized_active_return": annual,
        "annualized_tracking_error": te,
        "information_ratio": annual / te if te else None,
        "maximum_active_drawdown": _drawdown(net),
        "first_half_annualized_active_return": first,
        "second_half_annualized_active_return": second,
        "two_x_cost_annualized_active_return": mean(net_2x) * periods_per_year,
        "falsification_passed": passed,
    }

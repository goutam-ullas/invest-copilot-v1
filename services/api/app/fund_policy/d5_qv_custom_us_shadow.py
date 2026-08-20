"""Pure construction and measurement for the frozen E5 custom US QV shadow."""

from __future__ import annotations

import math
from statistics import mean, stdev
from typing import Any, Mapping, Sequence


POSITION_COUNT = 50
POINT_EQUITY = {
    "R04": 2 / 13, "R06": 3 / 13, "R08": 23 / 60,
    "R10": 119 / 220, "R12": 27 / 40, "R14": 31 / 40, "R16": 13 / 15,
}
DOSES = tuple(range(500, 5001, 500))


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def construct(scored: Mapping[str, Mapping[str, float]]) -> dict[str, dict[str, float]] | None:
    eligible = sorted(
        ((float(values["qv_score"]), str(ticker)) for ticker, values in scored.items() if _finite(values.get("qv_score"))),
        key=lambda item: (item[0], item[1]),
    )
    if len(eligible) < 150:
        return None
    selected = eligible[-POSITION_COUNT:]
    return {
        "candidate": {ticker: 1 / POSITION_COUNT for _, ticker in selected},
        "benchmark": {ticker: 1 / len(eligible) for _, ticker in eligible},
    }


def resolve(
    weights: Mapping[str, Mapping[str, float]], rows: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any] | None:
    fills = {ticker for ticker, row in rows.items() if row.get("execution_eligible") is True}
    candidate_names = set(weights["candidate"]) & fills
    benchmark_names = set(weights["benchmark"]) & fills
    if len(candidate_names) < 0.8 * len(weights["candidate"]) or len(benchmark_names) < 0.8 * len(weights["benchmark"]):
        return None
    if any(not _finite(rows[ticker].get("realized")) for ticker in benchmark_names):
        return None
    candidate = {ticker: 1 / len(candidate_names) for ticker in candidate_names}
    benchmark = {ticker: 1 / len(benchmark_names) for ticker in benchmark_names}
    candidate_return = sum(candidate[ticker] * float(rows[ticker]["realized"]) for ticker in candidate)
    benchmark_return = sum(benchmark[ticker] * float(rows[ticker]["realized"]) for ticker in benchmark)
    statuses: dict[str, int] = {}
    for ticker in candidate:
        status = str(rows[ticker]["outcome_status"])
        statuses[status] = statuses.get(status, 0) + 1
    return {
        "candidate_weights": candidate, "benchmark_weights": benchmark,
        "gross_active_return": candidate_return - benchmark_return,
        "candidate_position_count": len(candidate), "benchmark_position_count": len(benchmark),
        "candidate_nonfill_count": len(weights["candidate"]) - len(candidate_names),
        "benchmark_nonfill_count": len(weights["benchmark"]) - len(benchmark_names),
        "candidate_outcome_status_counts": statuses,
    }


def one_way_turnover(previous: Mapping[str, float] | None, current: Mapping[str, float]) -> float:
    if previous is None:
        return 1.0
    return 0.5 * sum(abs(current.get(ticker, 0) - previous.get(ticker, 0)) for ticker in set(current) | set(previous))


def _max_drawdown(values: Sequence[float]) -> float:
    wealth = peak = 1.0
    worst = 0.0
    for value in values:
        wealth *= 1 + value
        peak = max(peak, wealth)
        worst = min(worst, wealth / peak - 1)
    return worst


def summarize(gross: Sequence[float], cost_differentials: Sequence[float]) -> dict[str, Any]:
    if len(gross) < 40 or len(gross) != len(cost_differentials):
        raise ValueError("at least forty quarterly observations are required")
    net = [value - cost for value, cost in zip(gross, cost_differentials, strict=True)]
    net_2x = [value - 2 * cost for value, cost in zip(gross, cost_differentials, strict=True)]
    midpoint = len(net) // 2
    annual = mean(net) * 4
    tracking_error = stdev(net) * math.sqrt(4)
    first = mean(net[:midpoint]) * 4
    second = mean(net[midpoint:]) * 4
    doubled = mean(net_2x) * 4
    passed = annual > 0 and first > 0 and second > 0 and doubled > 0
    return {
        "observation_count": len(net), "annualized_active_return": annual,
        "annualized_tracking_error": tracking_error,
        "information_ratio": annual / tracking_error if tracking_error else None,
        "maximum_active_drawdown": _max_drawdown(net),
        "first_half_annualized_active_return": first,
        "second_half_annualized_active_return": second,
        "thirty_bp_sensitivity_annualized_active_return": doubled,
        "falsification_passed": passed,
        "disposition": "PRESERVE_PAPER_CHALLENGER_ONLY" if passed else "REJECT_CUSTOM_E5",
        "net_active_series": net,
    }


def dose_diagnostics(net: Sequence[float]) -> list[dict[str, Any]]:
    rows = []
    for point, equity_weight in POINT_EQUITY.items():
        for dose in DOSES:
            scale = equity_weight * dose / 10_000
            scaled = [value * scale for value in net]
            rows.append({
                "point_id": point, "dose_bps_of_equity": dose, "satellite_nav_weight": scale,
                "proxy_annual_active_contribution": mean(scaled) * 4,
                "proxy_annual_tracking_error_contribution": stdev(scaled) * math.sqrt(4),
                "proxy_maximum_active_drawdown_contribution": _max_drawdown(scaled),
            })
    return rows

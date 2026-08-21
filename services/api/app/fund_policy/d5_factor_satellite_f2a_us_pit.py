"""Pure construction and measurement kernel for the F2A US PIT falsification."""

from __future__ import annotations

import math
from statistics import mean, stdev
from typing import Any, Mapping, Sequence


FACTOR_FIELDS = {"qv_long_only": "qv_score", "global_momentum": "momentum_score"}
FEE_DIFFERENTIAL_BPS = {"qv_long_only": 5.0, "global_momentum": 8.0}
DOSES = tuple(range(500, 5001, 500))
POINT_EQUITY = {
    "R04": 2 / 13, "R06": 3 / 13, "R08": 23 / 60,
    "R10": 119 / 220, "R12": 27 / 40, "R14": 31 / 40, "R16": 13 / 15,
}


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _z(values: Mapping[str, float]) -> dict[str, float]:
    clean = {str(k): float(v) for k, v in values.items() if _finite(v)}
    if len(clean) < 12:
        return {}
    mu = mean(clean.values())
    variance = sum((value - mu) ** 2 for value in clean.values()) / len(clean)
    sd = math.sqrt(variance)
    if not sd:
        return {}
    return {ticker: (value - mu) / sd for ticker, value in clean.items()}


def _composite_scores(rows: Sequence[Mapping[str, Any]], key: str, minimum: int) -> dict[str, float]:
    components: dict[str, dict[str, float]] = {}
    for row in rows:
        ticker = str(row.get("ticker") or "")
        for component, value in (row.get(key) or {}).items():
            if ticker and _finite(value):
                components.setdefault(str(component), {})[ticker] = float(value)
    z_components = {component: _z(values) for component, values in components.items()}
    result: dict[str, float] = {}
    for row in rows:
        ticker = str(row.get("ticker") or "")
        values = [scores[ticker] for scores in z_components.values() if ticker in scores]
        if len(values) >= minimum:
            result[ticker] = mean(values)
    return result


def score_common_universe(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Score using anchor-known features only and freeze one universe for both candidates."""
    eligible = [
        row for row in rows
        if row.get("ticker")
        and _finite(row.get("momentum"))
        and sum(_finite(value) for value in (row.get("value_components") or {}).values()) >= 2
        and sum(_finite(value) for value in (row.get("quality_components") or {}).values()) >= 2
    ]
    value = _composite_scores(eligible, "value_components", 2)
    quality = _composite_scores(eligible, "quality_components", 2)
    momentum = _z({str(r["ticker"]): r.get("momentum") for r in eligible})
    qv = {
        ticker: 0.5 * value[ticker] + 0.5 * quality[ticker]
        for ticker in value.keys() & quality.keys()
    }
    common = sorted(qv.keys() & momentum.keys())
    return [
        {"ticker": ticker, "qv_score": qv[ticker], "momentum_score": momentum[ticker]}
        for ticker in common
    ]


def construct_weights(scored_rows: Sequence[Mapping[str, Any]], factor_class: str) -> dict[str, Any] | None:
    """Construct weights without accepting or inspecting future outcomes."""
    field = FACTOR_FIELDS.get(factor_class)
    if field is None:
        raise ValueError("unsupported factor class")
    eligible = sorted(
        ((float(row[field]), str(row["ticker"])) for row in scored_rows
         if row.get("ticker") and _finite(row.get(field))),
        key=lambda item: (item[0], item[1]),
    )
    if len(eligible) < 36:
        return None
    count = max(1, len(eligible) // 3)
    selected = eligible[-count:]
    benchmark = {ticker: 1.0 / len(eligible) for _, ticker in eligible}
    candidate = {ticker: 1.0 / len(selected) for _, ticker in selected}
    active_share = 0.5 * sum(
        abs(candidate.get(ticker, 0.0) - benchmark.get(ticker, 0.0))
        for ticker in set(candidate) | set(benchmark)
    )
    return {
        "candidate_weights": candidate,
        "benchmark_weights": benchmark,
        "active_share": active_share,
        "position_count": len(candidate),
        "eligible_count": len(benchmark),
    }


def attach_outcomes(
    portfolio: Mapping[str, Any], outcomes: Mapping[str, Any],
    execution_eligible: set[str] | None = None,
) -> dict[str, Any] | None:
    """Apply next-session fills after signal construction, then attach fixed outcomes."""
    frozen_benchmark = portfolio["benchmark_weights"]
    frozen_candidate = portfolio["candidate_weights"]
    fills = set(frozen_benchmark) if execution_eligible is None else set(execution_eligible)
    benchmark_names = set(frozen_benchmark) & fills
    candidate_names = set(frozen_candidate) & fills
    if (len(benchmark_names) < 0.8 * len(frozen_benchmark)
            or len(candidate_names) < 0.8 * len(frozen_candidate)):
        return None
    if any(not _finite(outcomes.get(ticker)) for ticker in benchmark_names):
        return None
    benchmark = {ticker: 1.0 / len(benchmark_names) for ticker in benchmark_names}
    candidate = {ticker: 1.0 / len(candidate_names) for ticker in candidate_names}
    benchmark_return = sum(benchmark[t] * float(outcomes[t]) for t in benchmark)
    candidate_return = sum(candidate[t] * float(outcomes[t]) for t in candidate)
    active_share = 0.5 * sum(
        abs(candidate.get(ticker, 0.0) - benchmark.get(ticker, 0.0))
        for ticker in set(candidate) | set(benchmark)
    )
    return {
        **portfolio,
        "candidate_weights": candidate,
        "benchmark_weights": benchmark,
        "active_share": active_share,
        "position_count": len(candidate),
        "executed_eligible_count": len(benchmark),
        "gross_active_return": candidate_return - benchmark_return,
    }


def one_way_turnover(previous: Mapping[str, float] | None, current: Mapping[str, float]) -> float:
    if previous is None:
        return 1.0
    return 0.5 * sum(
        abs(current.get(symbol, 0.0) - previous.get(symbol, 0.0))
        for symbol in set(previous) | set(current)
    )


def _annualized_arithmetic(values: Sequence[float]) -> float:
    return mean(values) * 12 if values else math.nan


def _max_drawdown(values: Sequence[float]) -> float:
    wealth = peak = 1.0
    drawdown = 0.0
    for value in values:
        wealth *= 1 + value
        peak = max(peak, wealth)
        drawdown = min(drawdown, wealth / peak - 1)
    return drawdown


def summarize_series(
    gross_active: Sequence[float], cost_differentials: Sequence[float], *, factor_class: str,
) -> dict[str, Any]:
    if len(gross_active) < 24 or len(gross_active) != len(cost_differentials):
        raise ValueError("at least 24 aligned observations required")
    fee = FEE_DIFFERENTIAL_BPS[factor_class] / 10_000 / 12
    net = [gross - cost - fee for gross, cost in zip(gross_active, cost_differentials, strict=True)]
    net_2x = [gross - 2 * cost - fee for gross, cost in zip(gross_active, cost_differentials, strict=True)]
    midpoint = len(net) // 2
    tracking_error = stdev(net) * math.sqrt(12)
    annual = _annualized_arithmetic(net)
    first = _annualized_arithmetic(net[:midpoint])
    second = _annualized_arithmetic(net[midpoint:])
    doubled = _annualized_arithmetic(net_2x)
    passed = annual > 0 and first > 0 and second > 0 and doubled > 0
    return {
        "observation_count": len(net),
        "annualized_active_return": annual,
        "annualized_tracking_error": tracking_error,
        "information_ratio": annual / tracking_error if tracking_error > 0 else None,
        "maximum_active_drawdown": _max_drawdown(net),
        "first_half_annualized_active_return": first,
        "second_half_annualized_active_return": second,
        "two_x_cost_annualized_active_return": doubled,
        "falsification_passed": passed,
        "disposition": "PRESERVE_FOR_GLOBAL_AND_FORWARD_RESEARCH" if passed else "FAILED_US_PIT_FALSIFICATION",
        "net_active_series": net,
    }


def dose_diagnostics(net_active: Sequence[float]) -> list[dict[str, Any]]:
    rows = []
    for point, equity_weight in POINT_EQUITY.items():
        for dose_bps in DOSES:
            scale = equity_weight * dose_bps / 10_000
            scaled = [value * scale for value in net_active]
            rows.append({
                "point_id": point,
                "dose_bps_of_equity": dose_bps,
                "satellite_nav_weight": scale,
                "incremental_annualized_active_return": _annualized_arithmetic(scaled),
                "incremental_annualized_tracking_error": stdev(scaled) * math.sqrt(12),
                "incremental_maximum_active_drawdown": _max_drawdown(scaled),
            })
    return rows

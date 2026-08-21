"""Pure construction and measurement for V20 QV confidence closure."""

from __future__ import annotations

import math
from statistics import mean
from typing import Any, Mapping, Sequence

from app.fund_policy.d5_factor_satellite_f2a_us_pit import one_way_turnover
from app.fund_policy.v19_qv_size_completion import score_with_size, summarize_active


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _cap_weights(rows: Sequence[Mapping[str, Any]], total: float = 1.0) -> dict[str, float]:
    denominator = sum(float(row["market_cap"]) for row in rows)
    if denominator <= 0:
        raise ValueError("positive market capitalization required")
    return {str(row["ticker"]): total * float(row["market_cap"]) / denominator for row in rows}


def construct_cap_weighted_arms(raw_rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, float]] | None:
    scored = score_with_size(raw_rows)
    if len(scored) < 100:
        return None
    broad = _cap_weights(scored)
    ordered_qv = sorted(scored, key=lambda row: (float(row["qv_score"]), str(row["ticker"])))
    qv = _cap_weights(ordered_qv[-max(1, len(ordered_qv) // 3):])

    ordered_size = sorted(scored, key=lambda row: (float(row["market_cap"]), str(row["ticker"])))
    buckets = [
        ordered_size[index * len(ordered_size) // 5:(index + 1) * len(ordered_size) // 5]
        for index in range(5)
    ]
    total_cap = sum(float(row["market_cap"]) for row in scored)
    size_neutral: dict[str, float] = {}
    for bucket in buckets:
        budget = sum(float(row["market_cap"]) for row in bucket) / total_cap
        ranked = sorted(bucket, key=lambda row: (float(row["qv_score"]), str(row["ticker"])))
        selected = ranked[-max(1, len(ranked) // 3):]
        size_neutral.update(_cap_weights(selected, budget))
    return {"broad_cap": broad, "qv_cap": qv, "qv_size_neutral": size_neutral}


def attach_outcomes(
    arms: Mapping[str, Mapping[str, float]], outcomes: Mapping[str, Any], fills: set[str],
) -> dict[str, dict[str, Any]] | None:
    result = {}
    for name, weights in arms.items():
        names = set(weights) & fills
        retained = sum(weights[ticker] for ticker in names)
        if retained < 0.80 or any(not _finite(outcomes.get(ticker)) for ticker in names):
            return None
        normalized = {ticker: weights[ticker] / retained for ticker in names}
        result[name] = {
            "weights": normalized,
            "return": sum(normalized[ticker] * float(outcomes[ticker]) for ticker in normalized),
            "position_count": len(normalized),
            "largest_weight": max(normalized.values()),
            "hhi": sum(value * value for value in normalized.values()),
        }
    return result


def summarize_comparison(rows: Sequence[Mapping[str, Any]], candidate: str, comparator: str) -> dict:
    gross, turnover = [], []
    previous_candidate = previous_comparator = None
    concentration = []
    for row in rows:
        candidate_row, comparator_row = row[candidate], row[comparator]
        gross.append(candidate_row["return"] - comparator_row["return"])
        turnover.append(
            one_way_turnover(previous_candidate, candidate_row["weights"])
            - one_way_turnover(previous_comparator, comparator_row["weights"])
        )
        concentration.append({
            "candidate_positions": candidate_row["position_count"],
            "candidate_largest_weight": candidate_row["largest_weight"],
            "candidate_hhi": candidate_row["hhi"],
        })
        previous_candidate = candidate_row["weights"]
        previous_comparator = comparator_row["weights"]
    summary = summarize_active(gross, turnover, fee_bps=15.0, periods_per_year=4)
    net = [
        value - differential * 30 / 10_000 - 15 / 10_000 / 4
        for value, differential in zip(gross, turnover, strict=True)
    ]
    summary["mean_candidate_position_count"] = mean(row["candidate_positions"] for row in concentration)
    summary["mean_candidate_largest_weight"] = mean(row["candidate_largest_weight"] for row in concentration)
    summary["mean_candidate_hhi"] = mean(row["candidate_hhi"] for row in concentration)
    summary["content_sanity"] = {
        "first_3": net[:3], "last_3": net[-3:], "minimum": min(net), "maximum": max(net),
        "negative_count": sum(value < 0 for value in net),
        "positive_count": sum(value > 0 for value in net),
        "units": "decimal quarterly active return after modeled costs",
    }
    return summary

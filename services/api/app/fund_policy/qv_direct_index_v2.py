"""Faithful-compression sensitivity preserving the full QV concentration ceiling."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from app.fund_policy.qv_direct_index_v1 import BUCKET_COUNT
from app.fund_policy.v19_qv_size_completion import score_with_size


def _capped_weights(rows: Sequence[Mapping[str, Any]], budget: float, cap: float) -> dict[str, float]:
    raw = {str(row["ticker"]): float(row["market_cap"]) for row in rows}
    output = {ticker: 0.0 for ticker in raw}
    remaining = set(raw)
    residual = budget
    while remaining:
        denominator = sum(raw[ticker] for ticker in remaining)
        proposed = {ticker: residual * raw[ticker] / denominator for ticker in remaining}
        capped = {ticker for ticker, value in proposed.items() if value > cap + 1e-12}
        if not capped:
            output.update(proposed)
            break
        for ticker in capped:
            output[ticker] = cap
            residual -= cap
            remaining.remove(ticker)
    if not math.isclose(sum(output.values()), budget, abs_tol=1e-10) or max(output.values()) > cap + 1e-12:
        raise ValueError("faithful compression cannot preserve budget and cap")
    return output


def construct_compressed_arms(
    raw_rows: Sequence[Mapping[str, Any]], holding_targets: Sequence[int] = (150, 200, 250),
) -> dict[str, dict[str, float]] | None:
    scored = score_with_size(raw_rows)
    if len(scored) < 100:
        return None
    ordered = sorted(scored, key=lambda row: (float(row["market_cap"]), str(row["ticker"])))
    buckets = [ordered[index * len(ordered) // BUCKET_COUNT:(index + 1) * len(ordered) // BUCKET_COUNT] for index in range(BUCKET_COUNT)]
    total_cap = sum(float(row["market_cap"]) for row in scored)
    budgets = [sum(float(row["market_cap"]) for row in bucket) / total_cap for bucket in buckets]
    selected_buckets = []
    full_weights = []
    for bucket, budget in zip(buckets, budgets, strict=True):
        ranked = sorted(bucket, key=lambda row: (float(row["qv_score"]), str(row["ticker"])))
        selected = ranked[-max(1, len(ranked) // 3):]
        selected = sorted(selected, key=lambda row: (float(row["market_cap"]), str(row["ticker"])), reverse=True)
        selected_buckets.append(selected)
        denominator = sum(float(row["market_cap"]) for row in selected)
        full_weights.append([budget * float(row["market_cap"]) / denominator for row in selected])
    full_cap = max(weight for bucket in full_weights for weight in bucket)

    output = {}
    for target in holding_targets:
        slots = [max(1, math.ceil(budget / full_cap - 1e-12)) for budget in budgets]
        if sum(slots) > target:
            raise ValueError("holding target cannot preserve the full concentration ceiling")
        while sum(slots) < target:
            options = [
                (full_weights[index][slots[index]], -index, index)
                for index in range(BUCKET_COUNT) if slots[index] < len(selected_buckets[index])
            ]
            if not options:
                raise ValueError("holding target exceeds full QV candidates")
            slots[max(options)[-1]] += 1
        weights = {}
        for bucket, budget, count in zip(selected_buckets, budgets, slots, strict=True):
            weights.update(_capped_weights(bucket[:count], budget, full_cap))
        if len(weights) != target or not math.isclose(sum(weights.values()), 1.0, abs_tol=1e-10):
            raise ValueError("faithful compressed arm differs from target")
        output[f"qv_direct_{target}"] = weights
    return output

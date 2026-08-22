"""Outcome-blind compression of the V20 size-controlled US QV construction."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from app.fund_policy.v19_qv_size_completion import score_with_size


BUCKET_COUNT = 5
MAX_WEIGHT = 0.02


def _cap_weights(rows: Sequence[Mapping[str, Any]], total: float) -> dict[str, float]:
    denominator = sum(float(row["market_cap"]) for row in rows)
    if denominator <= 0:
        raise ValueError("positive market capitalization required")
    return {str(row["ticker"]): total * float(row["market_cap"]) / denominator for row in rows}


def _allocate_slots(budgets: Sequence[float], available: Sequence[int], total: int) -> list[int]:
    if total <= 0 or len(budgets) != len(available):
        raise ValueError("invalid slot request")
    minimum = [max(1, math.ceil(budget / MAX_WEIGHT - 1e-12)) for budget in budgets]
    if any(required > capacity for required, capacity in zip(minimum, available, strict=True)):
        raise ValueError("bucket cannot satisfy the concentration cap")
    if sum(minimum) > total or total > sum(available):
        raise ValueError("holding target is infeasible")
    slots = minimum[:]
    while sum(slots) < total:
        candidates = [
            (budgets[index] / (slots[index] + 1), budgets[index], -index, index)
            for index in range(len(slots)) if slots[index] < available[index]
        ]
        if not candidates:
            raise ValueError("holding target exceeds available candidates")
        slots[max(candidates)[-1]] += 1
    return slots


def _capped_cap_weights(rows: Sequence[Mapping[str, Any]], budget: float) -> dict[str, float]:
    uncapped = _cap_weights(rows, budget)
    output = {ticker: 0.0 for ticker in uncapped}
    remaining = set(uncapped)
    residual = budget
    while remaining:
        denominator = sum(uncapped[ticker] for ticker in remaining)
        if denominator <= 0:
            raise ValueError("invalid residual weights")
        proposed = {ticker: residual * uncapped[ticker] / denominator for ticker in remaining}
        capped = {ticker for ticker, value in proposed.items() if value > MAX_WEIGHT + 1e-12}
        if not capped:
            output.update(proposed)
            break
        for ticker in capped:
            output[ticker] = MAX_WEIGHT
            residual -= MAX_WEIGHT
            remaining.remove(ticker)
    if not math.isclose(sum(output.values()), budget, rel_tol=0.0, abs_tol=1e-10):
        raise ValueError("compressed bucket does not match its budget")
    if max(output.values()) > MAX_WEIGHT + 1e-12:
        raise ValueError("compressed stock exceeds concentration cap")
    return output


def construct_compressed_arms(
    raw_rows: Sequence[Mapping[str, Any]], holding_targets: Sequence[int] = (100, 150, 200, 250),
) -> dict[str, dict[str, float]] | None:
    scored = score_with_size(raw_rows)
    if len(scored) < 100:
        return None
    ordered = sorted(scored, key=lambda row: (float(row["market_cap"]), str(row["ticker"])))
    buckets = [
        ordered[index * len(ordered) // BUCKET_COUNT:(index + 1) * len(ordered) // BUCKET_COUNT]
        for index in range(BUCKET_COUNT)
    ]
    total_cap = sum(float(row["market_cap"]) for row in scored)
    budgets = [sum(float(row["market_cap"]) for row in bucket) / total_cap for bucket in buckets]
    qv_buckets = []
    for bucket in buckets:
        ranked = sorted(bucket, key=lambda row: (float(row["qv_score"]), str(row["ticker"])))
        selected = ranked[-max(1, len(ranked) // 3):]
        qv_buckets.append(selected)

    output = {}
    for target in holding_targets:
        slots = _allocate_slots(budgets, [len(bucket) for bucket in qv_buckets], int(target))
        weights = {}
        for bucket, budget, count in zip(qv_buckets, budgets, slots, strict=True):
            retained = sorted(
                bucket, key=lambda row: (float(row["market_cap"]), str(row["ticker"])), reverse=True,
            )[:count]
            weights.update(_capped_cap_weights(retained, budget))
        if len(weights) != target or not math.isclose(sum(weights.values()), 1.0, abs_tol=1e-10):
            raise ValueError("compressed arm differs from target")
        output[f"qv_direct_{target}"] = weights
    return output


def commission_floor_drag(
    previous: Mapping[str, float] | None,
    current: Mapping[str, float],
    *,
    sleeve_notional_eur: float,
    usd_per_eur: float,
    minimum_usd: float = 0.35,
    spread_bps: float = 5.0,
) -> dict[str, float | int]:
    if sleeve_notional_eur <= 0 or usd_per_eur <= 0:
        raise ValueError("positive sleeve notional and FX required")
    old = previous or {}
    tickers = set(old) | set(current)
    changes = [abs(float(current.get(ticker, 0.0)) - float(old.get(ticker, 0.0))) for ticker in tickers]
    traded = [change for change in changes if change > 1e-12]
    order_count = len(traded)
    floor_eur = order_count * minimum_usd / usd_per_eur
    spread_eur = sum(traded) * sleeve_notional_eur * spread_bps / 10_000.0
    return {
        "order_count": order_count,
        "one_way_turnover": sum(traded),
        "commission_floor_eur": floor_eur,
        "spread_estimate_eur": spread_eur,
        "total_estimated_cost_eur": floor_eur + spread_eur,
        "cost_fraction_of_sleeve": (floor_eur + spread_eur) / sleeve_notional_eur,
    }

"""Pure research calculations for D3 execution capacity and costs."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable, Mapping

from app.fund_policy.execution_evidence_schedule import (
    ExecutionEvidenceSchedule,
    validate_retained_observation,
)


def planned_notionals(
    mandate_nav_eur: float,
    maximum_weights: Mapping[str, float],
    fractions: Iterable[float] = (0.25, 0.5, 1.0),
    additive_notionals_eur: Mapping[str, float] | None = None,
) -> dict[str, list[float]]:
    """Return conservative sleeve notionals without implying an allocation."""
    if not math.isfinite(mandate_nav_eur) or mandate_nav_eur <= 0:
        raise ValueError("mandate NAV must be finite and positive")
    steps = tuple(float(value) for value in fractions)
    if (
        not steps
        or any(not math.isfinite(value) or value <= 0 or value > 1 for value in steps)
        or tuple(sorted(set(steps))) != steps
    ):
        raise ValueError("fractions must be unique, increasing, and in (0, 1]")
    additives = dict(additive_notionals_eur or {})
    if set(additives) - set(maximum_weights):
        raise ValueError("additive notionals must identify a known sleeve")
    result: dict[str, list[float]] = {}
    for sleeve, raw_weight in maximum_weights.items():
        weight = float(raw_weight)
        additive = float(additives.get(sleeve, 0.0))
        if not sleeve or not math.isfinite(weight) or weight < 0 or weight > 1:
            raise ValueError("maximum sleeve weights must be in [0, 1]")
        if not math.isfinite(additive) or additive < 0:
            raise ValueError("additive notionals must be finite and nonnegative")
        result[sleeve] = [
            mandate_nav_eur * weight * fraction + additive for fraction in steps
        ]
    return result


def commission_eur(
    notional_eur: float,
    *,
    rate_bps: float,
    minimum_eur: float,
    maximum_eur: float | None = None,
) -> float:
    """Apply a transparent percentage commission with minimum and optional cap."""
    values = (notional_eur, rate_bps, minimum_eur)
    if any(not math.isfinite(value) or value < 0 for value in values) or notional_eur <= 0:
        raise ValueError("commission inputs must be finite and nonnegative")
    if maximum_eur is not None and (
        not math.isfinite(maximum_eur) or maximum_eur < minimum_eur
    ):
        raise ValueError("commission maximum is invalid")
    amount = max(minimum_eur, notional_eur * rate_bps / 10_000)
    return min(amount, maximum_eur) if maximum_eur is not None else amount


def _walk_visible_book(
    *,
    quote: Mapping[str, Any],
    depth: Iterable[Mapping[str, Any]],
    side: str,
    target_notional_eur: float,
) -> dict[str, float | int | str | None]:
    """Walk only the observed book and leave excess demand explicitly unfilled."""
    if side not in {"buy", "sell"}:
        raise ValueError("side must be buy or sell")
    if not math.isfinite(target_notional_eur) or target_notional_eur <= 0:
        raise ValueError("target notional must be finite and positive")
    bid, ask = float(quote["bid"]), float(quote["ask"])
    if not all(math.isfinite(value) and value > 0 for value in (bid, ask)) or bid >= ask:
        raise ValueError("quote must be positive and uncrossed")
    mid = (bid + ask) / 2
    book_side = "ask" if side == "buy" else "bid"
    levels: list[tuple[int, float, float]] = []
    for raw in depth:
        if raw.get("side") != book_side:
            continue
        position, price, size = int(raw["position"]), float(raw["price"]), float(raw["size"])
        if position < 0 or not math.isfinite(price) or price <= 0 or not math.isfinite(size) or size <= 0:
            raise ValueError("depth level is invalid")
        levels.append((position, price, size))
    levels.sort()
    if not levels or [item[0] for item in levels] != list(range(len(levels))):
        raise ValueError("book positions must be exact and contiguous")
    prices = [item[1] for item in levels]
    if side == "buy" and any(left > right for left, right in zip(prices, prices[1:])):
        raise ValueError("ask book is not monotonic")
    if side == "sell" and any(left < right for left, right in zip(prices, prices[1:])):
        raise ValueError("bid book is not monotonic")
    if not math.isclose(prices[0], ask if side == "buy" else bid, rel_tol=0, abs_tol=1e-9):
        raise ValueError("depth top does not match simultaneous quote")

    target_units = target_notional_eur / mid
    remaining_units = target_units
    filled_units = 0.0
    executed_value = 0.0
    levels_used = 0
    for _, price, available_units in levels:
        units = min(remaining_units, available_units)
        if units <= 0:
            continue
        filled_units += units
        executed_value += units * price
        remaining_units -= units
        levels_used += 1
        if remaining_units <= 1e-12:
            remaining_units = 0.0
            break
    vwap = executed_value / filled_units if filled_units else None
    best = ask if side == "buy" else bid
    half_spread_bps = abs(best - mid) / mid * 10_000
    impact_bps = None
    total_slippage_bps = None
    if vwap is not None:
        direction = 1 if side == "buy" else -1
        impact_bps = max(0.0, direction * (vwap - best) / mid * 10_000)
        total_slippage_bps = direction * (vwap - mid) / mid * 10_000
    return {
        "side": side,
        "target_notional_eur": target_notional_eur,
        "visible_filled_notional_at_mid_eur": filled_units * mid,
        "unfilled_notional_at_mid_eur": remaining_units * mid,
        "visible_capacity_fraction": filled_units / target_units,
        "levels_used": levels_used,
        "mid": mid,
        "vwap": vwap,
        "half_spread_bps": half_spread_bps,
        "book_impact_bps": impact_bps,
        "total_visible_slippage_bps": total_slippage_bps,
    }


def _analyze_validated_observation(
    observation: Mapping[str, Any],
    *,
    target_notionals_eur: Iterable[float],
) -> list[dict[str, float | int | str | None]]:
    """Measure capacity only after the complete prospective gate has passed."""
    methodology = observation.get("methodology_state") or {}
    collection = observation.get("depth_collection") or {}
    rows = collection.get("rows_observed") or {}
    quote = observation.get("simultaneous_quote")
    depth = observation.get("depth")
    controls = observation.get("controls") or {}
    try:
        component_span = float(collection["observed_component_span_seconds"])
        quote_age = float(quote["quote_age_seconds"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("observation is not eligible for D3 capacity measurement") from None
    if any((
        observation.get("artifact") != "stage2_ibkr_prospective_execution_observation",
        observation.get("venue_scope") not in {"PRIMARY", "SMART"},
        methodology.get("development_observation") is not True,
        methodology.get("blockers") != [],
        collection.get("rows_requested_per_side") != 5,
        rows != {"bid": 5, "ask": 5},
        not isinstance(depth, list) or len(depth) != 10,
        not isinstance(quote, Mapping),
        observation.get("request_errors") != [],
        not math.isfinite(component_span),
        component_span < 0,
        component_span > 2,
        not math.isfinite(quote_age),
        quote_age < 0,
        quote_age > 2,
        controls.get("candidate_admission_granted") is not False,
        controls.get("allocation_approved") is not False,
        controls.get("capital_deployment_authorized") is not False,
        controls.get("orders_authorized") is not False,
        controls.get("trades_authorized") is not False,
    )):
        raise ValueError("observation is not eligible for D3 capacity measurement")
    notionals = tuple(float(value) for value in target_notionals_eur)
    if not notionals:
        raise ValueError("at least one target notional is required")
    return [
        _walk_visible_book(
            quote=quote, depth=depth, side=side, target_notional_eur=notional,
        )
        for notional in notionals
        for side in ("buy", "sell")
    ]


def analyze_private_observation(
    config: ExecutionEvidenceSchedule,
    observation_path: Path,
    *,
    target_notionals_eur: Iterable[float],
) -> list[dict[str, float | int | str | None]]:
    """Authenticate one retained observation before measuring visible capacity."""
    retained = validate_retained_observation(config, observation_path)
    if retained.status != "eligible" or retained.payload is None:
        raise ValueError("observation is not eligible for D3 capacity measurement")
    return _analyze_validated_observation(
        retained.payload, target_notionals_eur=target_notionals_eur,
    )

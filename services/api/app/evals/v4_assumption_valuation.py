# app/evals/v4_assumption_valuation.py
"""V4 assumption-to-price harness.

This is the typed bridge for the next desk architecture: an analyst pod authors
auditable assumptions, deterministic valuation tools price those assumptions,
and PIT scorecards decide which bridge survives. The first implementation is
pure and LLM-free so it can be tested before wiring live collection.
"""
from __future__ import annotations

import math
from typing import Any


MODEL_VERSION = "assumption_priced_targets_v4_skeleton:v1"

SUPPORTED_METHODS = (
    "dcf",
    "residual_income",
    "comps",
    "sotp",
    "scenario_mixture",
    "street_implied",
)
SUPPORTED_DRIVERS = (
    "revenue_cagr",
    "eps_cagr",
    "fcf_margin",
    "ebit_margin",
    "terminal_growth",
    "terminal_multiple",
    "wacc",
    "share_count_change",
)
REQUIRED_PACKET_KEYS = (
    "symbol",
    "anchor",
    "horizon_days",
    "drivers",
    "method_weights",
    "scenarios",
    "substrate_vintages",
    "evidence_refs",
)


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _positive_weight_items(values: dict[str, Any] | None,
                           allowed: tuple[str, ...]) -> list[tuple[str, float]]:
    if not isinstance(values, dict):
        return []
    out = []
    for key, value in values.items():
        if key not in allowed:
            continue
        weight = _safe_float(value)
        if weight is not None and weight > 0:
            out.append((key, weight))
    return out


def normalize_method_weights(weights: dict[str, Any] | None) -> dict[str, float]:
    """Normalize whitelisted method weights; invalid/zero weights are dropped."""
    items = _positive_weight_items(weights, SUPPORTED_METHODS)
    total = sum(weight for _, weight in items)
    if total <= 0:
        return {}
    return {method: weight / total for method, weight in items}


def normalize_probabilities(scenarios: list[dict[str, Any]]) -> list[dict[str, Any]]:
    weighted = []
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        probability = _safe_float(scenario.get("probability"))
        if probability is None or probability <= 0:
            continue
        weighted.append({**scenario, "probability": probability})
    total = sum(float(s["probability"]) for s in weighted)
    if total <= 0:
        return []
    return [{**s, "probability": float(s["probability"]) / total} for s in weighted]


def validate_assumption_packet(packet: dict[str, Any] | None) -> dict[str, Any]:
    """Return validation errors for the analyst-pod assumption packet contract."""
    errors: list[str] = []
    if not isinstance(packet, dict):
        return {"ok": False, "errors": ["packet_not_dict"]}

    for key in REQUIRED_PACKET_KEYS:
        if key not in packet:
            errors.append(f"missing_{key}")

    horizon = _safe_float(packet.get("horizon_days"))
    if horizon is None or horizon <= 0:
        errors.append("invalid_horizon_days")

    drivers = packet.get("drivers")
    if not isinstance(drivers, dict) or not drivers:
        errors.append("missing_drivers")
    elif not any(k in SUPPORTED_DRIVERS for k in drivers):
        errors.append("no_supported_drivers")

    if not normalize_method_weights(packet.get("method_weights")):
        errors.append("no_supported_method_weights")

    scenarios = normalize_probabilities(packet.get("scenarios") or [])
    if not scenarios:
        errors.append("no_positive_probability_scenarios")

    substrate = packet.get("substrate_vintages")
    if not isinstance(substrate, dict) or not substrate:
        errors.append("missing_substrate_vintages")

    evidence = packet.get("evidence_refs")
    if not isinstance(evidence, list) or not evidence:
        errors.append("missing_evidence_refs")

    return {"ok": not errors, "errors": errors}


def street_implied_return_from_target(
    spot: float | None,
    target: float | None,
    horizon_days: int | float = 365,
    *,
    target_horizon_days: int | float = 365,
) -> float | None:
    """Convert a price target into same-horizon implied return.

    Sell-side targets are usually 12-month targets. For shorter PIT horizons we
    scale the 12-month return linearly, matching the scorecard's current Street
    target comparator.
    """
    s = _safe_float(spot)
    t = _safe_float(target)
    horizon = _safe_float(horizon_days)
    target_horizon = _safe_float(target_horizon_days)
    if s in (None, 0) or t is None or horizon is None or target_horizon in (None, 0):
        return None
    return (t / s - 1.0) * horizon / target_horizon


def _scenario_method_price(
    scenario: dict[str, Any],
    method_weights: dict[str, float],
) -> float | None:
    direct = _safe_float(scenario.get("price"))
    if direct is not None:
        return direct

    by_method = scenario.get("price_by_method")
    if not isinstance(by_method, dict):
        return None

    weighted = []
    for method, weight in method_weights.items():
        price = _safe_float(by_method.get(method))
        if price is not None and price > 0:
            weighted.append((price, weight))
    denom = sum(weight for _, weight in weighted)
    if denom <= 0:
        return None
    return sum(price * weight for price, weight in weighted) / denom


def _weighted_quantile(points: list[tuple[float, float]], q: float) -> float | None:
    if not points:
        return None
    threshold = max(0.0, min(1.0, q))
    cumulative = 0.0
    for price, probability in sorted(points, key=lambda x: x[0]):
        cumulative += probability
        if cumulative >= threshold:
            return price
    return sorted(points, key=lambda x: x[0])[-1][0]


def price_assumption_packet(
    packet: dict[str, Any],
    *,
    spot: float,
    street_target: float | None = None,
) -> dict[str, Any]:
    """Deterministically price an analyst packet's scenario/method assumptions."""
    validation = validate_assumption_packet(packet)
    if not validation["ok"]:
        return {"ok": False, "model_version": MODEL_VERSION, **validation}

    weights = normalize_method_weights(packet.get("method_weights"))
    scenarios = normalize_probabilities(packet.get("scenarios") or [])
    priced_scenarios = []
    points = []
    for scenario in scenarios:
        price = _scenario_method_price(scenario, weights)
        if price is None or price <= 0:
            continue
        probability = float(scenario["probability"])
        priced_scenarios.append({
            "name": str(scenario.get("name") or f"scenario_{len(priced_scenarios) + 1}"),
            "probability": probability,
            "price": price,
        })
        points.append((price, probability))

    if not points:
        return {
            "ok": False,
            "model_version": MODEL_VERSION,
            "errors": ["no_priceable_scenarios"],
        }

    mean_price = sum(price * probability for price, probability in points)
    quantiles = {
        "p10": _weighted_quantile(points, 0.10),
        "p50": _weighted_quantile(points, 0.50),
        "p90": _weighted_quantile(points, 0.90),
    }
    p50 = quantiles["p50"]
    implied_return = None if spot == 0 or p50 is None else p50 / float(spot) - 1.0

    return {
        "ok": True,
        "model_version": MODEL_VERSION,
        "symbol": str(packet.get("symbol") or "").upper(),
        "anchor": str(packet.get("anchor") or "")[:10],
        "horizon_days": int(float(packet.get("horizon_days"))),
        "spot": float(spot),
        "quantiles": quantiles,
        "mean_price": mean_price,
        "implied_return": implied_return,
        "method_weights": weights,
        "priced_scenarios": priced_scenarios,
        "drivers": {
            k: v for k, v in (packet.get("drivers") or {}).items()
            if k in SUPPORTED_DRIVERS
        },
        "substrate_vintages": packet.get("substrate_vintages") or {},
        "evidence_refs": packet.get("evidence_refs") or [],
        "street_implied_return": street_implied_return_from_target(
            spot, street_target, packet.get("horizon_days", 365)),
    }

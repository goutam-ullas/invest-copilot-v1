"""Deterministic shadow views for sealed Lead Analyst scenario outputs."""

from __future__ import annotations

import math
from typing import Any, Mapping


VIEW_BAND_PCT = 0.10
AUTHORITY = {
    "research_only": True,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}


def derive_shadow_view(row: Mapping[str, Any]) -> dict[str, Any]:
    target = row.get("target_range")
    price_snapshot = row.get("price_snapshot")
    if not isinstance(target, Mapping) or not isinstance(price_snapshot, Mapping):
        raise ValueError("scenario_or_price_missing")
    probabilities = target.get("probabilities")
    if not isinstance(probabilities, Mapping):
        raise ValueError("scenario_probabilities_missing")
    try:
        spot = float(price_snapshot["price"])
        low = float(target["target_low"])
        base = float(target["target_base"])
        high = float(target["target_high"])
        bear = float(probabilities["bear"])
        base_probability = float(probabilities["base"])
        bull = float(probabilities["bull"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("scenario_numeric_contract_invalid") from exc
    values = (spot, low, base, high, bear, base_probability, bull)
    if not all(math.isfinite(value) for value in values) or spot <= 0:
        raise ValueError("scenario_numeric_contract_invalid")
    if not low <= base <= high:
        raise ValueError("scenario_target_order_invalid")
    if abs(bear + base_probability + bull - 1.0) > 0.02:
        raise ValueError("scenario_probability_sum_invalid")
    expected = bear * low + base_probability * base + bull * high
    expected_return = expected / spot - 1.0
    if expected_return >= VIEW_BAND_PCT:
        derived = "POSITIVE"
    elif expected_return <= -VIEW_BAND_PCT:
        derived = "NEGATIVE"
    else:
        derived = "NEUTRAL"
    original = str(row.get("view") or "").upper()
    return {
        "source_row_id": int(row["id"]),
        "symbol": str(row["symbol"]).upper(),
        "original_view": original,
        "derived_view": derived,
        "view_disagreement": original != derived,
        "spot": spot,
        "expected_price": round(expected, 6),
        "expected_return": round(expected_return, 8),
        "view_band_pct": VIEW_BAND_PCT,
        "scenario_probabilities": {
            "bear": bear, "base": base_probability, "bull": bull,
        },
        "scenario_targets": {"low": low, "base": base, "high": high},
        "shadow_expression": (
            "positive_directional_shadow" if derived == "POSITIVE"
            else "negative_directional_shadow" if derived == "NEGATIVE"
            else "no_action_shadow"
        ),
        "authority": dict(AUTHORITY),
    }


__all__ = ("AUTHORITY", "VIEW_BAND_PCT", "derive_shadow_view")

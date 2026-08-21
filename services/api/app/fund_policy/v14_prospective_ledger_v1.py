"""Validation for V14 append-only prospective methodology entries."""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping


CLAIM_LABELS = (
    "STRUCTURAL_RANGE", "SOURCE_SPECIFIC_MODEL_REFERENCE",
    "MODEL_ENSEMBLE_RANGE", "HISTORICAL_PROXY_STRESS_SCENARIO_SET",
    "STRESS_ENVELOPE", "CALIBRATED_FORECAST",
)


def validate_entry(entry: Mapping[str, Any]) -> None:
    required = {
        "artifact", "forecast_origin", "entry_type", "claim_layers",
        "horizon_maturities", "method_dispositions", "bindings", "authority",
    }
    if set(entry) != required:
        raise ValueError("ledger entry fields differ")
    date.fromisoformat(str(entry["forecast_origin"]))
    layers = entry["claim_layers"]
    if tuple(layers) != CLAIM_LABELS:
        raise ValueError("claim layers must be complete and ordered")
    for label, layer in layers.items():
        if set(layer) != {"status", "permitted_use", "prohibited_use"}:
            raise ValueError(f"claim layer fields differ: {label}")
        if not isinstance(layer["permitted_use"], list) or not isinstance(layer["prohibited_use"], list):
            raise ValueError("claim uses must be lists")
    maturities = entry["horizon_maturities"]
    if tuple(maturities) != ("12_month", "24_month", "36_month"):
        raise ValueError("horizon maturity keys differ")
    if not all(date.fromisoformat(str(value)) > date.fromisoformat(str(entry["forecast_origin"])) for value in maturities.values()):
        raise ValueError("maturities must follow the origin")
    authority = entry["authority"]
    if set(authority) != {"selection", "allocation", "deployment", "orders", "trades"} or any(authority.values()):
        raise ValueError("ledger entry carries portfolio authority")
    if not entry["bindings"] or any(len(str(value)) != 64 for value in entry["bindings"].values()):
        raise ValueError("bindings are invalid")


__all__ = ("CLAIM_LABELS", "validate_entry")

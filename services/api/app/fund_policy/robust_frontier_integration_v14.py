"""Pure integration helpers for the V14 robust frontier kit."""

from __future__ import annotations

import math
from typing import Mapping


POINTS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")


def weighted_return(weights: Mapping[str, float], sleeve_returns: Mapping[str, float]) -> float:
    if set(weights) != set(sleeve_returns):
        raise ValueError("weight and return sleeves differ")
    if not math.isclose(sum(float(value) for value in weights.values()), 1.0, abs_tol=1e-12):
        raise ValueError("weights do not sum to one")
    if any(not math.isfinite(float(value)) for value in (*weights.values(), *sleeve_returns.values())):
        raise ValueError("frontier input is nonfinite")
    return sum(float(weights[sleeve]) * float(sleeve_returns[sleeve]) for sleeve in weights)


def stress_span(point_result: Mapping[str, object]) -> dict[str, float]:
    values = [
        float(point_result["NOMINAL_BOND_SCENARIO"]["cumulative_real_return"]),
        float(point_result["ZERO_REAL_PRINCIPAL_SCENARIO"]["cumulative_real_return"]),
    ]
    return {"minimum": min(values), "maximum": max(values), "scenario_spread": max(values) - min(values)}


def validate_point_set(points: Mapping[str, object]) -> None:
    if tuple(points) != POINTS:
        raise ValueError("frontier point set or order differs")


__all__ = ("POINTS", "stress_span", "validate_point_set", "weighted_return")

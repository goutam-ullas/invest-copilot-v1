"""Outcome-blind D5 global-equity factor satellite dose grid."""

from __future__ import annotations

import hashlib
import json
import math
from fractions import Fraction
from numbers import Real
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.fund_policy import v6_frontier_decision_kit as weight_source


POINT_IDS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
SLEEVE_IDS = (
    "global_equity",
    "nominal_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "cash",
)
FACTOR_CLASSES = (
    "qv_long_only",
    "global_small_value",
    "global_multifactor",
    "global_momentum",
)
DOSE_BPS = tuple(range(0, 5001, 500))
NONZERO_DOSE_BPS = DOSE_BPS[1:]
EXPECTED_CANDIDATE_CELLS = len(POINT_IDS) * len(FACTOR_CLASSES) * len(NONZERO_DOSE_BPS)
EXPECTED_BASELINE_CELLS = len(POINT_IDS)
BASE_WEIGHT_SOURCE_PATH = "services/api/app/fund_policy/v6_frontier_decision_kit.py"
BASE_WEIGHT_SOURCE_SHA256 = "2a3b8798d7a0cae5594f1fc2ccc4cb408ebe445fcc92e363157c1ecda7f82eeb"

AUTHORITY = {
    "product_selection": False,
    "outcome_access": False,
    "candidate_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "automatic_portfolio_use": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _weights(value: Mapping[str, Any], label: str) -> dict[str, float]:
    if not isinstance(value, Mapping) or tuple(value) != SLEEVE_IDS:
        raise ValueError(f"{label} must contain the exact ordered six-sleeve set")
    clean = {sleeve: _number(value[sleeve], f"{label}.{sleeve}") for sleeve in SLEEVE_IDS}
    if any(weight < 0 for weight in clean.values()):
        raise ValueError(f"{label} must be long-only")
    if not math.isclose(sum(clean.values()), 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError(f"{label} must sum to one")
    return clean


def validate_base_frontier(base_weights: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    if not isinstance(base_weights, Mapping) or tuple(base_weights) != POINT_IDS:
        raise ValueError("base frontier must contain the exact ordered seven points")
    return {point: _weights(base_weights[point], f"base_weights.{point}") for point in POINT_IDS}


def load_frozen_base_frontier(repo_root: Path) -> tuple[dict[str, dict[str, float]], dict[str, str]]:
    """Load only frozen rational weight declarations from a hard-bound code source."""

    if not isinstance(repo_root, Path):
        raise ValueError("repo_root must be a Path")
    source = repo_root / BASE_WEIGHT_SOURCE_PATH
    if hashlib.sha256(source.read_bytes()).hexdigest() != BASE_WEIGHT_SOURCE_SHA256:
        raise ValueError("hard-bound weight source hash differs")
    if tuple(weight_source.POINT_IDS) != POINT_IDS or tuple(weight_source.SLEEVE_ORDER) != SLEEVE_IDS:
        raise ValueError("hard-bound weight source identities differ")
    if tuple(weight_source.RATIONAL_WEIGHT_STRINGS) != POINT_IDS:
        raise ValueError("hard-bound rational weight point order differs")
    base: dict[str, dict[str, float]] = {}
    for point in POINT_IDS:
        raw = weight_source.RATIONAL_WEIGHT_STRINGS[point]
        if not isinstance(raw, tuple) or len(raw) != len(SLEEVE_IDS):
            raise ValueError("hard-bound rational weight row differs")
        fractions = tuple(Fraction(value) for value in raw)
        if sum(fractions, Fraction(0, 1)) != Fraction(1, 1) or any(value < 0 for value in fractions):
            raise ValueError("hard-bound rational weights are invalid")
        base[point] = dict(zip(SLEEVE_IDS, map(float, fractions), strict=True))
    return validate_base_frontier(base), {
        "path": BASE_WEIGHT_SOURCE_PATH,
        "sha256": BASE_WEIGHT_SOURCE_SHA256,
        "field": "RATIONAL_WEIGHT_STRINGS",
    }


def _validate_factor_classes(factor_classes: Sequence[str]) -> tuple[str, ...]:
    if isinstance(factor_classes, (str, bytes)) or tuple(factor_classes) != FACTOR_CLASSES:
        raise ValueError("factor classes must match the frozen ordered family")
    return tuple(factor_classes)


def _validate_doses(dose_bps: Sequence[int]) -> tuple[int, ...]:
    if isinstance(dose_bps, (str, bytes)) or tuple(dose_bps) != DOSE_BPS:
        raise ValueError("dose ladder must be 0 through 50 percent in five-point steps")
    if any(isinstance(dose, bool) or not isinstance(dose, int) for dose in dose_bps):
        raise ValueError("dose ladder must use integer basis points")
    return tuple(dose_bps)


def apply_equity_factor_dose(
    base_weights: Mapping[str, Any],
    *,
    factor_class: str,
    dose_bps: int,
) -> dict[str, float]:
    """Replace a fraction of global equity while preserving total equity and NAV."""

    clean = _weights(base_weights, "base_weights")
    if factor_class not in FACTOR_CLASSES:
        raise ValueError("factor class is outside the frozen family")
    if isinstance(dose_bps, bool) or not isinstance(dose_bps, int) or dose_bps not in NONZERO_DOSE_BPS:
        raise ValueError("candidate dose must be 5 through 50 percent in five-point steps")
    dose = dose_bps / 10_000.0
    original_equity = clean["global_equity"]
    satellite = original_equity * dose
    shifted: dict[str, float] = {
        "global_equity": original_equity - satellite,
        "nominal_bonds": clean["nominal_bonds"],
        "inflation_linked_bonds": clean["inflation_linked_bonds"],
        "gold": clean["gold"],
        "broad_commodities": clean["broad_commodities"],
        "cash": clean["cash"],
        factor_class: satellite,
    }
    if any(weight < -1e-12 for weight in shifted.values()):
        raise ValueError("factor funding produced a negative weight")
    if not math.isclose(shifted["global_equity"] + shifted[factor_class], original_equity, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError("factor funding changed total global-equity exposure")
    if not math.isclose(sum(shifted.values()), 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError("factor-funded weights do not sum to one")
    return shifted


def build_outcome_blind_inventory(
    *,
    repo_root: Path,
    factor_classes: Sequence[str] = FACTOR_CLASSES,
    dose_bps: Sequence[int] = DOSE_BPS,
) -> dict[str, Any]:
    """Build the complete held grid without accepting any candidate outcomes."""

    clean, base_frontier_binding = load_frozen_base_frontier(repo_root)
    factors = _validate_factor_classes(factor_classes)
    doses = _validate_doses(dose_bps)
    source_path = base_frontier_binding["path"]
    source_sha256 = base_frontier_binding["sha256"]
    source_field = base_frontier_binding["field"]
    baseline_cells = {
        point: {
            "cell_id": f"BASELINE|{point}|D0000",
            "point_id": point,
            "dose_bps_of_global_equity": 0,
            "weights": clean[point],
            "status": "BASELINE_NO_CANDIDATE_OUTCOME",
        }
        for point in POINT_IDS
    }
    candidate_cells: dict[str, Any] = {}
    for factor in factors:
        for dose in doses[1:]:
            for point in POINT_IDS:
                cell_id = f"{factor}|{point}|D{dose:04d}"
                shifted = apply_equity_factor_dose(clean[point], factor_class=factor, dose_bps=dose)
                candidate_cells[cell_id] = {
                    "cell_id": cell_id,
                    "factor_class": factor,
                    "point_id": point,
                    "dose_bps_of_global_equity": dose,
                    "satellite_nav_weight": shifted[factor],
                    "residual_broad_global_equity_nav_weight": shifted["global_equity"],
                    "weights": shifted,
                    "status": "HELD_NO_OUTCOME_ACCESS",
                }
    if len(candidate_cells) != EXPECTED_CANDIDATE_CELLS:
        raise ValueError("candidate grid cardinality differs")
    if len(baseline_cells) != EXPECTED_BASELINE_CELLS:
        raise ValueError("baseline grid cardinality differs")
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "artifact": "d5_factor_satellite_dose_outcome_blind_inventory",
        "program_id": "d5_factor_satellite_dose:v1",
        "point_order": list(POINT_IDS),
        "factor_class_order": list(factors),
        "dose_bps_order": list(doses),
        "funding_rule": "REPLACE_SAME_FRACTION_OF_GLOBAL_EQUITY_ONLY",
        "base_frontier_binding": {
            "path": source_path,
            "sha256": source_sha256,
            "field": source_field,
        },
        "candidate_class_status": {factor: "CLASS_ONLY_NOT_SELECTED" for factor in factors},
        "baseline_cell_count": len(baseline_cells),
        "candidate_cell_count": len(candidate_cells),
        "total_cell_count": len(baseline_cells) + len(candidate_cells),
        "baseline_cells": baseline_cells,
        "candidate_cells": candidate_cells,
        "authority": dict(AUTHORITY),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    payload["content_sha256"] = hashlib.sha256(encoded).hexdigest()
    return payload

"""Pure construction and validation for the V6 modern seven-point ledger."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import json
import math
import re
from typing import Any, Mapping, Sequence

import numpy as np

from app.fund_policy import canonical_strategic_runtime_v5 as runtime


POINT_IDS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
_RATIONAL_WEIGHTS = {
    "R04": ((2, 13), (12, 65), (6, 65), (4, 65), (2, 65), (31, 65)),
    "R06": ((3, 13), (18, 65), (9, 65), (6, 65), (3, 65), (14, 65)),
    "R08": ((23, 60), (7, 30), (7, 60), (1, 10), (1, 20), (7, 60)),
    "R10": ((119, 220), (39, 220), (17, 220), (17, 220), (1, 20), (17, 220)),
    "R12": ((27, 40), (17, 120), (1, 24), (1, 20), (1, 24), (1, 20)),
    "R14": ((31, 40), (13, 120), (1, 120), (1, 20), (1, 120), (1, 20)),
    "R16": ((13, 15), (1, 15), (0, 1), (1, 30), (0, 1), (1, 30)),
}
POINT_WEIGHTS = {
    point: tuple(float(numerator) / float(denominator) for numerator, denominator in fractions)
    for point, fractions in _RATIONAL_WEIGHTS.items()
}
ORIGINS = runtime.CANONICAL_MONTHS[60:]
EXPECTED_PATH_RECORDS = len(POINT_IDS) * runtime.CANONICAL_VARIANT_COUNT
_DECIMAL_12_RE = re.compile(r"-?(0|[1-9][0-9]*)\.[0-9]{12}")
_PATH_KEYS = {
    "completed_origin_count", "failure_origin", "failure_reason", "fund_returns",
    "point_id", "target_weights", "trading_costs", "turnovers", "variant_id",
}


class V6ModernSevenPointError(ValueError):
    pass


@dataclass(frozen=True)
class V6ModernLedger:
    manifest: dict[str, Any]
    path_records: tuple[dict[str, Any], ...]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise V6ModernSevenPointError(message)


def _canonical_decimal(value: float) -> str:
    return runtime.canonical_decimal_12(value)


def _decimal_value(value: Any, *, nonnegative: bool = False) -> Decimal:
    _require(type(value) is str and _DECIMAL_12_RE.fullmatch(value) is not None, "numeric text differs")
    parsed = Decimal(value)
    _require(parsed.is_finite() and runtime.canonical_decimal_12(parsed) == value, "numeric text differs")
    if nonnegative:
        _require(parsed >= 0, "numeric value is negative")
    return parsed


def _weights(value: Sequence[float], name: str) -> np.ndarray:
    result = np.asarray(value, dtype=np.float64)
    _require(result.shape == (6,) and np.isfinite(result).all(), f"{name} differs")
    _require((result >= 0).all() and abs(float(result.sum()) - 1.0) <= 1e-12, f"{name} differs")
    return result


def target_decision(
    target_weights: Sequence[float],
    pretrade_weights: Sequence[float],
    month: str,
    *,
    first_origin: bool = False,
) -> runtime.StaticDecision:
    """Apply the inherited January-plus-drift-band rule to an arbitrary fixed target."""

    target = _weights(target_weights, "target weights")
    pretrade = _weights(pretrade_weights, "pretrade weights")
    _require(month in runtime.CANONICAL_MONTHS, "month differs")
    if first_origin:
        _require(month == ORIGINS[0] and np.allclose(pretrade, target, rtol=0, atol=1e-12), "first origin differs")
        return runtime.StaticDecision(True, False, False, tuple(target), 0.0, 0.0, None)
    drift = tuple(
        abs(Decimal(_canonical_decimal(value)) - Decimal(_canonical_decimal(anchor)))
        for value, anchor in zip(pretrade, target, strict=True)
    )
    triggered = month.endswith("-01") or any(
        distance > Decimal("0.02")
        and (distance / Decimal(_canonical_decimal(target[index])) > Decimal("0.20") if target[index] > 0 else True)
        for index, distance in enumerate(drift)
    )
    if not triggered:
        return runtime.StaticDecision(True, False, False, tuple(float(value) for value in pretrade), 0.0, 0.0, None)
    turnover = 0.5 * float(np.abs(target - pretrade).sum())
    if turnover > float(runtime.TURNOVER_CEILING):
        return runtime.StaticDecision(False, True, False, tuple(target), turnover, 0.0, "static_per_rebalance_turnover_breach")
    cost = runtime.trading_cost_fraction(target, pretrade, cost_multiplier=1.0, fx_sensitivity=False)
    return runtime.StaticDecision(True, True, True, tuple(target), turnover, cost, None)


def execute_path(
    point_id: str,
    variant_id: str,
    origins: Sequence[str],
    sleeve_returns: Sequence[Sequence[float]],
) -> dict[str, Any]:
    _require(point_id in POINT_IDS and type(variant_id) is str and bool(variant_id), "path identity differs")
    _require(tuple(origins) == ORIGINS[: len(origins)] and len(origins) == len(sleeve_returns), "path origins differ")
    target = POINT_WEIGHTS[point_id]
    pretrade = target
    record: dict[str, Any] = {
        "completed_origin_count": 0,
        "failure_origin": None,
        "failure_reason": None,
        "fund_returns": [],
        "point_id": point_id,
        "target_weights": [],
        "trading_costs": [],
        "turnovers": [],
        "variant_id": variant_id,
    }
    for index, (origin, returns) in enumerate(zip(origins, sleeve_returns, strict=True)):
        decision = target_decision(target, pretrade, origin, first_origin=index == 0)
        if not decision.eligible:
            record["failure_origin"] = origin
            record["failure_reason"] = decision.failure_reason
            break
        recurrence = runtime.apply_recurrence(
            decision.target_weights,
            pretrade,
            returns,
            cost_multiplier=1.0,
            fx_sensitivity=False,
        )
        _require(abs(decision.trading_cost - recurrence.trading_cost) <= 5e-13, "cost recurrence differs")
        record["target_weights"].append([_canonical_decimal(value) for value in decision.target_weights])
        record["fund_returns"].append(_canonical_decimal(recurrence.fund_return))
        record["trading_costs"].append(_canonical_decimal(recurrence.trading_cost))
        record["turnovers"].append(_canonical_decimal(decision.turnover))
        record["completed_origin_count"] += 1
        pretrade = recurrence.next_pretrade_weights
    return record


def _validate_canonical_panel(panel: runtime.AdaptedPanel) -> None:
    _require(type(panel) is runtime.AdaptedPanel, "panel type differs")
    _require(panel.dataset_kind == "value_blind_canonical_panel", "panel kind differs")
    _require(panel.dataset_id == runtime.PRIVATE_PANEL_SHA256, "panel identity differs")
    _require(panel.variant_ids == runtime.CANONICAL_VARIANT_IDS, "variant identities differ")
    _require(panel.months == runtime.CANONICAL_MONTHS and panel.sleeve_order == runtime.POLICY_SLEEVES, "panel axes differ")
    _require(
        isinstance(panel.returns, np.ndarray)
        and panel.returns.dtype == np.float64
        and panel.returns.shape == runtime.CANONICAL_SHAPE
        and not panel.returns.flags.writeable
        and np.isfinite(panel.returns).all()
        and (panel.returns > -1).all(),
        "panel values differ",
    )


def execute(panel: runtime.AdaptedPanel) -> V6ModernLedger:
    _validate_canonical_panel(panel)
    records = tuple(
        execute_path(point, variant, ORIGINS, panel.returns[variant_index, 60:])
        for point in POINT_IDS
        for variant_index, variant in enumerate(runtime.CANONICAL_VARIANT_IDS)
    )
    ledger = V6ModernLedger(
        manifest={
            "artifact": "v6_modern_seven_point_ledger",
            "candidate_ids": list(POINT_IDS),
            "expected_path_records": EXPECTED_PATH_RECORDS,
            "input_hashes": {
                "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
                "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
            },
            "origins": list(ORIGINS),
            "schema_version": "1.0",
            "sleeve_order": list(runtime.POLICY_SLEEVES),
            "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
            "weight_fractions": {
                point: [f"{numerator}/{denominator}" for numerator, denominator in _RATIONAL_WEIGHTS[point]]
                for point in POINT_IDS
            },
        },
        path_records=records,
    )
    validate_ledger(ledger)
    return ledger


def validate_ledger(ledger: V6ModernLedger) -> None:
    _require(type(ledger) is V6ModernLedger, "ledger type differs")
    manifest = ledger.manifest
    _require(
        type(manifest) is dict
        and manifest.get("artifact") == "v6_modern_seven_point_ledger"
        and manifest.get("schema_version") == "1.0"
        and manifest.get("candidate_ids") == list(POINT_IDS)
        and manifest.get("expected_path_records") == EXPECTED_PATH_RECORDS
        and manifest.get("origins") == list(ORIGINS)
        and manifest.get("sleeve_order") == list(runtime.POLICY_SLEEVES)
        and manifest.get("variant_ids") == list(runtime.CANONICAL_VARIANT_IDS)
        and manifest.get("input_hashes") == {
            "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
            "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
        },
        "ledger manifest differs",
    )
    expected_fractions = {
        point: [f"{numerator}/{denominator}" for numerator, denominator in _RATIONAL_WEIGHTS[point]]
        for point in POINT_IDS
    }
    _require(manifest.get("weight_fractions") == expected_fractions, "weight fractions differ")
    _require(type(ledger.path_records) is tuple and len(ledger.path_records) == EXPECTED_PATH_RECORDS, "path count differs")
    index = 0
    for point in POINT_IDS:
        for variant in runtime.CANONICAL_VARIANT_IDS:
            record = ledger.path_records[index]
            index += 1
            _require(type(record) is dict and set(record) == _PATH_KEYS, "path schema differs")
            _require(record["point_id"] == point and record["variant_id"] == variant, "path order differs")
            completed = record["completed_origin_count"]
            _require(type(completed) is int and 0 <= completed <= len(ORIGINS), "completion count differs")
            for key in ("fund_returns", "target_weights", "trading_costs", "turnovers"):
                _require(type(record[key]) is list and len(record[key]) == completed, "path array length differs")
            for weights in record["target_weights"]:
                _require(type(weights) is list and len(weights) == 6, "target weight dimension differs")
                parsed = [_decimal_value(value, nonnegative=True) for value in weights]
                _require(abs(sum(parsed) - Decimal(1)) <= Decimal("0.000000000004"), "serialized weights differ")
            for value in record["fund_returns"]:
                _require(_decimal_value(value) > -1, "fund return differs")
            for key in ("trading_costs", "turnovers"):
                for value in record[key]:
                    _decimal_value(value, nonnegative=True)
            if completed == len(ORIGINS):
                _require(record["failure_origin"] is None and record["failure_reason"] is None, "complete path failure differs")
            else:
                _require(
                    record["failure_origin"] == ORIGINS[completed]
                    and record["failure_reason"] == "static_per_rebalance_turnover_breach",
                    "incomplete path failure differs",
                )


def completion_counts(ledger: V6ModernLedger) -> dict[str, int]:
    validate_ledger(ledger)
    return {
        point: sum(
            record["completed_origin_count"] == len(ORIGINS)
            for record in ledger.path_records[index * runtime.CANONICAL_VARIANT_COUNT:(index + 1) * runtime.CANONICAL_VARIANT_COUNT]
        )
        for index, point in enumerate(POINT_IDS)
    }


def canonical_ledger_bytes(ledger: V6ModernLedger) -> bytes:
    validate_ledger(ledger)
    rows = [ledger.manifest, *ledger.path_records]
    return b"".join(
        (json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")
        for row in rows
    )


def parse_ledger_bytes(raw: bytes) -> V6ModernLedger:
    _require(type(raw) is bytes and raw.endswith(b"\n"), "ledger bytes differ")
    try:
        rows = [json.loads(line) for line in raw.splitlines()]
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise V6ModernSevenPointError("ledger bytes differ") from exc
    _require(len(rows) == EXPECTED_PATH_RECORDS + 1, "serialized row count differs")
    ledger = V6ModernLedger(rows[0], tuple(rows[1:]))
    validate_ledger(ledger)
    _require(canonical_ledger_bytes(ledger) == raw, "ledger serialization is noncanonical")
    return ledger


__all__ = (
    "EXPECTED_PATH_RECORDS", "ORIGINS", "POINT_IDS", "POINT_WEIGHTS",
    "V6ModernLedger", "V6ModernSevenPointError", "canonical_ledger_bytes",
    "completion_counts", "execute", "execute_path", "parse_ledger_bytes",
    "target_decision", "validate_ledger",
)

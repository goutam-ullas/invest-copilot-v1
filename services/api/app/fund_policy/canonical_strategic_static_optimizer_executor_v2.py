"""V2 persistence successor for the unchanged canonical strategic execution."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v1 as v1


class CanonicalStrategicStaticOptimizerExecutorV2Error(ValueError):
    """The V2 ledger or serialization invariants differ from contract."""


DESIGN_TIERS = v1.DESIGN_TIERS
STATIC_CANDIDATE_IDS = v1.STATIC_CANDIDATE_IDS
OPTIMIZER_CANDIDATE_IDS = v1.OPTIMIZER_CANDIDATE_IDS
CANDIDATE_IDS = v1.CANDIDATE_IDS
ORIGINS = v1.ORIGINS
EXPECTED_PATH_RECORDS = v1.EXPECTED_PATH_RECORDS
SERIALIZED_WEIGHT_SUM_TOLERANCE = Decimal("0.000000000004")

_PATH_KEYS = {
    "candidate_id", "completed_origin_count", "failure_origin", "failure_reason",
    "feasible_candidates", "fund_returns", "kind", "objectives",
    "target_weight_units", "target_weights", "tier", "trading_costs", "turnovers",
    "variant_id",
}
_MANIFEST_KEYS = {
    "artifact", "candidate_ids", "expected_path_records", "input_hashes", "origins",
    "protocol_hashes", "schema_version", "sleeve_order", "variant_ids",
}
_DECIMAL_12_RE = re.compile(r"-?(0|[1-9][0-9]*)\.[0-9]{12}")


@dataclass(frozen=True)
class StaticOptimizerLedgerV2:
    manifest: dict[str, Any]
    path_records: tuple[dict[str, Any], ...]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalStrategicStaticOptimizerExecutorV2Error(message)


def build_manifest(panel: runtime.AdaptedPanel) -> dict[str, Any]:
    """Build the V2 manifest after unchanged canonical panel validation."""

    v1._canonical_panel(panel)
    return {
        "artifact": "canonical_strategic_static_optimizer_primary_ledger_v2_manifest",
        "candidate_ids": list(CANDIDATE_IDS),
        "expected_path_records": EXPECTED_PATH_RECORDS,
        "input_hashes": {
            "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
            "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
        },
        "origins": list(ORIGINS),
        "protocol_hashes": dict(runtime.PROTOCOL_HASHES),
        "schema_version": "2.0",
        "sleeve_order": list(runtime.POLICY_SLEEVES),
        "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
    }


def _canonical_decimal(value: Any, *, name: str, minimum: Decimal | None = None) -> Decimal:
    _require(
        type(value) is str and _DECIMAL_12_RE.fullmatch(value) is not None,
        f"{name} is not canonical decimal text",
    )
    parsed = Decimal(value)
    _require(
        parsed.is_finite() and runtime.canonical_decimal_12(parsed) == value,
        f"{name} differs from canonical decimal text",
    )
    if minimum is not None:
        _require(parsed >= minimum, f"{name} is below its minimum")
    return parsed


def _validate_path_record(record: Mapping[str, Any], candidate_id: str, variant_id: str) -> None:
    _require(type(record) is dict and set(record) == _PATH_KEYS, "path record schema differs")
    prefix, tier = candidate_id.split("__", 1)
    expected_kind = "static_anchor" if prefix == "static" else "robust_optimizer"
    _require(
        record["candidate_id"] == candidate_id
        and record["kind"] == expected_kind
        and record["tier"] == tier
        and record["variant_id"] == variant_id,
        "path record identity or order differs",
    )
    completed = record["completed_origin_count"]
    _require(type(completed) is int and 0 <= completed <= len(ORIGINS), "completed-origin count differs")
    common_arrays = ("fund_returns", "target_weights", "trading_costs", "turnovers")
    _require(
        all(type(record[key]) is list and len(record[key]) == completed for key in common_arrays),
        "common path array lengths differ",
    )
    for weights in record["target_weights"]:
        _require(type(weights) is list and len(weights) == 6, "target-weight vector differs")
        parsed = [
            _canonical_decimal(value, name="target weight", minimum=Decimal(0))
            for value in weights
        ]
        _require(
            abs(sum(parsed) - Decimal("1.000000000000"))
            <= SERIALIZED_WEIGHT_SUM_TOLERANCE,
            "serialized target weights exceed V2 sum tolerance",
        )
    for value in record["fund_returns"]:
        _require(
            _canonical_decimal(value, name="fund return") > Decimal(-1),
            "fund return is not greater than minus one",
        )
    for key in ("trading_costs", "turnovers"):
        for value in record[key]:
            _canonical_decimal(value, name=key, minimum=Decimal(0))
    if completed == len(ORIGINS):
        _require(
            record["failure_origin"] is None and record["failure_reason"] is None,
            "complete path has failure fields",
        )
    else:
        _require(record["failure_origin"] == ORIGINS[completed], "failure origin differs")
        expected_reason = (
            "static_per_rebalance_turnover_breach"
            if expected_kind == "static_anchor"
            else "optimizer_origin_infeasible"
        )
        _require(record["failure_reason"] == expected_reason, "path failure reason differs")
    if expected_kind == "static_anchor":
        _require(
            record["target_weight_units"] is None
            and record["objectives"] is None
            and record["feasible_candidates"] is None,
            "static path contains optimizer fields",
        )
        return
    optimizer_arrays = ("target_weight_units", "objectives", "feasible_candidates")
    _require(
        all(type(record[key]) is list and len(record[key]) == completed for key in optimizer_arrays),
        "optimizer path array lengths differ",
    )
    for index, units in enumerate(record["target_weight_units"]):
        _require(
            type(units) is list
            and len(units) == 6
            and all(type(unit) is int for unit in units)
            and tuple(units) in runtime.grid_weight_units(),
            "optimizer weight units differ",
        )
        expected = [
            runtime.canonical_decimal_12(Decimal(unit) * runtime.GRID_STEP)
            for unit in units
        ]
        _require(
            record["target_weights"][index] == expected,
            "optimizer units do not map to target weights",
        )
    for value in record["objectives"]:
        _canonical_decimal(value, name="optimizer objective")
    _require(
        all(
            type(value) is int and 1 <= value <= runtime.GRID_CANDIDATE_COUNT
            for value in record["feasible_candidates"]
        ),
        "optimizer feasible counts differ",
    )


def validate_ledger(ledger: StaticOptimizerLedgerV2) -> None:
    """Independently validate the complete V2 ledger and fixed record order."""

    _require(type(ledger) is StaticOptimizerLedgerV2, "V2 ledger type differs")
    expected_manifest = {
        "artifact": "canonical_strategic_static_optimizer_primary_ledger_v2_manifest",
        "candidate_ids": list(CANDIDATE_IDS),
        "expected_path_records": EXPECTED_PATH_RECORDS,
        "input_hashes": {
            "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
            "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
        },
        "origins": list(ORIGINS),
        "protocol_hashes": dict(runtime.PROTOCOL_HASHES),
        "schema_version": "2.0",
        "sleeve_order": list(runtime.POLICY_SLEEVES),
        "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
    }
    _require(
        type(ledger.manifest) is dict
        and set(ledger.manifest) == _MANIFEST_KEYS
        and ledger.manifest == expected_manifest,
        "V2 ledger manifest differs",
    )
    _require(
        type(ledger.path_records) is tuple
        and len(ledger.path_records) == EXPECTED_PATH_RECORDS,
        "V2 ledger path count differs",
    )
    index = 0
    for candidate_id in CANDIDATE_IDS:
        for variant_id in runtime.CANONICAL_VARIANT_IDS:
            _validate_path_record(ledger.path_records[index], candidate_id, variant_id)
            index += 1


def canonical_ledger_bytes(ledger: StaticOptimizerLedgerV2) -> bytes:
    """Independently serialize exact V2 canonical JSONL."""

    validate_ledger(ledger)
    try:
        return b"".join(
            json.dumps(
                value,
                allow_nan=False,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii")
            + b"\n"
            for value in (ledger.manifest, *ledger.path_records)
        )
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalStrategicStaticOptimizerExecutorV2Error(
            "V2 ledger serialization failed"
        ) from exc


def parse_canonical_ledger_bytes(raw: bytes) -> StaticOptimizerLedgerV2:
    """Independently parse and authenticate canonical V2 JSONL bytes."""

    _require(
        type(raw) is bytes and raw.endswith(b"\n") and b"\r" not in raw,
        "V2 ledger framing differs",
    )
    lines = raw.splitlines(keepends=True)
    _require(len(lines) == EXPECTED_PATH_RECORDS + 1, "V2 ledger line count differs")
    values: list[Any] = []
    for line in lines:
        try:
            value = json.loads(line)
            canonical = json.dumps(
                value,
                allow_nan=False,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii") + b"\n"
        except (
            UnicodeDecodeError,
            json.JSONDecodeError,
            TypeError,
            ValueError,
            UnicodeEncodeError,
        ) as exc:
            raise CanonicalStrategicStaticOptimizerExecutorV2Error(
                "V2 ledger JSON differs"
            ) from exc
        _require(line == canonical, "V2 ledger line serialization differs")
        values.append(value)
    ledger = StaticOptimizerLedgerV2(values[0], tuple(values[1:]))
    validate_ledger(ledger)
    return ledger


def completion_summary(
    ledger: StaticOptimizerLedgerV2,
) -> tuple[dict[str, dict[str, int]], dict[str, str | None]]:
    """Independently derive the V2 value-free completion summary."""

    validate_ledger(ledger)
    summary: dict[str, dict[str, int]] = {}
    failures: dict[str, str | None] = {}
    for candidate_index, candidate_id in enumerate(CANDIDATE_IDS):
        start = candidate_index * runtime.CANONICAL_VARIANT_COUNT
        paths = ledger.path_records[start : start + runtime.CANONICAL_VARIANT_COUNT]
        complete = sum(path["completed_origin_count"] == len(ORIGINS) for path in paths)
        origins = [path["failure_origin"] for path in paths if path["failure_origin"] is not None]
        summary[candidate_id] = {
            "complete": complete,
            "ineligible": runtime.CANONICAL_VARIANT_COUNT - complete,
        }
        failures[candidate_id] = min(origins) if origins else None
    return summary, failures


def execute_static_optimizer(panel: runtime.AdaptedPanel) -> StaticOptimizerLedgerV2:
    """Reuse only V1 component execution, then apply independent V2 persistence rules."""

    manifest = build_manifest(panel)
    records: list[dict[str, Any]] = []
    for tier in DESIGN_TIERS:
        records.extend(
            v1._execute_static_path(panel, variant_index, tier)
            for variant_index in range(runtime.CANONICAL_VARIANT_COUNT)
        )
    optimizer_by_tier: dict[str, list[dict[str, Any]]] = {
        tier: [] for tier in DESIGN_TIERS
    }
    for variant_index in range(runtime.CANONICAL_VARIANT_COUNT):
        variant_records = v1._execute_optimizer_variant_paths(panel, variant_index)
        for tier in DESIGN_TIERS:
            optimizer_by_tier[tier].append(variant_records[tier])
    for tier in DESIGN_TIERS:
        records.extend(optimizer_by_tier[tier])
    ledger = StaticOptimizerLedgerV2(manifest, tuple(records))
    validate_ledger(ledger)
    return ledger


__all__ = (
    "CANDIDATE_IDS",
    "CanonicalStrategicStaticOptimizerExecutorV2Error",
    "DESIGN_TIERS",
    "EXPECTED_PATH_RECORDS",
    "OPTIMIZER_CANDIDATE_IDS",
    "ORIGINS",
    "SERIALIZED_WEIGHT_SUM_TOLERANCE",
    "STATIC_CANDIDATE_IDS",
    "StaticOptimizerLedgerV2",
    "build_manifest",
    "canonical_ledger_bytes",
    "completion_summary",
    "execute_static_optimizer",
    "parse_canonical_ledger_bytes",
    "validate_ledger",
)

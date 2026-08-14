"""Pure canonical static and robust-optimizer primary ledger construction.

The module accepts only an already authenticated in-memory ``AdaptedPanel`` for
canonical execution.  It has no file, environment, database, network, or process
surface; persistence and run-state orchestration belong to the governed runner.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Any, Mapping, Sequence

import numpy as np

from app.fund_policy import canonical_strategic_runtime_v5 as runtime


class CanonicalStrategicStaticOptimizerExecutorV1Error(ValueError):
    """Raised when an executor or ledger invariant differs from the contract."""


DESIGN_TIERS = tuple(runtime.ANCHORS)
STATIC_CANDIDATE_IDS = tuple(f"static__{tier}" for tier in DESIGN_TIERS)
OPTIMIZER_CANDIDATE_IDS = tuple(f"optimizer__{tier}" for tier in DESIGN_TIERS)
CANDIDATE_IDS = STATIC_CANDIDATE_IDS + OPTIMIZER_CANDIDATE_IDS
ORIGINS = runtime.CANONICAL_MONTHS[60:]
EXPECTED_PATH_RECORDS = len(CANDIDATE_IDS) * runtime.CANONICAL_VARIANT_COUNT

_PATH_KEYS = {
    "candidate_id",
    "completed_origin_count",
    "failure_origin",
    "failure_reason",
    "feasible_candidates",
    "fund_returns",
    "kind",
    "objectives",
    "target_weight_units",
    "target_weights",
    "tier",
    "trading_costs",
    "turnovers",
    "variant_id",
}
_MANIFEST_KEYS = {
    "artifact",
    "candidate_ids",
    "expected_path_records",
    "input_hashes",
    "origins",
    "protocol_hashes",
    "schema_version",
    "sleeve_order",
    "variant_ids",
}
_DECIMAL_12_RE = re.compile(r"-?(0|[1-9][0-9]*)\.[0-9]{12}")
_GRID_DECIMAL_WEIGHTS = tuple(
    tuple(Decimal(unit) * runtime.GRID_STEP for unit in units)
    for units in runtime.grid_weight_units()
)


@dataclass(frozen=True)
class StaticOptimizerLedger:
    manifest: dict[str, Any]
    path_records: tuple[dict[str, Any], ...]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CanonicalStrategicStaticOptimizerExecutorV1Error(message)


def _canonical_panel(panel: runtime.AdaptedPanel) -> None:
    _require(type(panel) is runtime.AdaptedPanel, "panel must be an authenticated AdaptedPanel")
    _require(panel.dataset_kind == "value_blind_canonical_panel", "only the authenticated canonical panel may execute")
    _require(panel.dataset_id == runtime.PRIVATE_PANEL_SHA256, "canonical panel identity differs")
    _require(panel.variant_ids == runtime.CANONICAL_VARIANT_IDS, "canonical variant identities or order differ")
    _require(panel.months == runtime.CANONICAL_MONTHS, "canonical month identities or order differ")
    _require(panel.sleeve_order == runtime.POLICY_SLEEVES, "canonical policy sleeve order differs")
    _require(
        isinstance(panel.returns, np.ndarray)
        and panel.returns.dtype == np.float64
        and panel.returns.shape == runtime.CANONICAL_SHAPE
        and not panel.returns.flags.writeable
        and bool(np.isfinite(panel.returns).all())
        and bool((panel.returns > -1.0).all()),
        "canonical return cube differs",
    )


def build_manifest(panel: runtime.AdaptedPanel) -> dict[str, Any]:
    """Construct the exact value-bearing ledger manifest after panel authentication."""

    _canonical_panel(panel)
    return {
        "artifact": "canonical_strategic_static_optimizer_primary_ledger_v1_manifest",
        "candidate_ids": list(CANDIDATE_IDS),
        "expected_path_records": EXPECTED_PATH_RECORDS,
        "input_hashes": {
            "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
            "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
        },
        "origins": list(ORIGINS),
        "protocol_hashes": dict(runtime.PROTOCOL_HASHES),
        "schema_version": "1.0",
        "sleeve_order": list(runtime.POLICY_SLEEVES),
        "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
    }


def _shared_optimizer_decisions_from_estimate(
    estimate: Any,
    pretrade_weights_by_tier: Mapping[str, Sequence[float]],
) -> dict[str, runtime.OptimizerDecision]:
    """Traverse the frozen grid once and reproduce each requested tier decision."""

    _require(type(pretrade_weights_by_tier) is dict and bool(pretrade_weights_by_tier), "optimizer tier inputs differ")
    requested = tuple(pretrade_weights_by_tier)
    _require(
        len(requested) == len(set(requested))
        and all(tier in DESIGN_TIERS for tier in requested)
        and requested == tuple(tier for tier in DESIGN_TIERS if tier in pretrade_weights_by_tier),
        "optimizer tiers must retain canonical order",
    )
    _require(
        isinstance(estimate.mean_mid, np.ndarray)
        and isinstance(estimate.mean_half_width, np.ndarray)
        and isinstance(estimate.covariance, np.ndarray)
        and estimate.mean_mid.shape == (6,)
        and estimate.mean_half_width.shape == (6,)
        and estimate.covariance.shape == (6, 6),
        "prior estimate dimensions differ",
    )
    pretrade_float = {
        tier: runtime._weights(pretrade_weights_by_tier[tier], name=f"{tier} pretrade weights")
        for tier in requested
    }
    with localcontext() as context:
        context.prec = 50
        midpoint = tuple(runtime._d12(value) for value in estimate.mean_mid)
        width = tuple(runtime._d12(value) for value in estimate.mean_half_width)
        covariance = tuple(tuple(runtime._d12(value) for value in row) for row in estimate.covariance)
        pretrade = {
            tier: tuple(runtime._d12(value) for value in pretrade_float[tier])
            for tier in requested
        }
        multiplier = Decimal("1.000000000000")
        best: dict[str, tuple[Decimal, Decimal, tuple[int, ...], Decimal] | None] = {
            tier: None for tier in requested
        }
        feasible = {tier: 0 for tier in requested}
        bands = {
            tier: (
                runtime.RISK_BANDS[tier][0] * runtime.RISK_BANDS[tier][0],
                runtime.RISK_BANDS[tier][1],
                runtime.RISK_BANDS[tier][2] * runtime.RISK_BANDS[tier][2],
            )
            for tier in requested
        }
        for units, weights in zip(runtime.grid_weight_units(), _GRID_DECIMAL_WEIGHTS):
            variance = Decimal("1.25") * sum(
                weights[i] * covariance[i][j] * weights[j]
                for i in range(6)
                for j in range(6)
            )
            robust_return = sum(weights[i] * (midpoint[i] - width[i]) for i in range(6))
            for tier in requested:
                turnover = Decimal("0.5") * sum(
                    abs(weight - prior_weight)
                    for weight, prior_weight in zip(weights, pretrade[tier])
                )
                if turnover > runtime.TURNOVER_CEILING:
                    continue
                lower_variance, lower_inclusive, upper_variance = bands[tier]
                lower_ok = variance >= lower_variance if lower_inclusive else variance > lower_variance
                if not lower_ok or variance > upper_variance:
                    continue
                feasible[tier] += 1
                cost = runtime._decimal_trade_cost(weights, pretrade[tier], multiplier)
                objective = robust_return - Decimal("0.5") * variance - Decimal(12) * cost
                candidate = (objective, turnover, units, cost)
                incumbent = best[tier]
                if incumbent is None or objective > incumbent[0] or (
                    objective == incumbent[0]
                    and (turnover < incumbent[1] or (turnover == incumbent[1] and units < incumbent[2]))
                ):
                    best[tier] = candidate

        decisions: dict[str, runtime.OptimizerDecision] = {}
        for tier in requested:
            selected = best[tier]
            if selected is None:
                decisions[tier] = runtime.OptimizerDecision(
                    "origin_infeasible", runtime.GRID_CANDIDATE_COUNT, 0
                )
                continue
            objective, turnover, units, cost = selected
            decisions[tier] = runtime.OptimizerDecision(
                "selected_research_target",
                runtime.GRID_CANDIDATE_COUNT,
                feasible[tier],
                units,
                tuple(float(Decimal(unit) * runtime.GRID_STEP) for unit in units),
                runtime.canonical_decimal_12(objective),
                float(turnover),
                float(cost),
            )
        return decisions


def shared_optimizer_decisions(
    prior_returns: Sequence[Sequence[float]],
    pretrade_weights_by_tier: Mapping[str, Sequence[float]],
) -> dict[str, runtime.OptimizerDecision]:
    """Estimate once and produce decisions equivalent to separate runtime calls."""

    estimate = runtime.estimate_nw_oas(
        prior_returns, runtime.OptimizerEstimationMode.primary_expanding
    )
    return _shared_optimizer_decisions_from_estimate(estimate, pretrade_weights_by_tier)


def _empty_path_record(candidate_id: str, kind: str, tier: str, variant_id: str) -> dict[str, Any]:
    optimizer = kind == "robust_optimizer"
    return {
        "candidate_id": candidate_id,
        "completed_origin_count": 0,
        "failure_origin": None,
        "failure_reason": None,
        "feasible_candidates": [] if optimizer else None,
        "fund_returns": [],
        "kind": kind,
        "objectives": [] if optimizer else None,
        "target_weight_units": [] if optimizer else None,
        "target_weights": [],
        "tier": tier,
        "trading_costs": [],
        "turnovers": [],
        "variant_id": variant_id,
    }


def _append_completed_origin(
    record: dict[str, Any],
    target_weights: Sequence[float],
    fund_return: float,
    turnover: float,
    trading_cost: float,
    *,
    weight_units: Sequence[int] | None = None,
    objective: str | None = None,
    feasible_candidates: int | None = None,
) -> None:
    record["target_weights"].append([runtime.canonical_decimal_12(value) for value in target_weights])
    record["fund_returns"].append(runtime.canonical_decimal_12(fund_return))
    record["turnovers"].append(runtime.canonical_decimal_12(turnover))
    record["trading_costs"].append(runtime.canonical_decimal_12(trading_cost))
    if record["kind"] == "robust_optimizer":
        _require(weight_units is not None and objective is not None and feasible_candidates is not None, "optimizer decision fields are absent")
        record["target_weight_units"].append(list(weight_units))
        record["objectives"].append(objective)
        record["feasible_candidates"].append(feasible_candidates)
    else:
        _require(weight_units is objective is feasible_candidates is None, "static path has optimizer fields")
    record["completed_origin_count"] += 1


def _execute_static_path(panel: runtime.AdaptedPanel, variant_index: int, tier: str) -> dict[str, Any]:
    record = _empty_path_record(f"static__{tier}", "static_anchor", tier, panel.variant_ids[variant_index])
    pretrade = tuple(runtime.ANCHORS[tier])
    for origin_offset, origin in enumerate(ORIGINS):
        decision = runtime.static_decision(
            tier,
            pretrade,
            origin,
            first_origin=origin_offset == 0,
            cost_multiplier=1.0,
            fx_sensitivity=False,
        )
        if not decision.eligible:
            _require(
                decision.failure_reason == "static_per_rebalance_turnover_breach",
                "static decision returned an unknown failure",
            )
            record["failure_origin"] = origin
            record["failure_reason"] = decision.failure_reason
            break
        recurrence = runtime.apply_recurrence(
            decision.target_weights,
            pretrade,
            panel.returns[variant_index, 60 + origin_offset],
            cost_multiplier=1.0,
            fx_sensitivity=False,
        )
        _require(
            runtime.canonical_decimal_12(decision.trading_cost)
            == runtime.canonical_decimal_12(recurrence.trading_cost),
            "static decision and recurrence costs differ",
        )
        _append_completed_origin(
            record,
            decision.target_weights,
            recurrence.fund_return,
            decision.turnover,
            recurrence.trading_cost,
        )
        pretrade = recurrence.next_pretrade_weights
    return record


def _execute_optimizer_variant_paths(panel: runtime.AdaptedPanel, variant_index: int) -> dict[str, dict[str, Any]]:
    records = {
        tier: _empty_path_record(
            f"optimizer__{tier}", "robust_optimizer", tier, panel.variant_ids[variant_index]
        )
        for tier in DESIGN_TIERS
    }
    pretrade = {tier: tuple(runtime.ANCHORS[tier]) for tier in DESIGN_TIERS}
    active = list(DESIGN_TIERS)
    for origin_offset, origin in enumerate(ORIGINS):
        if not active:
            break
        prior = panel.returns[variant_index, : 60 + origin_offset]
        decisions = shared_optimizer_decisions(
            prior, {tier: pretrade[tier] for tier in active}
        )
        _require(tuple(decisions) == tuple(active), "shared optimizer decision order differs")
        for tier in tuple(active):
            decision = decisions[tier]
            if decision.status == "origin_infeasible":
                _require(
                    decision.candidates_generated == runtime.GRID_CANDIDATE_COUNT
                    and decision.feasible_candidates == 0
                    and decision.weight_units is None
                    and decision.weights is None
                    and decision.objective is None
                    and decision.turnover is None
                    and decision.trading_cost is None,
                    "infeasible optimizer decision fields differ",
                )
                records[tier]["failure_origin"] = origin
                records[tier]["failure_reason"] = "optimizer_origin_infeasible"
                active.remove(tier)
                continue
            _require(
                decision.status == "selected_research_target"
                and decision.candidates_generated == runtime.GRID_CANDIDATE_COUNT
                and type(decision.feasible_candidates) is int
                and 1 <= decision.feasible_candidates <= runtime.GRID_CANDIDATE_COUNT
                and decision.weight_units is not None
                and decision.weights is not None
                and decision.objective is not None
                and decision.turnover is not None
                and decision.trading_cost is not None,
                "selected optimizer decision fields differ",
            )
            recurrence = runtime.apply_recurrence(
                decision.weights,
                pretrade[tier],
                panel.returns[variant_index, 60 + origin_offset],
                cost_multiplier=1.0,
                fx_sensitivity=False,
            )
            _require(
                runtime.canonical_decimal_12(decision.trading_cost)
                == runtime.canonical_decimal_12(recurrence.trading_cost),
                "optimizer decision and recurrence costs differ",
            )
            _append_completed_origin(
                records[tier],
                decision.weights,
                recurrence.fund_return,
                decision.turnover,
                recurrence.trading_cost,
                weight_units=decision.weight_units,
                objective=decision.objective,
                feasible_candidates=decision.feasible_candidates,
            )
            pretrade[tier] = recurrence.next_pretrade_weights
    return records


def execute_static_optimizer(panel: runtime.AdaptedPanel) -> StaticOptimizerLedger:
    """Execute the exact ten candidates and return a validated in-memory ledger."""

    manifest = build_manifest(panel)
    records: list[dict[str, Any]] = []
    for tier in DESIGN_TIERS:
        records.extend(
            _execute_static_path(panel, variant_index, tier)
            for variant_index in range(runtime.CANONICAL_VARIANT_COUNT)
        )
    optimizer_by_tier: dict[str, list[dict[str, Any]]] = {tier: [] for tier in DESIGN_TIERS}
    for variant_index in range(runtime.CANONICAL_VARIANT_COUNT):
        variant_records = _execute_optimizer_variant_paths(panel, variant_index)
        for tier in DESIGN_TIERS:
            optimizer_by_tier[tier].append(variant_records[tier])
    for tier in DESIGN_TIERS:
        records.extend(optimizer_by_tier[tier])
    ledger = StaticOptimizerLedger(manifest, tuple(records))
    validate_ledger(ledger)
    return ledger


def _canonical_decimal(value: Any, *, name: str, minimum: Decimal | None = None) -> Decimal:
    _require(type(value) is str and _DECIMAL_12_RE.fullmatch(value) is not None, f"{name} is not canonical decimal text")
    parsed = Decimal(value)
    _require(parsed.is_finite() and runtime.canonical_decimal_12(parsed) == value, f"{name} differs from canonical decimal text")
    if minimum is not None:
        _require(parsed >= minimum, f"{name} is below its minimum")
    return parsed


def _validate_path_record(
    record: Mapping[str, Any], candidate_id: str, variant_id: str
) -> None:
    _require(type(record) is dict and set(record) == _PATH_KEYS, "path record schema differs")
    kind, tier = candidate_id.split("__", 1)
    expected_kind = "static_anchor" if kind == "static" else "robust_optimizer"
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
        parsed = [_canonical_decimal(value, name="target weight", minimum=Decimal(0)) for value in weights]
        _require(
            abs(sum(parsed) - Decimal("1.000000000000")) <= Decimal("0.000000000001"),
            "target weights do not sum to one within tolerance",
        )
    for value in record["fund_returns"]:
        _require(_canonical_decimal(value, name="fund return") > Decimal(-1), "fund return is not greater than minus one")
    for key in ("trading_costs", "turnovers"):
        for value in record[key]:
            _canonical_decimal(value, name=key, minimum=Decimal(0))

    if completed == len(ORIGINS):
        _require(record["failure_origin"] is None and record["failure_reason"] is None, "complete path has failure fields")
    else:
        _require(record["failure_origin"] == ORIGINS[completed], "failure origin differs from chronology")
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
        expected = [runtime.canonical_decimal_12(Decimal(unit) * runtime.GRID_STEP) for unit in units]
        _require(record["target_weights"][index] == expected, "optimizer units do not map to target weights")
    for value in record["objectives"]:
        _canonical_decimal(value, name="optimizer objective")
    _require(
        all(type(value) is int and 1 <= value <= runtime.GRID_CANDIDATE_COUNT for value in record["feasible_candidates"]),
        "optimizer feasible counts differ",
    )


def validate_ledger(ledger: StaticOptimizerLedger) -> None:
    """Validate exact manifest, path order, chronology, and record invariants."""

    _require(type(ledger) is StaticOptimizerLedger, "ledger type differs")
    manifest = ledger.manifest
    _require(type(manifest) is dict and set(manifest) == _MANIFEST_KEYS, "ledger manifest schema differs")
    _require(
        manifest
        == {
            "artifact": "canonical_strategic_static_optimizer_primary_ledger_v1_manifest",
            "candidate_ids": list(CANDIDATE_IDS),
            "expected_path_records": EXPECTED_PATH_RECORDS,
            "input_hashes": {
                "lineage_sha256": runtime.PRIVATE_LINEAGE_SHA256,
                "panel_sha256": runtime.PRIVATE_PANEL_SHA256,
            },
            "origins": list(ORIGINS),
            "protocol_hashes": dict(runtime.PROTOCOL_HASHES),
            "schema_version": "1.0",
            "sleeve_order": list(runtime.POLICY_SLEEVES),
            "variant_ids": list(runtime.CANONICAL_VARIANT_IDS),
        },
        "ledger manifest values differ",
    )
    _require(
        type(ledger.path_records) is tuple and len(ledger.path_records) == EXPECTED_PATH_RECORDS,
        "ledger path-record count differs",
    )
    index = 0
    for candidate_id in CANDIDATE_IDS:
        for variant_id in runtime.CANONICAL_VARIANT_IDS:
            _validate_path_record(ledger.path_records[index], candidate_id, variant_id)
            index += 1


def canonical_ledger_bytes(ledger: StaticOptimizerLedger) -> bytes:
    """Return exact ASCII canonical JSONL after full in-memory validation."""

    validate_ledger(ledger)
    lines = (ledger.manifest, *ledger.path_records)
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
            for value in lines
        )
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalStrategicStaticOptimizerExecutorV1Error("ledger serialization failed") from exc


def parse_canonical_ledger_bytes(raw: bytes) -> StaticOptimizerLedger:
    """Authenticate canonical JSONL output without recomputing strategy paths."""

    _require(type(raw) is bytes and raw.endswith(b"\n") and b"\r" not in raw, "ledger byte framing differs")
    lines = raw.splitlines(keepends=True)
    _require(len(lines) == EXPECTED_PATH_RECORDS + 1, "ledger line count differs")
    values: list[Any] = []
    for line in lines:
        try:
            value = json.loads(line)
            canonical = json.dumps(
                value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
            ).encode("ascii") + b"\n"
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError, UnicodeEncodeError) as exc:
            raise CanonicalStrategicStaticOptimizerExecutorV1Error("ledger JSON differs") from exc
        _require(line == canonical, "ledger line serialization differs")
        values.append(value)
    ledger = StaticOptimizerLedger(values[0], tuple(values[1:]))
    validate_ledger(ledger)
    return ledger


def completion_summary(
    ledger: StaticOptimizerLedger,
) -> tuple[dict[str, dict[str, int]], dict[str, str | None]]:
    """Derive the value-free completion summary from an exact validated ledger."""

    validate_ledger(ledger)
    summary: dict[str, dict[str, int]] = {}
    first_failures: dict[str, str | None] = {}
    for candidate_index, candidate_id in enumerate(CANDIDATE_IDS):
        start = candidate_index * runtime.CANONICAL_VARIANT_COUNT
        paths = ledger.path_records[start : start + runtime.CANONICAL_VARIANT_COUNT]
        complete = sum(path["completed_origin_count"] == len(ORIGINS) for path in paths)
        failures = [path["failure_origin"] for path in paths if path["failure_origin"] is not None]
        summary[candidate_id] = {"complete": complete, "ineligible": runtime.CANONICAL_VARIANT_COUNT - complete}
        first_failures[candidate_id] = min(failures) if failures else None
    return summary, first_failures


__all__ = (
    "CANDIDATE_IDS",
    "DESIGN_TIERS",
    "EXPECTED_PATH_RECORDS",
    "OPTIMIZER_CANDIDATE_IDS",
    "ORIGINS",
    "STATIC_CANDIDATE_IDS",
    "CanonicalStrategicStaticOptimizerExecutorV1Error",
    "StaticOptimizerLedger",
    "build_manifest",
    "canonical_ledger_bytes",
    "completion_summary",
    "execute_static_optimizer",
    "parse_canonical_ledger_bytes",
    "shared_optimizer_decisions",
    "validate_ledger",
)

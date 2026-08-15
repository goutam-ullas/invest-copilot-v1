"""Pure supplied-data D5 frontier-shift research kernel."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from numbers import Real
from typing import Any, Mapping, Sequence

import numpy as np


POINT_IDS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
ROLES = frozenset({"alpha", "diversifier", "hedge"})
SUCCESSOR_KINDS = frozenset({"qv_long_only", "managed_futures", "macro_long_only", "tail_insurance"})
EVIDENCE_FIELDS = ("product", "tax", "liquidity")
LOSS_BIOGRAPHY_FIELD = "loss_biography_delta"
RISK_MATCH_TOLERANCE = 0.0025
RETURN_MATCH_TOLERANCE = 0.0010
BOOTSTRAP_BLOCK_LENGTHS = (6, 12, 24)
BOOTSTRAP_FAMILY_SIZE = 28
SCALING_RULE = "SCALE_ALL_NONCASH_TO_CASH_RESIDUAL_UNLEVERED"

AUTHORITY = {
    "selection": False,
    "candidate_admission": False,
    "allocation": False,
    "automatic_portfolio_use": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}


@dataclass(frozen=True)
class SuccessorSpec:
    successor_id: str
    kind: str
    role: str
    budget: float
    funding_sleeve: str | None = None
    premium_budget: float | None = None


@dataclass(frozen=True)
class EligibilityContract:
    """Outcome-blind admission facts required before any supplied outcomes are read."""

    exact_identity_frozen: bool
    construction_rule_frozen: bool
    required_gates_frozen_and_passed: bool


@dataclass(frozen=True)
class FrozenPriorContract:
    """Outcome-blind annual prior inputs and predeclared scaling decisions."""

    asset_ids: tuple[str, ...]
    annual_covariance: Sequence[Sequence[float]]
    annual_expected_returns: Mapping[str, float]
    cash_sleeve: str
    risk_match_scales: Mapping[str, float]
    return_match_scales: Mapping[str, float]
    prior_id: str
    scaling_rule: str = SCALING_RULE


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _validate_point_map(value: Mapping[str, Any], label: str) -> None:
    if not isinstance(value, Mapping) or set(value) != set(POINT_IDS):
        raise ValueError(f"{label} must contain exactly the seven fixed point IDs")


def _validate_weights(weights: Mapping[str, float], label: str) -> dict[str, float]:
    if not isinstance(weights, Mapping) or not weights:
        raise ValueError(f"{label} is empty")
    if any(not isinstance(asset, str) or not asset for asset in weights):
        raise ValueError(f"{label} must use nonempty string asset IDs")
    clean = {asset: _number(weight, f"{label}.{asset}") for asset, weight in weights.items()}
    if any(weight < 0 for weight in clean.values()):
        raise ValueError(f"{label} must be long-only")
    if not math.isclose(sum(clean.values()), 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError(f"{label} must sum to one")
    return clean


def _validate_spec(spec: SuccessorSpec, base_assets: set[str]) -> None:
    if not isinstance(spec, SuccessorSpec):
        raise ValueError("successor specification is invalid")
    if not spec.successor_id or spec.successor_id in base_assets:
        raise ValueError("successor_id must be new and nonempty")
    if spec.kind not in SUCCESSOR_KINDS or spec.role not in ROLES:
        raise ValueError("successor kind or role is unsupported")
    budget = _number(spec.budget, "successor budget")
    if not 0 < budget < 1:
        raise ValueError("successor budget must be between zero and one")
    if spec.kind == "qv_long_only" and spec.role != "alpha":
        raise ValueError("QV long-only must retain the alpha role")
    if spec.kind == "managed_futures" and spec.role != "diversifier":
        raise ValueError("managed futures must retain the diversifier role")
    if spec.kind == "macro_long_only" and spec.role not in {"alpha", "diversifier"}:
        raise ValueError("macro long-only must have an alpha or diversifier role")
    if spec.kind == "tail_insurance":
        if spec.role != "hedge":
            raise ValueError("tail insurance must retain the hedge role")
        if spec.funding_sleeve is None or spec.premium_budget is None:
            raise ValueError("tail insurance requires a funding sleeve and premium budget")
        premium_budget = _number(spec.premium_budget, "premium budget")
        if premium_budget <= 0 or budget > premium_budget + 1e-12:
            raise ValueError("tail budget exceeds the declared premium budget")
    elif spec.funding_sleeve is not None or spec.premium_budget is not None:
        raise ValueError("premium adapter fields are reserved for tail insurance")


def _eligibility(contract: EligibilityContract) -> tuple[bool, list[str]]:
    if not isinstance(contract, EligibilityContract):
        raise ValueError("eligibility contract is required")
    values = {
        "exact_identity_not_frozen": contract.exact_identity_frozen,
        "construction_rule_not_frozen": contract.construction_rule_frozen,
        "required_gates_not_frozen_and_passed": contract.required_gates_frozen_and_passed,
    }
    if any(type(value) is not bool for value in values.values()):
        raise ValueError("eligibility fields must be booleans")
    reasons = [reason for reason, passed in values.items() if not passed]
    return not reasons, reasons


def construct_successor_weights(base_weights: Mapping[str, float], spec: SuccessorSpec) -> dict[str, float]:
    """Apply the frozen one-successor funding adapter to one base point."""

    clean = _validate_weights(base_weights, "base weights")
    _validate_spec(spec, set(clean))
    shifted = dict(clean)
    budget = float(spec.budget)

    if spec.kind == "qv_long_only":
        if shifted.get("global_equity", 0.0) + 1e-12 < budget:
            raise ValueError("QV budget exceeds literal global_equity funding")
        shifted["global_equity"] -= budget
    elif spec.kind in {"managed_futures", "macro_long_only"}:
        positive = {asset: weight for asset, weight in shifted.items() if weight > 0}
        total = sum(positive.values())
        if total + 1e-12 < budget:
            raise ValueError("successor budget exceeds positive-sleeve funding")
        for asset, weight in positive.items():
            shifted[asset] = weight - budget * weight / total
    else:
        funding = spec.funding_sleeve
        if funding not in shifted or shifted[funding] + 1e-12 < budget:
            raise ValueError("tail budget exceeds its funding sleeve")
        shifted[funding] -= budget

    shifted[spec.successor_id] = budget
    for asset, weight in shifted.items():
        if weight < -1e-12:
            raise ValueError(f"funding produced a negative weight: {asset}")
        shifted[asset] = max(0.0, weight)
    if not math.isclose(sum(shifted.values()), 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError("funded successor weights do not sum to one")
    return shifted


def _vectors(
    values: Mapping[str, Sequence[float] | float],
    asset_ids: tuple[str, ...],
    length: int | None,
    label: str,
    *,
    nonnegative: bool = False,
    greater_than_minus_one: bool = False,
) -> tuple[dict[str, np.ndarray], int]:
    if not isinstance(values, Mapping) or set(values) != set(asset_ids):
        raise ValueError(f"{label} assets differ from the frozen asset set")
    output: dict[str, np.ndarray] = {}
    inferred = length
    for asset in asset_ids:
        raw = values[asset]
        if isinstance(raw, Real) and not isinstance(raw, bool):
            if inferred is None:
                raise ValueError(f"{label} scalar requires an established path length")
            array = np.full(inferred, _number(raw, f"{label}.{asset}"), dtype=float)
        else:
            try:
                array = np.asarray(raw, dtype=float)
            except (TypeError, ValueError) as error:
                raise ValueError(f"{label}.{asset} must be numeric") from error
            if array.ndim != 1 or not len(array):
                raise ValueError(f"{label}.{asset} must be a nonempty one-dimensional path")
            inferred = len(array) if inferred is None else inferred
        if len(array) != inferred or not np.all(np.isfinite(array)):
            raise ValueError(f"{label} paths must have equal finite lengths")
        if nonnegative and np.any(array < 0):
            raise ValueError(f"{label} cannot be negative")
        if greater_than_minus_one and np.any(array <= -1):
            raise ValueError(f"{label} asset values must be greater than -100 percent")
        output[asset] = array.astype(float, copy=False)
    assert inferred is not None
    if inferred < 20:
        raise ValueError("at least 20 monthly observations are required for fractional-tail ES")
    return output, inferred


def _validate_prior(prior: FrozenPriorContract, assets: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray]:
    if not isinstance(prior, FrozenPriorContract) or prior.scaling_rule != SCALING_RULE:
        raise ValueError("prior scaling rule is unsupported")
    if tuple(prior.asset_ids) != assets or len(set(assets)) != len(assets):
        raise ValueError("prior asset order differs from supplied paths")
    covariance = np.asarray(prior.annual_covariance, dtype=float)
    if covariance.shape != (len(assets), len(assets)) or not np.all(np.isfinite(covariance)):
        raise ValueError("prior covariance has invalid shape or values")
    if not np.allclose(covariance, covariance.T, rtol=0.0, atol=1e-12):
        raise ValueError("prior covariance must be symmetric")
    if float(np.min(np.linalg.eigvalsh(covariance))) < -1e-10:
        raise ValueError("prior covariance must be positive semidefinite")
    if set(prior.annual_expected_returns) != set(assets):
        raise ValueError("prior expected returns differ from supplied paths")
    expected = np.asarray([_number(prior.annual_expected_returns[asset], f"prior return.{asset}") for asset in assets])
    if prior.cash_sleeve not in assets[:-1]:
        raise ValueError("prior cash sleeve is absent")
    _validate_point_map(prior.risk_match_scales, "risk-match scales")
    _validate_point_map(prior.return_match_scales, "return-match scales")
    if (
        not isinstance(prior.prior_id, str)
        or len(prior.prior_id) != 64
        or any(character not in "0123456789abcdef" for character in prior.prior_id)
    ):
        raise ValueError("prior_id must be a lowercase SHA-256 binding")
    return covariance, expected


def _extend(weights: Mapping[str, float], assets: tuple[str, ...]) -> np.ndarray:
    unknown = set(weights) - set(assets)
    if unknown:
        raise ValueError(f"weights contain unknown assets: {sorted(unknown)}")
    return np.asarray([float(weights.get(asset, 0.0)) for asset in assets])


def _scaled_weights(weights: np.ndarray, scale: float, cash_index: int) -> np.ndarray | None:
    if not math.isfinite(scale) or scale < 0:
        return None
    result = weights * scale
    result[cash_index] = 1.0 - float(np.sum(np.delete(result, cash_index)))
    if result[cash_index] < -1e-12:
        return None
    result[cash_index] = max(0.0, result[cash_index])
    return result


def _comparator_binding(
    *,
    base_weights: Mapping[str, Mapping[str, float]],
    base_assets: tuple[str, ...],
    returns_by_asset: Mapping[str, np.ndarray],
    costs_by_asset: Mapping[str, np.ndarray],
    covariance: np.ndarray,
    expected: np.ndarray,
    prior: FrozenPriorContract,
) -> str:
    base_count = len(base_assets)
    payload = {
        "base_weights": base_weights,
        "base_assets": list(base_assets),
        "monthly_returns": {asset: returns_by_asset[asset].tolist() for asset in base_assets},
        "monthly_costs": {asset: costs_by_asset[asset].tolist() for asset in base_assets},
        "annual_covariance": covariance[:base_count, :base_count].tolist(),
        "annual_expected_returns": {
            asset: float(expected[index]) for index, asset in enumerate(base_assets)
        },
        "cash_sleeve": prior.cash_sleeve,
        "prior_id": prior.prior_id,
        "scaling_rule": prior.scaling_rule,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _path(weights: np.ndarray, returns: np.ndarray, costs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    gross = weights @ returns
    cost = weights @ costs
    net = gross - cost
    if np.any(net <= -1) or not np.all(np.isfinite(net)):
        raise ValueError("portfolio net return is nonfinite or at/below -100 percent")
    return net, cost


def _geometric_annualized(returns: np.ndarray) -> float:
    if returns.ndim != 1 or not len(returns) or not np.all(np.isfinite(returns)) or np.any(returns <= -1):
        raise ValueError("geometric-return path is invalid")
    return float(np.exp(np.log1p(returns).sum() * (12.0 / len(returns))) - 1.0)


def _fractional_expected_shortfall(returns: np.ndarray) -> float:
    q = 0.05 * len(returns)
    whole = math.floor(q)
    fraction = q - whole
    if whole <= 0 or whole >= len(returns):
        raise ValueError("expected-shortfall sample length differs")
    partitioned = np.partition(returns, whole)
    tail_sum = float(partitioned[:whole].sum() + fraction * partitioned[whole])
    return -(tail_sum / q)


def _recovery(returns: np.ndarray) -> dict[str, int | bool]:
    wealth = 1.0
    peak = 1.0
    underwater_start: int | None = None
    longest_completed = 0
    for month, value in enumerate(returns, start=1):
        wealth *= 1.0 + float(value)
        if wealth >= peak:
            if underwater_start is not None:
                longest_completed = max(longest_completed, month - underwater_start)
                underwater_start = None
            peak = wealth
        elif underwater_start is None:
            underwater_start = month - 1
    terminal_months = 0 if underwater_start is None else len(returns) - underwater_start
    return {
        "longest_completed_recovery_months": longest_completed,
        "longest_recovery_months": max(longest_completed, terminal_months),
        "terminal_censored": underwater_start is not None,
        "terminal_underwater_months": terminal_months,
    }


def _metrics(returns: np.ndarray, costs: np.ndarray) -> dict[str, Any]:
    wealth = np.cumprod(1.0 + returns)
    peaks = np.maximum.accumulate(np.concatenate(([1.0], wealth)))
    drawdown_magnitude = 1.0 - wealth / peaks[1:]
    return {
        "annualized_return": _geometric_annualized(returns),
        "annualized_volatility": float(np.std(returns, ddof=1) * math.sqrt(12.0)),
        "maximum_drawdown_magnitude": float(np.max(drawdown_magnitude)),
        "expected_shortfall_5pct": _fractional_expected_shortfall(returns),
        "recovery": _recovery(returns),
        "annualized_cost": float(12.0 * np.mean(costs)),
        "cumulative_cost": float(np.sum(costs)),
    }


def _metric_deltas(candidate: Mapping[str, Any], base: Mapping[str, Any]) -> dict[str, Any]:
    scalar = (
        "annualized_return",
        "annualized_volatility",
        "maximum_drawdown_magnitude",
        "expected_shortfall_5pct",
        "annualized_cost",
        "cumulative_cost",
    )
    deltas: dict[str, Any] = {key: float(candidate[key]) - float(base[key]) for key in scalar}
    candidate_recovery = candidate["recovery"]
    base_recovery = base["recovery"]
    deltas["recovery"] = {
        "longest_completed_recovery_months": (
            candidate_recovery["longest_completed_recovery_months"]
            - base_recovery["longest_completed_recovery_months"]
        ),
        "longest_recovery_months": candidate_recovery["longest_recovery_months"] - base_recovery["longest_recovery_months"],
        "terminal_underwater_months": (
            candidate_recovery["terminal_underwater_months"] - base_recovery["terminal_underwater_months"]
        ),
        "terminal_censoring_status": (
            "UNCHANGED_CENSORED" if candidate_recovery["terminal_censored"] and base_recovery["terminal_censored"]
            else "UNCHANGED_COMPLETED" if not candidate_recovery["terminal_censored"] and not base_recovery["terminal_censored"]
            else "BECAME_CENSORED" if candidate_recovery["terminal_censored"]
            else "BECAME_COMPLETED"
        ),
    }
    return deltas


def _within_tolerance(gap: float, tolerance: float) -> bool:
    return abs(gap) <= tolerance


def _comparison(
    *,
    mode: str,
    scale: float,
    target: float,
    tolerance: float,
    candidate: np.ndarray,
    cash_index: int,
    covariance: np.ndarray,
    expected: np.ndarray,
    returns: np.ndarray,
    costs: np.ndarray,
    base_metrics: Mapping[str, Any],
) -> tuple[dict[str, Any], np.ndarray | None]:
    scaled = _scaled_weights(candidate, scale, cash_index)
    if scaled is None:
        return {"status": "INFEASIBLE_UNLEVERED", "scale": scale, "target": target, "tolerance": tolerance}, None
    achieved = (
        math.sqrt(max(0.0, float(scaled @ covariance @ scaled)))
        if mode == "risk"
        else float(scaled @ expected)
    )
    gap = achieved - target
    result: dict[str, Any] = {
        "scale": scale,
        "target": target,
        "achieved": achieved,
        "gap": gap,
        "tolerance": tolerance,
    }
    if not _within_tolerance(gap, tolerance):
        result["status"] = "INFEASIBLE_MATCH_TOLERANCE"
        return result, None
    path, cost_path = _path(scaled, returns, costs)
    metrics = _metrics(path, cost_path)
    result.update({
        "status": "FEASIBLE",
        "weights": scaled.tolist(),
        "metrics": metrics,
        "deltas": _metric_deltas(metrics, base_metrics),
    })
    return result, path


def _point_evidence(value: Mapping[str, Mapping[str, Any]] | None) -> dict[str, Any]:
    if value is None:
        supplied: Mapping[str, Mapping[str, Any]] = {
            point: {field: None for field in (*EVIDENCE_FIELDS, LOSS_BIOGRAPHY_FIELD)} for point in POINT_IDS
        }
    else:
        _validate_point_map(value, "point evidence")
        supplied = value
    output: dict[str, Any] = {}
    expected_fields = set((*EVIDENCE_FIELDS, LOSS_BIOGRAPHY_FIELD))
    for point in POINT_IDS:
        row = supplied[point]
        if not isinstance(row, Mapping) or set(row) != expected_fields:
            raise ValueError(f"point evidence.{point} must contain exact evidence fields")
        biography = row[LOSS_BIOGRAPHY_FIELD]
        if biography is not None and (not isinstance(biography, str) or not biography.strip()):
            raise ValueError(f"point evidence.{point}.loss_biography_delta must be a nonempty string or null")
        output[point] = {
            **{
                field: {"status": "UNAVAILABLE", "value": None}
                if row[field] is None
                else {"status": "AVAILABLE", "value": row[field]}
                for field in EVIDENCE_FIELDS
            },
            "loss_biography": {
                "status": "UNAVAILABLE" if biography is None else "AVAILABLE",
                "delta": biography,
            },
        }
    return output


def _seed(value: int | str) -> int:
    if isinstance(value, bool):
        raise ValueError("bootstrap seed is invalid")
    if isinstance(value, int):
        if value < 0:
            raise ValueError("bootstrap seed is invalid")
        return value
    if not isinstance(value, str) or not value:
        raise ValueError("bootstrap seed is invalid")
    try:
        material = value.encode("ascii")
    except UnicodeEncodeError as error:
        raise ValueError("bootstrap seed must be ASCII") from error
    return int(hashlib.sha256(material).hexdigest()[:16], 16)


def stationary_indices(
    length: int,
    block_length: int,
    replications: int,
    *,
    seed: int | str = "D5_FRONTIER_SHIFT_V2",
) -> np.ndarray:
    """Reproduce D1B's stationary circular bootstrap with an explicit D5 seed."""

    if (
        isinstance(length, bool) or not isinstance(length, int) or length <= 1
        or block_length not in BOOTSTRAP_BLOCK_LENGTHS
        or isinstance(replications, bool) or not isinstance(replications, int) or replications <= 0
    ):
        raise ValueError("bootstrap arguments differ")
    generator = np.random.Generator(np.random.PCG64(_seed(seed)))
    result = np.empty((replications, length), dtype=np.int64)
    restart_probability = 1.0 / block_length
    for replication in range(replications):
        current = 0
        for position in range(length):
            restart = bool(generator.random() < restart_probability)
            if position == 0 or restart:
                current = int(generator.integers(0, length))
            else:
                current = (current + 1) % length
            result[replication, position] = current
    return result


def evaluate_frontier_shift(
    *,
    base_weights: Mapping[str, Mapping[str, float]],
    monthly_returns: Mapping[str, Sequence[float]],
    monthly_costs: Mapping[str, Sequence[float] | float],
    successor: SuccessorSpec,
    eligibility: EligibilityContract,
    prior: FrozenPriorContract,
    point_evidence: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Describe one successor's seven cells; family inference is deliberately separate."""

    _validate_point_map(base_weights, "base weights")
    cleaned = {point: _validate_weights(base_weights[point], f"base weights.{point}") for point in POINT_IDS}
    base_assets = tuple(cleaned[POINT_IDS[0]])
    if any(set(cleaned[point]) != set(base_assets) for point in POINT_IDS):
        raise ValueError("all base points must use the same sleeve set")
    _validate_spec(successor, set(base_assets))
    admitted, hold_reasons = _eligibility(eligibility)
    identity = {
        "successor_id": successor.successor_id,
        "kind": successor.kind,
        "role": successor.role,
        "budget": float(successor.budget),
    }
    eligibility_output = {
        "status": "ELIGIBLE" if admitted else "HELD_INELIGIBLE",
        "exact_identity_frozen": eligibility.exact_identity_frozen,
        "construction_rule_frozen": eligibility.construction_rule_frozen,
        "required_gates_frozen_and_passed": eligibility.required_gates_frozen_and_passed,
        "hold_reasons": hold_reasons,
    }
    if not admitted:
        held_evidence = {
            field: {"status": "HELD_NO_OUTCOME_ACCESS", "value": None}
            for field in EVIDENCE_FIELDS
        }
        held_evidence["loss_biography"] = {
            "status": "HELD_NO_OUTCOME_ACCESS",
            "delta": None,
        }
        return {
            "schema_version": "2.0",
            "artifact": "d5_frontier_shift_research",
            "successor": identity,
            "eligibility": eligibility_output,
            "point_order": list(POINT_IDS),
            "asset_order": None,
            "prior_scaling_rule": None,
            "cells": {
                point: {
                    "status": "HELD_NO_OUTCOME_ACCESS",
                    "hold_reasons": hold_reasons,
                    "evidence": held_evidence,
                    "paired_monthly_paths": None,
                }
                for point in POINT_IDS
            },
            "authority": dict(AUTHORITY),
        }

    assets = (*base_assets, successor.successor_id)
    returns_by_asset, length = _vectors(
        monthly_returns, assets, None, "monthly returns", greater_than_minus_one=True
    )
    costs_by_asset, _ = _vectors(monthly_costs, assets, length, "monthly costs", nonnegative=True)
    covariance, expected = _validate_prior(prior, assets)
    evidence = _point_evidence(point_evidence)
    comparator_binding = _comparator_binding(
        base_weights=cleaned,
        base_assets=base_assets,
        returns_by_asset=returns_by_asset,
        costs_by_asset=costs_by_asset,
        covariance=covariance,
        expected=expected,
        prior=prior,
    )
    returns = np.vstack([returns_by_asset[asset] for asset in assets])
    costs = np.vstack([costs_by_asset[asset] for asset in assets])
    cash_index = assets.index(prior.cash_sleeve)

    cells: dict[str, Any] = {}
    for point in POINT_IDS:
        base = _extend(cleaned[point], assets)
        candidate_map = construct_successor_weights(cleaned[point], successor)
        candidate = _extend(candidate_map, assets)
        base_path, base_cost_path = _path(base, returns, costs)
        candidate_path, candidate_cost_path = _path(candidate, returns, costs)
        base_metrics = _metrics(base_path, base_cost_path)
        candidate_metrics = _metrics(candidate_path, candidate_cost_path)
        base_vol = math.sqrt(max(0.0, float(base @ covariance @ base)))
        base_return = float(base @ expected)

        risk_match, risk_path = _comparison(
            mode="risk",
            scale=_number(prior.risk_match_scales[point], f"risk scale.{point}"),
            target=base_vol,
            tolerance=RISK_MATCH_TOLERANCE,
            candidate=candidate,
            cash_index=cash_index,
            covariance=covariance,
            expected=expected,
            returns=returns,
            costs=costs,
            base_metrics=base_metrics,
        )
        return_match, _ = _comparison(
            mode="return",
            scale=_number(prior.return_match_scales[point], f"return scale.{point}"),
            target=base_return,
            tolerance=RETURN_MATCH_TOLERANCE,
            candidate=candidate,
            cash_index=cash_index,
            covariance=covariance,
            expected=expected,
            returns=returns,
            costs=costs,
            base_metrics=base_metrics,
        )
        cells[point] = {
            "status": "EVALUATED",
            "base_weights": {asset: float(base[index]) for index, asset in enumerate(assets)},
            "successor_weights": {asset: float(candidate[index]) for index, asset in enumerate(assets)},
            "base_metrics": base_metrics,
            "unmatched_successor_metrics": candidate_metrics,
            "unmatched_deltas": _metric_deltas(candidate_metrics, base_metrics),
            "risk_matched_return_comparison": risk_match,
            "return_matched_risk_comparison": return_match,
            "paired_monthly_paths": None if risk_path is None else {
                "base_net_returns": base_path.tolist(),
                "successor_net_returns": risk_path.tolist(),
            },
            "evidence": evidence[point],
        }

    return {
        "schema_version": "2.0",
        "artifact": "d5_frontier_shift_research",
        "successor": identity,
        "eligibility": eligibility_output,
        "point_order": list(POINT_IDS),
        "asset_order": list(assets),
        "comparator_binding_sha256": comparator_binding,
        "frozen_prior_id": prior.prior_id,
        "prior_scaling_rule": prior.scaling_rule,
        "cells": cells,
        "authority": dict(AUTHORITY),
    }


def _paired_paths(cell: Mapping[str, Any]) -> tuple[np.ndarray, np.ndarray] | None:
    paired = cell.get("paired_monthly_paths")
    if paired is None:
        return None
    if not isinstance(paired, Mapping) or set(paired) != {"base_net_returns", "successor_net_returns"}:
        raise ValueError("paired monthly paths are malformed")
    base = np.asarray(paired["base_net_returns"], dtype=float)
    successor = np.asarray(paired["successor_net_returns"], dtype=float)
    if (
        base.ndim != 1 or successor.ndim != 1 or len(base) < 20 or len(base) != len(successor)
        or not np.all(np.isfinite(base)) or not np.all(np.isfinite(successor))
        or np.any(base <= -1) or np.any(successor <= -1)
    ):
        raise ValueError("paired monthly paths are invalid")
    return base, successor


def _validate_held_cell(cell: Mapping[str, Any]) -> None:
    if set(cell) != {"status", "hold_reasons", "evidence", "paired_monthly_paths"}:
        raise ValueError("held result cell contains outcome-bearing fields")
    if cell.get("status") != "HELD_NO_OUTCOME_ACCESS" or cell.get("paired_monthly_paths") is not None:
        raise ValueError("held result cell contains outcome-bearing fields")
    if not isinstance(cell.get("hold_reasons"), list) or not cell["hold_reasons"]:
        raise ValueError("held result cell has invalid hold reasons")
    evidence = cell.get("evidence")
    if not isinstance(evidence, Mapping) or set(evidence) != {*EVIDENCE_FIELDS, "loss_biography"}:
        raise ValueError("held result cell has invalid evidence boundary")
    for field in EVIDENCE_FIELDS:
        if evidence[field] != {"status": "HELD_NO_OUTCOME_ACCESS", "value": None}:
            raise ValueError("held result cell has invalid evidence boundary")
    if evidence["loss_biography"] != {"status": "HELD_NO_OUTCOME_ACCESS", "delta": None}:
        raise ValueError("held result cell has invalid evidence boundary")


def evaluate_frontier_shift_family(
    successor_results: Sequence[Mapping[str, Any]],
    *,
    replications: int = 10_000,
    seed: int | str = "D5_FRONTIER_SHIFT_V2",
    block_length: int = 12,
) -> dict[str, Any]:
    """Run the sole D5 inference family: exactly four successors by seven points."""

    if not isinstance(successor_results, Sequence) or isinstance(successor_results, (str, bytes)) or len(successor_results) != 4:
        raise ValueError("family inference requires exactly four successor result sets")
    if (
        isinstance(replications, bool) or not isinstance(replications, int) or replications <= 0
        or block_length not in BOOTSTRAP_BLOCK_LENGTHS
    ):
        raise ValueError("bootstrap arguments differ")
    bootstrap_seed = _seed(seed)
    declared: list[tuple[str, Mapping[str, Any]]] = []
    successor_ids: set[str] = set()
    successor_kinds: set[str] = set()
    comparator_binding: str | None = None
    frozen_prior_id: str | None = None
    for result in successor_results:
        if not isinstance(result, Mapping) or result.get("artifact") != "d5_frontier_shift_research":
            raise ValueError("successor result artifact is invalid")
        if result.get("point_order") != list(POINT_IDS) or result.get("authority") != AUTHORITY:
            raise ValueError("successor result contract differs")
        successor = result.get("successor")
        if not isinstance(successor, Mapping) or not isinstance(successor.get("successor_id"), str):
            raise ValueError("successor result identity is invalid")
        successor_id = successor["successor_id"]
        if not successor_id or successor_id in successor_ids:
            raise ValueError("family successor IDs must be unique")
        successor_ids.add(successor_id)
        kind = successor.get("kind")
        if kind not in SUCCESSOR_KINDS or kind in successor_kinds:
            raise ValueError("family requires exactly one of each prescribed successor kind")
        successor_kinds.add(kind)
        result_binding = result.get("comparator_binding_sha256")
        result_prior_id = result.get("frozen_prior_id")
        eligibility = result.get("eligibility")
        held = isinstance(eligibility, Mapping) and eligibility.get("status") == "HELD_INELIGIBLE"
        if not held and (not isinstance(eligibility, Mapping) or eligibility.get("status") != "ELIGIBLE"):
            raise ValueError("successor result eligibility status is invalid")
        if held:
            if result_binding is not None or result_prior_id is not None:
                raise ValueError("held result must not publish comparator or frozen-prior bindings")
        else:
            if not isinstance(result_binding, str) or not isinstance(result_prior_id, str):
                raise ValueError("family comparator or frozen-prior binding is absent")
            if comparator_binding is None:
                comparator_binding = result_binding
                frozen_prior_id = result_prior_id
            elif result_binding != comparator_binding or result_prior_id != frozen_prior_id:
                raise ValueError("family comparator or frozen-prior binding differs")
        cells = result.get("cells")
        _validate_point_map(cells, "successor result cells")
        for point in POINT_IDS:
            if not isinstance(cells[point], Mapping):
                raise ValueError("successor result cell is malformed")
            if held:
                _validate_held_cell(cells[point])
            declared.append((f"{successor_id}|{point}", cells[point]))
    if len(declared) != BOOTSTRAP_FAMILY_SIZE:
        raise ValueError("family must declare exactly 28 cells")
    if successor_kinds != SUCCESSOR_KINDS:
        raise ValueError("family requires exactly one of each prescribed successor kind")

    available: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    unavailable_reasons: dict[str, str] = {}
    for cell_id, cell in declared:
        paired = _paired_paths(cell)
        if paired is None:
            comparison = cell.get("risk_matched_return_comparison")
            unavailable_reasons[cell_id] = (
                "HELD_NO_OUTCOME_ACCESS" if cell.get("status") == "HELD_NO_OUTCOME_ACCESS"
                else comparison.get("status", "NO_FEASIBLE_RISK_MATCH")
                if isinstance(comparison, Mapping)
                else "NO_FEASIBLE_RISK_MATCH"
            )
        else:
            comparison = cell.get("risk_matched_return_comparison")
            if not isinstance(comparison, Mapping) or comparison.get("status") != "FEASIBLE":
                raise ValueError("paired paths require a feasible risk-matched comparison")
            displayed = comparison.get("deltas", {}).get("annualized_return")
            observed = _geometric_annualized(paired[1]) - _geometric_annualized(paired[0])
            if not isinstance(displayed, Real) or isinstance(displayed, bool) or not math.isclose(
                float(displayed), observed, rel_tol=0.0, abs_tol=1e-12
            ):
                raise ValueError("paired paths differ from displayed geometric return delta")
            available[cell_id] = paired

    lengths = {len(paths[0]) for paths in available.values()}
    if len(lengths) > 1:
        raise ValueError("inferential cells must share one observation length")
    observations = next(iter(lengths)) if lengths else None
    indices = None if observations is None else stationary_indices(
        observations, block_length, replications, seed=bootstrap_seed
    )

    raw_p: dict[str, float] = {}
    intervals: dict[str, list[float]] = {}
    observed_values: dict[str, float] = {}
    if indices is not None:
        for cell_id, (base, successor) in available.items():
            observed_values[cell_id] = _geometric_annualized(successor) - _geometric_annualized(base)
            base_draws = np.exp(np.log1p(base[indices]).sum(axis=1) * (12.0 / observations)) - 1.0
            successor_draws = np.exp(np.log1p(successor[indices]).sum(axis=1) * (12.0 / observations)) - 1.0
            draws = successor_draws - base_draws
            intervals[cell_id] = [
                float(np.quantile(draws, 0.025, method="linear")),
                float(np.quantile(draws, 0.975, method="linear")),
            ]
            lower = (1.0 + float(np.sum(draws <= 0.0))) / (replications + 1.0)
            upper = (1.0 + float(np.sum(draws >= 0.0))) / (replications + 1.0)
            raw_p[cell_id] = min(1.0, 2.0 * min(lower, upper))

    holm_input = {cell_id: raw_p.get(cell_id, 1.0) for cell_id, _ in declared}
    ordered = sorted(holm_input, key=lambda cell_id: (holm_input[cell_id], cell_id))
    holm_adjusted: dict[str, float] = {}
    running = 0.0
    for rank, cell_id in enumerate(ordered):
        running = max(running, min(1.0, (BOOTSTRAP_FAMILY_SIZE - rank) * holm_input[cell_id]))
        holm_adjusted[cell_id] = running

    cells_output: dict[str, Any] = {}
    for cell_id, _ in declared:
        if cell_id not in available:
            cells_output[cell_id] = {
                "status": "NON_INFERENTIAL",
                "reason": unavailable_reasons[cell_id],
                "observed_geometric_annualized_return_delta": None,
                "unadjusted_interval_95": None,
                "raw_two_sided_p": None,
                "holm_adjusted_p": None,
                "holm_reject_5pct": None,
            }
        else:
            adjusted = holm_adjusted[cell_id]
            cells_output[cell_id] = {
                "status": "INFERENTIAL",
                "reason": None,
                "observed_geometric_annualized_return_delta": observed_values[cell_id],
                "unadjusted_interval_95": intervals[cell_id],
                "raw_two_sided_p": raw_p[cell_id],
                "holm_adjusted_p": adjusted,
                "holm_reject_5pct": adjusted <= 0.05,
            }
    return {
        "schema_version": "1.0",
        "artifact": "d5_frontier_shift_family_inference",
        "method": "D1B_STATIONARY_CIRCULAR_BOOTSTRAP_PAIRED_GEOMETRIC_RETURN_DELTA",
        "family_size": BOOTSTRAP_FAMILY_SIZE,
        "holm_denominator": BOOTSTRAP_FAMILY_SIZE,
        "replications": replications,
        "observations": observations,
        "block_length": block_length,
        "index_family_sha256": None if indices is None else hashlib.sha256(
            indices.astype("<i8", copy=False).tobytes()
        ).hexdigest(),
        "comparator_binding_sha256": comparator_binding,
        "frozen_prior_id": frozen_prior_id,
        "cells": cells_output,
        "authority": dict(AUTHORITY),
    }

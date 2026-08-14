"""Authority-neutral kernel for the reviewed lower-data ten-candidate method.

The kernel accepts only an attested in-memory matrix. It verifies public
governance bindings but performs no private, market-data, environment, network,
database, account, or broker access. Provenance remains explicit and is never
relabelled. The kernel carries no private-access, candidate-selection, or
capital authority.
"""

from __future__ import annotations

import hashlib
import json
import math
import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from itertools import product
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from app.fund_policy.private_execution_authority_v1 import (
    PrivateExecutionAuthority,
    validate_private_execution_authority,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
ADAPTER_REVIEW_PATH = REPO_ROOT / "docs/fund/stage4-private-evidence-adapter-contract-v2-independent-review-2026-08-08.json"
ADAPTER_REVIEW_SHA256 = "1e1c473fca57f9a7fd2031ba8ccbcfc9274f458f678108abc9072625e25ef711"
V1_REJECTION_PATH = REPO_ROOT / "docs/fund/stage4-private-reader-kernel-construction-v1-independent-review-2026-08-08.json"
V1_REJECTION_SHA256 = "920718bb3bead07da5f4e0e7405dd2640591ecbe0d95331beb01c6152f0a54c8"
RUNTIME_PATH = REPO_ROOT / "services/api/app/fund_policy/lower_data_ten_candidate_runtime_v3.py"
RUNTIME_SHA256 = "e0c755921ef031ad0aeafb5ce8596e21435a081092f2f8ba37a599c3376aa79d"
REVIEWED_EVIDENCE_GATE_SHA256 = "bd948d058e6e48dd8a73c42c7ff42efe29e7f5f31a95afb2dff7f5dad7b4fc54"
EXACT_PRIVATE_INPUT_SHA256 = "55b23421e81940bf6966fcc59cb9df0c36f6617c3a0e296f5d929372587fec0f"
SLEEVES = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
ANCHORS = {
    "F1_defensive_25_equity": (0.25, 0.30, 0.15, 0.10, 0.05, 0.15),
    "F2_balanced_45_equity": (0.45, 0.20, 0.10, 0.10, 0.05, 0.10),
    "F3_growth_65_equity": (0.65, 0.15, 0.05, 0.05, 0.05, 0.05),
    "F4_aggressive_80_equity": (0.80, 0.10, 0.00, 0.05, 0.00, 0.05),
    "F5_maximum_liquid_growth_100_equity": (1.00, 0.00, 0.00, 0.00, 0.00, 0.00),
}
TIERS = {
    "F1_defensive_25_equity": (Decimal("0"), Decimal("0.075"), False),
    "F2_balanced_45_equity": (Decimal("0.075"), Decimal("0.10"), True),
    "F3_growth_65_equity": (Decimal("0.10"), Decimal("0.12"), True),
    "F4_aggressive_80_equity": (Decimal("0.12"), Decimal("0.15"), True),
    "F5_maximum_liquid_growth_100_equity": (Decimal("0.15"), Decimal("0.20"), True),
}
BOUND_UNITS = ((2, 16), (0, 10), (0, 5), (0, 3), (0, 2), (2, 6))
TRADE_COST_BPS = tuple(Decimal(value) for value in (8, 8, 10, 12, 15, 2))
GRID_STEP = Decimal("0.05")
QUANTUM = Decimal("0.000000000001")
EXPECTED_GRID_SIZE = 3370
PRIOR_MONTHS = 60
FORWARD_ORIGINS = 122
AUTHORITY = {
    "in_memory_attested_matrix_only": True,
    "private_or_market_data_path_access_authorized": False,
    "private_evidence_consumption_authorized": False,
    "real_runtime_execution_or_inference_authorized": False,
    "candidate_selection_authorized": False,
    "Pareto_owner_options_authorized": False,
    "policy_weights_approved": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


class TenCandidateRuntimeError(ValueError):
    pass


class SyntheticOnlyError(TenCandidateRuntimeError):
    pass


@dataclass(frozen=True)
class PriorEstimate:
    mean_mid: tuple[Decimal, ...]
    mean_half_width: tuple[Decimal, ...]
    covariance: tuple[tuple[Decimal, ...], ...]


@dataclass(frozen=True)
class ValidatedMatrix:
    dataset_id: str
    source_kind: str
    month_ends: tuple[str, ...]
    returns: np.ndarray
    attestation_sha256: str


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise TenCandidateRuntimeError(message)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_contract() -> dict[str, Any]:
    _require(_sha(ADAPTER_REVIEW_PATH) == ADAPTER_REVIEW_SHA256, "adapter construction review differs")
    _require(_sha(V1_REJECTION_PATH) == V1_REJECTION_SHA256, "kernel v1 rejection differs")
    _require(_sha(RUNTIME_PATH) == RUNTIME_SHA256, "reviewed runtime source differs")
    review = json.loads(ADAPTER_REVIEW_PATH.read_text(encoding="ascii"))
    verdict = review["verdict"]
    _require(verdict["reader_and_authority_neutral_kernel_construction_and_review_may_proceed"] is True, "kernel construction authority absent")
    _require(verdict["private_path_access_or_real_execution_may_proceed"] is False, "private authority opened")
    return {"valid": True, "candidate_count": 10, "authority_neutral": True, **AUTHORITY}


def _decimal_from_float(value: float) -> Decimal:
    _require(math.isfinite(value), "non-finite numeric input")
    return Decimal(format(float(value), ".12f"))


def _candidate_units() -> tuple[tuple[int, ...], ...]:
    candidates = tuple(
        units
        for units in product(*(range(low, high + 1) for low, high in BOUND_UNITS))
        if sum(units) == 20
    )
    _require(len(candidates) == EXPECTED_GRID_SIZE, "candidate grid size differs")
    return candidates


GRID_UNITS = _candidate_units()


def _month_index(value: str) -> int:
    parsed = date.fromisoformat(value)
    _require(parsed.isoformat() == value, "month end must be canonical ISO date")
    _require(parsed.day == calendar.monthrange(parsed.year, parsed.month)[1], "date must be calendar month end")
    return parsed.year * 12 + parsed.month


def _compile_synthetic_fixture(fixture: Mapping[str, Any]) -> dict[str, Any]:
    validate_contract()
    expected = {"dataset_kind", "dataset_id", "month_ends", "sleeves", "synthetic_returns"}
    if not isinstance(fixture, Mapping) or set(fixture) != expected:
        raise SyntheticOnlyError("only the exact in-memory synthetic fixture schema is accepted")
    if fixture.get("dataset_kind") != "synthetic_fixture":
        raise SyntheticOnlyError("real or unlabelled data rejected before compilation")
    dataset_id = fixture.get("dataset_id")
    _require(isinstance(dataset_id, str) and dataset_id.startswith("synthetic_lower_data_ten_candidate_v3_"), "synthetic dataset id differs")
    _require(tuple(fixture.get("sleeves", ())) == SLEEVES, "sleeve identity or order differs")
    month_ends = fixture.get("month_ends")
    _require(isinstance(month_ends, list) and len(month_ends) == PRIOR_MONTHS + FORWARD_ORIGINS, "fixture must contain exactly 182 months")
    indices = [_month_index(value) for value in month_ends if isinstance(value, str)]
    _require(len(indices) == len(month_ends) and all(b == a + 1 for a, b in zip(indices, indices[1:])), "months must be strictly contiguous")
    returns = np.asarray(fixture.get("synthetic_returns"), dtype=np.float64)
    _require(returns.shape == (182, 6), "synthetic return matrix must be 182 by 6")
    _require(bool(np.isfinite(returns).all()) and bool((returns > -1.0).all()), "synthetic returns must be finite and greater than minus one")
    return {"dataset_id": dataset_id, "month_ends": tuple(month_ends), "returns": returns.copy()}


def _matrix_attestation(dataset_id: str, source_kind: str, month_ends: Sequence[str], returns: np.ndarray) -> str:
    header = json.dumps(
        {"dataset_id": dataset_id, "source_kind": source_kind, "month_ends": list(month_ends), "sleeves": list(SLEEVES)},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")
    matrix_bytes = np.asarray(returns, dtype="<f8", order="C").tobytes(order="C")
    return hashlib.sha256(header + b"\n" + matrix_bytes).hexdigest()


def validate_in_memory_matrix(
    *,
    dataset_id: str,
    month_ends: Sequence[str],
    returns: Sequence[Sequence[float]] | np.ndarray,
) -> ValidatedMatrix:
    """Validate public synthetic data; private provenance cannot be minted here."""
    validate_contract()
    source_kind = "public_synthetic_fixture"
    _require(isinstance(dataset_id, str) and dataset_id.startswith("public_synthetic_fixture_"), "public synthetic dataset identity differs")
    _require(not isinstance(month_ends, (str, bytes)) and len(month_ends) == 182, "matrix must contain exactly 182 months")
    frozen_months = tuple(month_ends)
    indices = [_month_index(value) for value in frozen_months if isinstance(value, str)]
    _require(len(indices) == 182 and all(b == a + 1 for a, b in zip(indices, indices[1:])), "matrix months must be contiguous month ends")
    matrix = np.array(returns, dtype=np.float64, order="C", copy=True)
    _require(matrix.shape == (182, 6), "matrix must be 182 by 6")
    _require(bool(np.isfinite(matrix).all()) and bool((matrix > -1).all()), "matrix returns must be finite and greater than minus one")
    matrix.setflags(write=False)
    return ValidatedMatrix(dataset_id, source_kind, frozen_months, matrix, _matrix_attestation(dataset_id, source_kind, frozen_months, matrix))


def _verify_validated_matrix(matrix: ValidatedMatrix, authority: PrivateExecutionAuthority | None = None) -> None:
    _require(type(matrix) is ValidatedMatrix, "validated matrix object required")
    _require(matrix.source_kind in {"public_synthetic_fixture", "exact_reviewed_private_evidence"}, "matrix provenance differs")
    if matrix.source_kind == "exact_reviewed_private_evidence":
        _require(authority is not None, "private provenance requires an execution capability")
        validate_private_execution_authority(authority)
    _require(matrix.attestation_sha256 == _matrix_attestation(matrix.dataset_id, matrix.source_kind, matrix.month_ends, matrix.returns), "matrix attestation differs")
    _require(matrix.returns.flags.writeable is False, "validated matrix must be immutable")


def _newey_west_half_width(column: np.ndarray) -> float:
    n = len(column)
    centered = column - column.mean()
    lag = min(12, math.floor(4 * (n / 100) ** (2 / 9)))
    long_run = float(np.dot(centered, centered) / n)
    for offset in range(1, lag + 1):
        gamma = float(np.dot(centered[offset:], centered[:-offset]) / n)
        long_run += 2 * (1 - offset / (lag + 1)) * gamma
    standard_error = math.sqrt(max(long_run, 0.0) / n)
    return max(0.005, 1.96 * 12 * standard_error)


def _oas_covariance(sample: np.ndarray) -> np.ndarray:
    n, p = sample.shape
    covariance = np.cov(sample, rowvar=False, ddof=1) * 12
    mu = float(np.trace(covariance) / p)
    trace_s2 = float(np.sum(covariance * covariance.T))
    trace_squared = float(np.trace(covariance) ** 2)
    numerator = (1 - 2 / p) * trace_s2 + trace_squared
    denominator = (n + 1 - 2 / p) * (trace_s2 - trace_squared / p)
    if not math.isfinite(denominator) or denominator <= 0:
        alpha = 1.0
    else:
        alpha = min(1.0, max(0.0, numerator / denominator))
    shrunk = (1 - alpha) * covariance + alpha * mu * np.eye(p)
    try:
        eigenvalues = np.linalg.eigvalsh(shrunk)
    except np.linalg.LinAlgError as exc:
        raise TenCandidateRuntimeError("covariance eigensolver failed") from exc
    maximum = float(eigenvalues[-1])
    minimum = float(eigenvalues[0])
    floor = max(1e-12, maximum * 1e-10 - minimum)
    if minimum <= maximum * 1e-10:
        shrunk = shrunk + np.eye(p) * floor
    _require(bool(np.isfinite(shrunk).all()), "non-finite covariance estimate")
    return shrunk


def _estimate_prior(prior_returns: np.ndarray) -> PriorEstimate:
    sample = np.asarray(prior_returns, dtype=np.float64)
    _require(sample.ndim == 2 and sample.shape[1] == 6 and sample.shape[0] >= PRIOR_MONTHS, "prior sample shape differs")
    _require(bool(np.isfinite(sample).all()) and bool((sample > -1).all()), "invalid prior returns")
    mids = 12 * sample.mean(axis=0)
    widths = np.array([_newey_west_half_width(sample[:, index]) for index in range(6)])
    covariance = _oas_covariance(sample)
    return PriorEstimate(
        tuple(_decimal_from_float(value) for value in mids),
        tuple(_decimal_from_float(value) for value in widths),
        tuple(tuple(_decimal_from_float(value) for value in row) for row in covariance),
    )


def _actual_turnover(weights: Sequence[Decimal], holdings: Sequence[Decimal]) -> Decimal:
    return Decimal("0.5") * sum(abs(weight - holding) for weight, holding in zip(weights, holdings))


def _turnover_is_feasible(turnover: Decimal) -> bool:
    return turnover <= Decimal("0.25")


def _trade_cost(weights: Sequence[Decimal], holdings: Sequence[Decimal]) -> Decimal:
    return sum(abs(weight - holding) * bps / Decimal(10_000) for weight, holding, bps in zip(weights, holdings, TRADE_COST_BPS))


def _robust_variance(weights: Sequence[Decimal], prior: PriorEstimate) -> Decimal:
    return Decimal("1.25") * sum(
        weights[i] * prior.covariance[i][j] * weights[j]
        for i in range(6) for j in range(6)
    )


def _in_risk_band(variance: Decimal, tier: tuple[Decimal, Decimal, bool]) -> bool:
    lower, upper, strict_lower = tier
    lower_ok = variance > lower * lower if strict_lower else variance >= lower * lower
    return lower_ok and variance <= upper * upper


def _candidate_is_better(
    candidate: tuple[Decimal, Decimal, tuple[int, ...], Decimal, Decimal],
    incumbent: tuple[Decimal, Decimal, tuple[int, ...], Decimal, Decimal] | None,
) -> bool:
    if incumbent is None:
        return True
    if candidate[0] != incumbent[0]:
        return candidate[0] > incumbent[0]
    if candidate[1] != incumbent[1]:
        return candidate[1] < incumbent[1]
    return candidate[2] < incumbent[2]


def _select_optimizer_target(prior: PriorEstimate, holdings: Sequence[float], tier_name: str) -> dict[str, Any]:
    validate_contract()
    _require(tier_name in TIERS, "unknown optimizer tier")
    _require(not isinstance(holdings, (str, bytes)) and hasattr(holdings, "__len__") and len(holdings) == len(SLEEVES), "holdings must contain exactly six sleeves")
    h = tuple(_decimal_from_float(value) for value in holdings)
    _require(all(value >= 0 for value in h), "holdings must be nonnegative")
    _require(abs(sum(h) - Decimal(1)) <= QUANTUM * 6, "holdings must sum to one")
    mu_lower = tuple(mid - width for mid, width in zip(prior.mean_mid, prior.mean_half_width))
    best: tuple[Decimal, Decimal, tuple[int, ...], Decimal, Decimal] | None = None
    feasible = 0
    with localcontext() as context:
        context.prec = 50
        for units in GRID_UNITS:
            weights = tuple(Decimal(unit) * GRID_STEP for unit in units)
            turnover = _actual_turnover(weights, h)
            if not _turnover_is_feasible(turnover):
                continue
            variance = _robust_variance(weights, prior)
            if not _in_risk_band(variance, TIERS[tier_name]):
                continue
            feasible += 1
            cost = _trade_cost(weights, h)
            tax = Decimal("0.0035") * (Decimal(1) - weights[-1])
            objective = (
                sum(weight * lower for weight, lower in zip(weights, mu_lower))
                - Decimal("0.5") * variance
                - Decimal(12) * cost
                - tax
            )
            candidate = (objective, turnover, units, variance, cost)
            if _candidate_is_better(candidate, best):
                best = candidate
    if best is None:
        return {"status": "origin_infeasible", "candidates_generated": EXPECTED_GRID_SIZE, "feasible_candidates": 0}
    objective, turnover, units, variance, cost = best
    return {
        "status": "synthetic_target_only",
        "target": tuple(float(Decimal(unit) * GRID_STEP) for unit in units),
        "units": units,
        "objective": format(objective, "f"),
        "actual_one_way_turnover": format(turnover, "f"),
        "robust_variance": format(variance, "f"),
        "one_time_trade_cost": format(cost, "f"),
        "candidates_generated": EXPECTED_GRID_SIZE,
        "feasible_candidates": feasible,
    }


def _apply_origin(target: np.ndarray, origin_return: np.ndarray, cost: float) -> tuple[float, np.ndarray]:
    gross = float(np.dot(target, 1 + origin_return))
    _require(gross > 0 and math.isfinite(gross), "nonpositive gross factor")
    tax = 0.0035 / 12 * (1 - float(target[-1]))
    net_return = gross - 1 - cost - tax
    _require(1 + net_return > 0 and math.isfinite(net_return), "nonpositive net factor")
    return net_return, target * (1 + origin_return) / gross


def _nominal_metrics(ledger: Sequence[Mapping[str, Any]]) -> dict[str, float | int | None]:
    _require(len(ledger) > 0, "an eligible ledger is required for metrics")
    returns = np.asarray([row["net_return"] for row in ledger], dtype=np.float64)
    _require(bool(np.isfinite(returns).all()) and bool((returns > -1).all()), "invalid net return ledger")
    log_factors = np.log1p(returns)
    log_wealth = np.cumsum(log_factors)
    prior_log_peaks = np.maximum.accumulate(np.concatenate(([0.0], log_wealth[:-1])))
    drawdowns = np.expm1(log_wealth - prior_log_peaks)
    threshold = float(np.quantile(returns, 0.05, method="linear"))
    tail = returns[returns <= threshold]

    running_peak = 0.0
    drawdown_start: int | None = None
    longest_recovery = 0
    for index, value in enumerate(log_wealth, start=1):
        if value >= running_peak:
            if drawdown_start is not None:
                longest_recovery = max(longest_recovery, index - drawdown_start)
                drawdown_start = None
            running_peak = float(value)
        elif drawdown_start is None:
            drawdown_start = index - 1
    if drawdown_start is not None:
        longest_recovery = max(longest_recovery, len(log_wealth) - drawdown_start)

    n = len(returns)
    with np.errstate(over="ignore", invalid="ignore"):
        geometric_return = float(np.expm1(log_factors.sum() * 12 / n))
        volatility = float(np.std(returns, ddof=1) * math.sqrt(12)) if n > 1 else None
    result = {
        "nominal_geometric_return": geometric_return,
        "annualized_volatility": volatility,
        "maximum_drawdown": float(min(0.0, drawdowns.min())),
        "expected_shortfall_5pct": float(-tail.mean()),
        "recovery_months": longest_recovery,
        "annualized_turnover": float(12 / n * sum(float(row["turnover"]) for row in ledger)),
        "annualized_trade_cost": float(12 / n * sum(float(row["trade_cost"]) for row in ledger)),
        "annualized_tax_drag": float(12 / n * sum(0.0035 / 12 * (1 - float(row.get("cash_weight", 0.0))) for row in ledger)),
        "failure_probability": None,
    }
    _require(all(value is None or (isinstance(value, int) and not isinstance(value, bool)) or math.isfinite(float(value)) for value in result.values()), "non-finite nominal diagnostic")
    return result


def _static_rebalance_required(anchor: np.ndarray, holdings: np.ndarray, month_end: str, first: bool) -> bool:
    if first:
        return False
    if date.fromisoformat(month_end).month == 1:
        return True
    absolute = np.abs(holdings - anchor)
    relative = np.divide(absolute, anchor, out=np.full(6, np.inf), where=anchor > 0)
    return bool(np.any((anchor > 0) & (absolute > 0.02) & (relative > 0.20)) or np.any((anchor == 0) & (absolute > 0.02)))


def _static_turnover_is_feasible(turnover: float) -> bool:
    return math.isfinite(turnover) and turnover <= 0.25


def _execute_static_synthetic(compiled: Mapping[str, Any], candidate_name: str, authority: PrivateExecutionAuthority | None = None) -> dict[str, Any]:
    validate_contract()
    _require(compiled.get("source_kind") in {"public_synthetic_fixture", "exact_reviewed_private_evidence"}, "compiled provenance differs")
    if compiled["source_kind"] == "exact_reviewed_private_evidence":
        _require(authority is not None, "private static execution capability absent")
        validate_private_execution_authority(authority)
    _require(candidate_name in ANCHORS, "unknown static candidate")
    anchor = np.asarray(ANCHORS[candidate_name], dtype=np.float64)
    holdings = anchor.copy()
    ledger = []
    eligible = True
    reason = None
    failure_event = None
    for offset in range(FORWARD_ORIGINS):
        row = PRIOR_MONTHS + offset
        rebalance = _static_rebalance_required(anchor, holdings, compiled["month_ends"][row], offset == 0)
        target = holdings.copy()
        cost = 0.0
        turnover = 0.0
        if rebalance:
            turnover = 0.5 * float(np.abs(anchor - holdings).sum())
            if not _static_turnover_is_feasible(turnover):
                eligible = False
                reason = "static_per_rebalance_turnover_breach"
                failure_event = {"origin": compiled["month_ends"][row], "measured_one_way_turnover": turnover, "ceiling": 0.25, "trade_executed": False}
                break
            target = anchor.copy()
            cost = sum(abs(float(a - h)) * float(bps) / 10_000 for a, h, bps in zip(anchor, holdings, TRADE_COST_BPS))
        try:
            net_return, holdings = _apply_origin(target, compiled["returns"][row], cost)
        except TenCandidateRuntimeError:
            eligible = False
            reason = "invalid_path_factor"
            failure_event = {"origin": compiled["month_ends"][row], "trade_executed": bool(rebalance), "path_applied": False}
            break
        ledger.append({"origin": compiled["month_ends"][row], "net_return": net_return, "turnover": turnover, "trade_cost": cost, "cash_weight": float(target[-1])})
    final_eligible = eligible and len(ledger) == FORWARD_ORIGINS
    diagnostics = None
    if final_eligible:
        try:
            diagnostics = _nominal_metrics(ledger)
        except TenCandidateRuntimeError:
            final_eligible = False
            reason = "nonfinite_nominal_diagnostic"
            failure_event = {"origin": compiled["month_ends"][-1], "path_complete": True, "diagnostics_admitted": False}
    return {"candidate": f"static_{candidate_name}", "eligible": final_eligible, "failure_reason": reason, "failure_event": failure_event, "canonical_ledger": ledger, "nominal_diagnostics": diagnostics}


def _execute_optimizer_synthetic(compiled: Mapping[str, Any], candidate_name: str, authority: PrivateExecutionAuthority | None = None) -> dict[str, Any]:
    validate_contract()
    _require(compiled.get("source_kind") in {"public_synthetic_fixture", "exact_reviewed_private_evidence"}, "compiled provenance differs")
    if compiled["source_kind"] == "exact_reviewed_private_evidence":
        _require(authority is not None, "private optimizer execution capability absent")
        validate_private_execution_authority(authority)
    _require(candidate_name in ANCHORS, "unknown optimizer candidate")
    holdings = np.asarray(ANCHORS[candidate_name], dtype=np.float64)
    ledger = []
    reason = None
    failure_event = None
    for offset in range(FORWARD_ORIGINS):
        row = PRIOR_MONTHS + offset
        prior = _estimate_prior(compiled["returns"][:row])
        decision = _select_optimizer_target(prior, holdings, candidate_name)
        if decision["status"] != "synthetic_target_only":
            reason = "optimizer_origin_infeasible"
            failure_event = {"origin": compiled["month_ends"][row], "candidates_generated": decision["candidates_generated"], "feasible_candidates": decision["feasible_candidates"], "relaxation_applied": False}
            break
        target = np.asarray(decision["target"], dtype=np.float64)
        cost = float(decision["one_time_trade_cost"])
        try:
            net_return, holdings = _apply_origin(target, compiled["returns"][row], cost)
        except TenCandidateRuntimeError:
            reason = "invalid_path_factor"
            failure_event = {"origin": compiled["month_ends"][row], "target_units": decision["units"], "path_applied": False}
            break
        ledger.append({
            "origin": compiled["month_ends"][row],
            "net_return": net_return,
            "turnover": float(decision["actual_one_way_turnover"]),
            "trade_cost": cost,
            "cash_weight": float(target[-1]),
            "target_units": decision["units"],
        })
    final_eligible = reason is None and len(ledger) == FORWARD_ORIGINS
    diagnostics = None
    if final_eligible:
        try:
            diagnostics = _nominal_metrics(ledger)
        except TenCandidateRuntimeError:
            final_eligible = False
            reason = "nonfinite_nominal_diagnostic"
            failure_event = {"origin": compiled["month_ends"][-1], "path_complete": True, "diagnostics_admitted": False}
    return {"candidate": f"optimizer_{candidate_name}", "eligible": final_eligible, "failure_reason": reason, "failure_event": failure_event, "canonical_ledger": ledger, "nominal_diagnostics": diagnostics}


def _execute_matrix(matrix: ValidatedMatrix, authority: PrivateExecutionAuthority | None = None) -> dict[str, Any]:
    """Execute all ten paths without reading inputs, ranking, or selection."""
    validate_contract()
    _verify_validated_matrix(matrix, authority)
    compiled = {"dataset_id": matrix.dataset_id, "source_kind": matrix.source_kind, "month_ends": matrix.month_ends, "returns": matrix.returns}
    candidates = []
    for name in ANCHORS:
        candidates.append(_execute_static_synthetic(compiled, name, authority))
    for name in ANCHORS:
        candidates.append(_execute_optimizer_synthetic(compiled, name, authority))
    if all(candidate["eligible"] for candidate in candidates):
        uncertainty = _bootstrap_uncertainty(candidates, source_kind=matrix.source_kind, authority=authority)
    else:
        uncertainty = {
            "status": "unavailable_incomplete_candidate_set",
            "partial_intervals_returned": False,
            "ineligible_candidates": [candidate["candidate"] for candidate in candidates if not candidate["eligible"]],
        }
    return {
        "status": "attested_in_memory_matrix_diagnostics_only",
        "dataset_id": compiled["dataset_id"],
        "source_kind": matrix.source_kind,
        "candidates": candidates,
        "nominal_uncertainty": uncertainty,
        "winner": None,
        "ranking": None,
        "Pareto_owner_options": None,
        "authority": dict(AUTHORITY),
    }


def execute_validated_matrix(matrix: ValidatedMatrix) -> dict[str, Any]:
    """Execute public synthetic provenance only."""
    return _execute_matrix(matrix)


def execute_authorized_private_matrix(
    *,
    dataset_id: str,
    month_ends: Sequence[str],
    returns: Sequence[Sequence[float]] | np.ndarray,
    authority: PrivateExecutionAuthority,
) -> dict[str, Any]:
    """Execute exact private provenance only after capability revalidation."""
    validate_private_execution_authority(authority)
    _require(dataset_id == f"exact_reviewed_private_evidence_{EXACT_PRIVATE_INPUT_SHA256}", "exact private dataset identity differs")
    frozen_months = tuple(month_ends)
    indices = [_month_index(value) for value in frozen_months if isinstance(value, str)]
    _require(len(indices) == 182 and all(b == a + 1 for a, b in zip(indices, indices[1:])), "private matrix months differ")
    values = np.array(returns, dtype=np.float64, order="C", copy=True)
    _require(values.shape == (182, 6) and bool(np.isfinite(values).all()) and bool((values > -1).all()), "private matrix values differ")
    values.setflags(write=False)
    matrix = ValidatedMatrix(dataset_id, "exact_reviewed_private_evidence", frozen_months, values, _matrix_attestation(dataset_id, "exact_reviewed_private_evidence", frozen_months, values))
    return _execute_matrix(matrix, authority)


def execute_public_synthetic_equivalence(fixture: Mapping[str, Any]) -> dict[str, Any]:
    """Compile the reviewed public synthetic schema through the neutral kernel."""
    compiled = _compile_synthetic_fixture(fixture)
    matrix = validate_in_memory_matrix(
        dataset_id=f"public_synthetic_fixture_{compiled['dataset_id']}",
        month_ends=compiled["month_ends"],
        returns=compiled["returns"],
    )
    return execute_validated_matrix(matrix)


def _stationary_bootstrap_indices(length: int, block_length: int, replications: int, seed: int) -> np.ndarray:
    _require(length > 0 and block_length in (6, 12, 24) and replications > 0, "bootstrap arguments differ")
    rng = np.random.Generator(np.random.PCG64(seed))
    result = np.empty((replications, length), dtype=np.int64)
    restart_probability = 1 / block_length
    for replication in range(replications):
        current = 0
        for position in range(length):
            restart = bool(rng.random() < restart_probability)
            if position == 0 or restart:
                current = int(rng.integers(0, length))
            else:
                current = (current + 1) % length
            result[replication, position] = current
    return result


BOOTSTRAP_METRICS = (
    "nominal_geometric_return",
    "annualized_volatility",
    "maximum_drawdown",
    "expected_shortfall_5pct",
    "recovery_months",
    "annualized_turnover",
    "annualized_trade_cost",
    "annualized_tax_drag",
)


def _bootstrap_seed(metric: str, block_length: int) -> int:
    material = f"{REVIEWED_EVIDENCE_GATE_SHA256}|{metric}|{block_length}".encode("ascii")
    return int(hashlib.sha256(material).hexdigest()[:16], 16)


def _return_metric_samples(returns: np.ndarray, indices: np.ndarray, metric: str) -> np.ndarray:
    sample = returns[indices]
    replications, length = sample.shape
    if metric == "nominal_geometric_return":
        _require(bool((sample > -1).all()), "invalid bootstrap return factor")
        with np.errstate(over="ignore", invalid="ignore"):
            return np.expm1(np.log1p(sample).sum(axis=1) * (12 / length))
    if metric == "annualized_volatility":
        return np.std(sample, axis=1, ddof=1) * math.sqrt(12)
    if metric == "maximum_drawdown":
        log_wealth = np.cumsum(np.log1p(sample), axis=1)
        prior_peak = np.maximum.accumulate(np.concatenate((np.zeros((replications, 1)), log_wealth[:, :-1]), axis=1), axis=1)
        return np.minimum(0.0, np.min(np.expm1(log_wealth - prior_peak), axis=1))
    if metric == "expected_shortfall_5pct":
        threshold = np.quantile(sample, 0.05, axis=1, method="linear")
        mask = sample <= threshold[:, None]
        counts = mask.sum(axis=1)
        _require(bool((counts > 0).all()), "empty expected-shortfall bootstrap tail")
        return -(np.where(mask, sample, 0.0).sum(axis=1) / counts)
    if metric == "recovery_months":
        wealth = np.cumsum(np.log1p(sample), axis=1)
        running_peak = np.zeros(replications, dtype=np.float64)
        start = np.full(replications, -1, dtype=np.int64)
        longest = np.zeros(replications, dtype=np.int64)
        for position in range(length):
            value = wealth[:, position]
            recovered = value >= running_peak
            active_recovery = recovered & (start >= 0)
            longest[active_recovery] = np.maximum(longest[active_recovery], position + 1 - start[active_recovery])
            start[active_recovery] = -1
            running_peak[recovered] = value[recovered]
            newly_underwater = (~recovered) & (start < 0)
            start[newly_underwater] = position
        unrecovered = start >= 0
        longest[unrecovered] = np.maximum(longest[unrecovered], length - start[unrecovered])
        return longest.astype(np.float64)
    raise TenCandidateRuntimeError(f"unsupported return bootstrap metric: {metric}")


def _candidate_metric_samples(candidate: Mapping[str, Any], indices: np.ndarray, metric: str) -> np.ndarray:
    ledger = candidate["canonical_ledger"]
    if metric in BOOTSTRAP_METRICS[:5]:
        values = np.asarray([row["net_return"] for row in ledger], dtype=np.float64)
        return _return_metric_samples(values, indices, metric)
    if metric == "annualized_turnover":
        values = np.asarray([row["turnover"] for row in ledger], dtype=np.float64)
    elif metric == "annualized_trade_cost":
        values = np.asarray([row["trade_cost"] for row in ledger], dtype=np.float64)
    elif metric == "annualized_tax_drag":
        values = np.asarray([0.0035 / 12 * (1 - row["cash_weight"]) for row in ledger], dtype=np.float64)
    else:
        raise TenCandidateRuntimeError(f"unknown bootstrap metric: {metric}")
    return 12 * values[indices].mean(axis=1)


def _bootstrap_uncertainty(candidates: Sequence[Mapping[str, Any]], *, source_kind: str, authority: PrivateExecutionAuthority | None = None) -> dict[str, Any]:
    """Compute fixed-path paired uncertainty without rerunning any strategy."""
    validate_contract()
    _require(source_kind in {"public_synthetic_fixture", "exact_reviewed_private_evidence"}, "bootstrap provenance differs")
    if source_kind == "exact_reviewed_private_evidence":
        _require(authority is not None, "private bootstrap capability absent")
        validate_private_execution_authority(authority)
    _require(len(candidates) == 10, "uncertainty requires the complete ten-candidate set")
    expected_names = [f"static_{name}" for name in ANCHORS] + [f"optimizer_{name}" for name in ANCHORS]
    _require([candidate.get("candidate") for candidate in candidates] == expected_names, "candidate order or identity differs")
    _require(all(candidate.get("eligible") is True and len(candidate.get("canonical_ledger", ())) == FORWARD_ORIGINS for candidate in candidates), "uncertainty requires ten complete eligible ledgers")

    candidate_intervals: dict[str, dict[str, list[float]]] = {name: {} for name in expected_names}
    difference_intervals: dict[str, dict[str, list[float]]] = {name: {} for name in ANCHORS}
    for metric in BOOTSTRAP_METRICS:
        candidate_bounds = {name: [math.inf, -math.inf] for name in expected_names}
        difference_bounds = {name: [math.inf, -math.inf] for name in ANCHORS}
        for block_length in (6, 12, 24):
            indices = _stationary_bootstrap_indices(FORWARD_ORIGINS, block_length, 20_000, _bootstrap_seed(metric, block_length))
            samples = np.vstack([_candidate_metric_samples(candidate, indices, metric) for candidate in candidates])
            _require(bool(np.isfinite(samples).all()), "invalid bootstrap resample")
            for index, name in enumerate(expected_names):
                lower, upper = np.quantile(samples[index], [0.025, 0.975], method="linear")
                candidate_bounds[name][0] = min(candidate_bounds[name][0], float(lower))
                candidate_bounds[name][1] = max(candidate_bounds[name][1], float(upper))
            for index, name in enumerate(ANCHORS):
                differences = samples[5 + index] - samples[index]
                lower, upper = np.quantile(differences, [0.025, 0.975], method="linear")
                difference_bounds[name][0] = min(difference_bounds[name][0], float(lower))
                difference_bounds[name][1] = max(difference_bounds[name][1], float(upper))
        for name in expected_names:
            candidate_intervals[name][metric] = candidate_bounds[name]
        for name in ANCHORS:
            difference_intervals[name][metric] = difference_bounds[name]
    return {
        "status": "fixed_path_uncertainty_only",
        "replications_per_block_length": 20_000,
        "block_lengths": [6, 12, 24],
        "strategy_rerun_inside_bootstrap": False,
        "candidate_intervals": candidate_intervals,
        "paired_optimizer_minus_static_intervals": difference_intervals,
        "winner": None,
        "ranking": None,
    }


__all__ = ["ValidatedMatrix", "execute_authorized_private_matrix", "execute_public_synthetic_equivalence", "execute_validated_matrix", "validate_contract", "validate_in_memory_matrix"]

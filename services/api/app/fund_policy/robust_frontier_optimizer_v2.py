"""Dependency-free, exact-grid robust-frontier optimizer v2.

Only explicitly synthetic in-memory fixtures may be compiled or executed. The
returned weights are synthetic test evidence and carry no real optimizer,
policy, allocation, capital, order, or trade authority.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation, localcontext
from itertools import product
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-robust-frontier-optimizer-prereg-v2-2026-08-08.json"
REVIEW_PATH = REPO_ROOT / "docs/fund/stage4-hybrid-foundation-manifest-v3-independent-review-2026-08-08.json"
REVIEW_SHA256 = "7885cf4fb328fdc8eea7998f98de002bda0209be43bb9340aaaf199eba204d16"
ARTIFACT_SHA256 = "4cd4ee8cb13ccc6739182ecd3d046e6dc639bfdd732897625b47e5c7daef1666"
SEMANTIC_SHA256 = "ae7c71174b00ee1099535b12697270ff46337c90702c0d93f2fa498c18ef3ca0"
MAX_RAW_BYTES = 128_000
MAX_CANDIDATES = 3_370
DECIMAL_PRECISION = 50
GRID_STEP = Decimal("0.05")
GRID_SUM_UNITS = 20
SLEEVES = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
BOUND_UNITS = ((2, 16), (0, 10), (0, 5), (0, 3), (0, 2), (2, 6))
TIERS = {
    "defensive": (Decimal("0.00"), Decimal("0.075"), False),
    "balanced": (Decimal("0.075"), Decimal("0.10"), True),
    "growth": (Decimal("0.10"), Decimal("0.12"), True),
    "aggressive": (Decimal("0.12"), Decimal("0.15"), True),
    "maximum_liquid_growth": (Decimal("0.15"), Decimal("0.20"), True),
}
PRODUCT_COST_BPS = tuple(Decimal(value) for value in (12, 15, 20, 20, 25, 5))
TRADE_COST_BPS = tuple(Decimal(value) for value in (8, 8, 10, 12, 15, 2))
AUTHORITY = {
    "synthetic_fixture_compilation_authorized": True,
    "synthetic_fixture_execution_authorized": True,
    "real_prior_access_authorized": False,
    "real_outcome_access_authorized": False,
    "real_optimizer_execution_authorized": False,
    "optimizer_weights_authorized": False,
    "policy_weights_approved": False,
    "instrument_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


class RobustFrontierV2Error(ValueError):
    """Base fail-closed error for the frozen v2 package."""


class SyntheticOnlyError(RobustFrontierV2Error):
    """Raised before compilation for real or unlabelled input."""


class InfeasibleProblemError(RobustFrontierV2Error):
    """Raised after complete enumeration finds no feasible grid point."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RobustFrontierV2Error(message)


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RobustFrontierV2Error(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise RobustFrontierV2Error(f"non-finite JSON number: {value}")


def _parse_json(raw: bytes) -> dict[str, Any]:
    _require(len(raw) <= MAX_RAW_BYTES, "preregistration exceeds byte limit")
    try:
        payload = json.loads(
            raw.decode("ascii"),
            object_pairs_hook=_strict_object,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RobustFrontierV2Error("invalid ASCII JSON preregistration") from exc
    _require(isinstance(payload, dict), "preregistration must be a JSON object")
    return payload


def _read_regular_file(path: Path, root: Path) -> bytes:
    root = root.resolve()
    _require(not path.is_symlink(), f"symlink is not permitted: {path}")
    resolved = path.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise RobustFrontierV2Error(f"path escapes repository: {path}") from exc
    _require(resolved.is_file(), f"regular file required: {path}")
    return resolved.read_bytes()


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    expected_fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "remediates", "results_blind_boundary", "sleeves", "objective", "finite_grid",
        "risk_and_constraints", "cost_and_tax", "synthetic_fixture_contract",
        "runtime_and_failure", "authority",
    }
    _require(isinstance(document, Mapping) and set(document) == expected_fields, "v2 schema differs")
    _require(
        (document["schema_version"], document["artifact"], document["owner_profile_id"])
        == ("2.0", "stage4_robust_frontier_optimizer_prereg_v2", "pilot_project_owner_personal_fund"),
        "v2 identity differs",
    )
    remediation = document["remediates"]
    _require(remediation["review_sha256"] == REVIEW_SHA256, "review binding differs")
    _require(remediation["finding_ids"] == [
        "P1_optimizer_tie_break_and_dependency_environment_are_not_fully_frozen",
        "P1_manifest_optimizer_authority_conflicts_with_bound_subpackage",
    ], "finding binding differs")
    _require(tuple(document["sleeves"]) == SLEEVES, "sleeve order differs")

    boundary = document["results_blind_boundary"]
    _require(boundary["permitted_input"] == "in_memory_deterministic_synthetic_fixture_only", "input boundary differs")
    for key in ("real_prior_values_accessed", "real_outcome_values_accessed", "backtest_or_calibration_run"):
        _require(boundary[key] is False, f"results-blind boundary opened: {key}")
    _require(boundary["file_database_network_environment_brokerage_or_portfolio_reads_permitted"] is False, "external reads opened")

    objective = document["objective"]
    _require(objective["direction"] == "maximize", "objective direction differs")
    _require(objective["covariance_uncertainty_multiplier"] == "1.25", "uncertainty multiplier differs")
    _require(objective["objective_equivalence"] == "exact_Decimal_equality_no_tolerance", "objective equality differs")
    _require((objective["decimal_context_precision"], objective["maximum_input_significant_digits"], objective["maximum_input_decimal_places"]) == (50, 16, 12), "decimal arithmetic contract differs")

    grid = document["finite_grid"]
    _require((grid["weight_step"], grid["sum_units"], grid["candidate_universe_size"]) == ("0.05", 20, MAX_CANDIDATES), "finite grid differs")
    _require(tuple(tuple(pair) for pair in grid["sleeve_bound_units_in_order"]) == BOUND_UNITS, "grid bounds differ")
    _require(grid["tie_break_order"] == [
        "higher_exact_frozen_objective",
        "lower_exact_one_way_turnover_grid_units",
        "lexicographically_smaller_integer_weight_vector_in_frozen_sleeve_order",
    ], "tie-break differs")
    _require(grid["randomness_permitted"] is False and grid["early_termination_permitted"] is False, "complete enumeration opened")

    constraints = document["risk_and_constraints"]
    _require(constraints["one_way_turnover_ceiling"] == "0.25", "turnover ceiling differs")
    _require(constraints["minimum_cash_and_tax_reserve_weight"] == "0.10", "cash reserve differs")
    expected_bands = {
        name: {"lower": str(lower), "lower_operator": ">" if strict else ">=", "upper": str(upper), "upper_operator": "<="}
        for name, (lower, upper, strict) in TIERS.items()
    }
    _require(constraints["tier_bands"] == expected_bands, "risk bands differ")

    costs = document["cost_and_tax"]
    _require(tuple(costs["annual_product_cost_bps_by_sleeve"]) == tuple(map(int, PRODUCT_COST_BPS)), "product costs differ")
    _require(tuple(costs["one_way_trade_cost_bps_by_sleeve"]) == tuple(map(int, TRADE_COST_BPS)), "trade costs differ")
    _require(costs["research_tax_drag_rate"] == "0.0035" and costs["override_permitted"] is False, "cost or tax differs")

    runtime = document["runtime_and_failure"]
    _require(runtime["external_dependencies"] == [], "external dependency introduced")
    _require(runtime["accepted_python_runtime"] == "CPython_3.10_or_later_standard_library_only", "Python runtime differs")
    _require((runtime["maximum_candidates_generated"], runtime["required_candidates_generated"]) == (MAX_CANDIDATES, MAX_CANDIDATES), "runtime candidate limit differs")
    _require(runtime["wall_clock_timeout"] is None, "machine-dependent timeout introduced")
    _require(document["authority"] == AUTHORITY, "authority differs")
    semantic = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    _require(hashlib.sha256(semantic).hexdigest() == SEMANTIC_SHA256, "v2 semantics differ")


def load_canonical_preregistration() -> dict[str, Any]:
    raw = _read_regular_file(DEFAULT_PATH, REPO_ROOT)
    _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "v2 preregistration byte hash differs")
    review_raw = _read_regular_file(REVIEW_PATH, REPO_ROOT)
    _require(hashlib.sha256(review_raw).hexdigest() == REVIEW_SHA256, "bound independent review differs")
    document = _parse_json(raw)
    validate_preregistration_semantics(document)
    return document


def validate_preregistration(raw: bytes | None = None) -> dict[str, Any]:
    canonical = load_canonical_preregistration()
    if raw is not None:
        _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "v2 exact artifact differs")
        candidate = _parse_json(raw)
        validate_preregistration_semantics(candidate)
        _require(candidate == canonical, "v2 preregistration differs from canonical")
    return {"valid": True, "dependency_free": True, "candidate_universe_size": MAX_CANDIDATES, **AUTHORITY}


def _decimal(value: Any, label: str) -> Decimal:
    _require(isinstance(value, (int, float, str, Decimal)) and not isinstance(value, bool), f"{label} must be decimal-like")
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise RobustFrontierV2Error(f"{label} must be decimal-like") from exc
    _require(number.is_finite(), f"{label} must be finite")
    normalized = number.normalize()
    _require(len(normalized.as_tuple().digits) <= 16, f"{label} exceeds significant-digit limit")
    _require(normalized.as_tuple().exponent >= -12, f"{label} exceeds decimal-place limit")
    return number


def _vector(value: Any, label: str, low: Decimal, high: Decimal) -> tuple[Decimal, ...]:
    _require(isinstance(value, list) and len(value) == len(SLEEVES), f"{label} must have six entries")
    result = tuple(_decimal(item, f"{label}[{index}]") for index, item in enumerate(value))
    _require(all(low <= item <= high for item in result), f"{label} outside frozen bounds")
    return result


def _positive_definite(matrix: Sequence[Sequence[Decimal]]) -> bool:
    size = len(matrix)
    lower = [[Decimal(0) for _ in range(size)] for _ in range(size)]
    diagonal = [Decimal(0) for _ in range(size)]
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        for i in range(size):
            lower[i][i] = Decimal(1)
            for j in range(i):
                numerator = matrix[i][j] - sum(lower[i][k] * lower[j][k] * diagonal[k] for k in range(j))
                if diagonal[j] == 0:
                    return False
                lower[i][j] = numerator / diagonal[j]
            diagonal[i] = matrix[i][i] - sum(lower[i][k] * lower[i][k] * diagonal[k] for k in range(i))
            if diagonal[i] <= 0:
                return False
    return True


def _weight_units(value: Any) -> tuple[int, ...]:
    _require(isinstance(value, Mapping) and tuple(value) == SLEEVES, "predecision weight sleeve order differs")
    units = []
    for sleeve, bounds in zip(SLEEVES, BOUND_UNITS):
        weight = _decimal(value[sleeve], f"predecision_weights.{sleeve}")
        quotient = weight / GRID_STEP
        _require(quotient == quotient.to_integral_value(), "predecision weights must use exact 0.05 grid")
        unit = int(quotient)
        _require(bounds[0] <= unit <= bounds[1], "predecision weights violate frozen bounds")
        units.append(unit)
    _require(sum(units) == GRID_SUM_UNITS, "predecision weights must sum to one")
    return tuple(units)


def compile_synthetic_problem(fixture: Mapping[str, Any], tier: str) -> dict[str, Any]:
    """Validate and compile one in-memory synthetic fixture without external reads."""
    expected = {"dataset_kind", "dataset_id", "synthetic_mu_mid", "return_half_width", "synthetic_shrunk_covariance", "predecision_weights"}
    _require(isinstance(fixture, Mapping) and set(fixture) == expected, "synthetic fixture schema differs")
    if fixture.get("dataset_kind") != "synthetic_fixture":
        raise SyntheticOnlyError("real or unlabelled input rejected before compilation")
    dataset_id = fixture.get("dataset_id")
    _require(isinstance(dataset_id, str) and dataset_id.startswith("synthetic_robust_frontier_v2_"), "synthetic dataset id differs")
    _require(tier in TIERS, "unknown risk tier")
    mids = _vector(fixture["synthetic_mu_mid"], "synthetic_mu_mid", Decimal("-0.05"), Decimal("0.15"))
    widths = _vector(fixture["return_half_width"], "return_half_width", Decimal("0.005"), Decimal("0.10"))

    raw_matrix = fixture["synthetic_shrunk_covariance"]
    _require(isinstance(raw_matrix, list) and len(raw_matrix) == len(SLEEVES), "covariance must be 6 by 6")
    matrix = tuple(
        tuple(_decimal(item, f"covariance[{i}][{j}]") for j, item in enumerate(row))
        for i, row in enumerate(raw_matrix)
        if isinstance(row, list) and len(row) == len(SLEEVES)
    )
    _require(len(matrix) == len(SLEEVES), "covariance must be 6 by 6")
    _require(all(abs(item) <= Decimal("0.25") for row in matrix for item in row), "covariance entry outside frozen bound")
    _require(all(matrix[i][j] == matrix[j][i] for i in range(6) for j in range(6)), "covariance must be symmetric")
    _require(_positive_definite(matrix), "covariance must be positive definite")
    lower, upper, strict_lower = TIERS[tier]
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        robust = tuple(tuple(item * Decimal("1.25") for item in row) for row in matrix)
        return {
            "compiler_version": "robust_frontier_optimizer_v2",
            "dataset_id": dataset_id,
            "tier": tier,
            "mu_lower": tuple(mid - width for mid, width in zip(mids, widths)),
            "robust_covariance": robust,
            "predecision_units": _weight_units(fixture["predecision_weights"]),
            "risk_lower_squared": lower * lower,
            "risk_lower_strict": strict_lower,
            "risk_upper_squared": upper * upper,
            "candidate_universe_size": MAX_CANDIDATES,
            "authority": dict(AUTHORITY),
        }


def _candidate_units() -> Iterable[tuple[int, ...]]:
    ranges = (range(low, high + 1) for low, high in BOUND_UNITS)
    for units in product(*ranges):
        if sum(units) == GRID_SUM_UNITS:
            yield units


def _variance(units: Sequence[int], problem: Mapping[str, Any]) -> Decimal:
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        weights = tuple(Decimal(unit) * GRID_STEP for unit in units)
        return sum(
            weights[i] * problem["robust_covariance"][i][j] * weights[j]
            for i in range(6) for j in range(6)
        )


def _turnover_grid_units(units: Sequence[int], previous: Sequence[int]) -> int:
    return sum(abs(unit - old) for unit, old in zip(units, previous))


def _is_feasible(units: Sequence[int], problem: Mapping[str, Any]) -> bool:
    turnover_units = _turnover_grid_units(units, problem["predecision_units"])
    if turnover_units > 10:
        return False
    variance = _variance(units, problem)
    if variance > problem["risk_upper_squared"]:
        return False
    if problem["risk_lower_strict"]:
        return variance > problem["risk_lower_squared"]
    return variance >= problem["risk_lower_squared"]


def _objective(units: Sequence[int], problem: Mapping[str, Any]) -> Decimal:
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        weights = tuple(Decimal(unit) * GRID_STEP for unit in units)
        previous = tuple(Decimal(unit) * GRID_STEP for unit in problem["predecision_units"])
        robust_return = sum(value * weight for value, weight in zip(problem["mu_lower"], weights))
        product_cost = sum(weight * bps / Decimal(10_000) for weight, bps in zip(weights, PRODUCT_COST_BPS))
        trade_cost = sum(abs(weight - old) * bps / Decimal(10_000) for weight, old, bps in zip(weights, previous, TRADE_COST_BPS))
        tax_drag = Decimal("0.0035") * sum(weights[:-1])
        return robust_return - Decimal("0.5") * _variance(units, problem) - product_cost - trade_cost - tax_drag


def _candidate_is_better(candidate: tuple[Decimal, int, tuple[int, ...]], incumbent: tuple[Decimal, int, tuple[int, ...]] | None) -> bool:
    if incumbent is None:
        return True
    candidate_objective, candidate_turnover, candidate_units = candidate
    incumbent_objective, incumbent_turnover, incumbent_units = incumbent
    if candidate_objective != incumbent_objective:
        return candidate_objective > incumbent_objective
    if candidate_turnover != incumbent_turnover:
        return candidate_turnover < incumbent_turnover
    return candidate_units < incumbent_units


def execute_synthetic(fixture: Mapping[str, Any], tier: str) -> dict[str, Any]:
    """Completely enumerate the frozen grid for a synthetic fixture."""
    problem = compile_synthetic_problem(fixture, tier)
    best: tuple[Decimal, int, tuple[int, ...]] | None = None
    generated = 0
    feasible = 0
    for units in _candidate_units():
        generated += 1
        if generated > MAX_CANDIDATES:
            raise RobustFrontierV2Error("candidate runtime limit exceeded; no solution")
        if not _is_feasible(units, problem):
            continue
        feasible += 1
        candidate = (_objective(units, problem), _turnover_grid_units(units, problem["predecision_units"]), units)
        if _candidate_is_better(candidate, best):
            best = candidate
    _require(generated == MAX_CANDIDATES, "incomplete candidate enumeration; no solution")
    if best is None:
        raise InfeasibleProblemError("tier infeasible after complete enumeration; no weights")
    objective, turnover_units, units = best
    weights = tuple(Decimal(unit) * GRID_STEP for unit in units)
    return {
        "status": "synthetic_fixture_solution_only",
        "dataset_id": problem["dataset_id"],
        "tier": tier,
        "synthetic_weight_units": dict(zip(SLEEVES, units)),
        "synthetic_weights": dict(zip(SLEEVES, (format(weight, ".2f") for weight in weights))),
        "exact_objective": format(objective, "f"),
        "exact_robust_variance": format(_variance(units, problem), "f"),
        "one_way_turnover": format(Decimal(turnover_units) / Decimal(40), ".3f"),
        "candidates_generated": generated,
        "feasible_candidates": feasible,
        "tie_break": "objective_then_turnover_then_lexicographic_exact",
        "authority": dict(AUTHORITY),
    }


__all__ = [
    "ARTIFACT_SHA256", "AUTHORITY", "BOUND_UNITS", "DEFAULT_PATH", "GRID_STEP",
    "InfeasibleProblemError", "MAX_CANDIDATES", "REPO_ROOT", "RobustFrontierV2Error",
    "SEMANTIC_SHA256", "SLEEVES", "SyntheticOnlyError", "TIERS", "compile_synthetic_problem",
    "execute_synthetic", "load_canonical_preregistration", "validate_preregistration",
    "validate_preregistration_semantics",
]

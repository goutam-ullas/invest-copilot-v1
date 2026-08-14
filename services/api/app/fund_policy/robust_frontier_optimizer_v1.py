"""Frozen, results-blind robust-frontier optimizer methodology v1.

Only synthetic fixtures can cross this module's compiler/executor boundary.  The
module validates methodology; it does not approve weights or connect to any
portfolio, outcome, instrument, order, or trading system.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-robust-frontier-optimizer-prereg-v1-2026-08-08.json"
ARTIFACT_SHA256 = "653f78076b3c033df799decc9d8fcc2b814b1efa55965c09590292cd3ed04feb"
SEMANTIC_SHA256 = "178ee98fcc08026dac6f3c23d85ff65ff6c75d7d71e6d0ab8f98eac7a4d02efb"
REVIEW_PATH = "docs/fund/stage4-hybrid-risk-frontier-prereg-v2-independent-review-2026-08-08.json"
REVIEW_SHA256 = "46c9295973dda3df9fb0d6ca9b9764424c7e317e1a8d865dcb57955bd0f32456"
SLEEVES = (
    "global_public_equity",
    "eur_high_quality_nominal_bonds",
    "global_inflation_linked_bonds_eur_hedged",
    "gold",
    "broad_commodities",
    "eur_cash_and_short_sovereigns",
)
TIERS = ("defensive", "balanced", "growth", "aggressive", "maximum_liquid_growth")
BOUNDS = (
    (0.10, 0.80), (0.00, 0.50), (0.00, 0.25),
    (0.00, 0.15), (0.00, 0.10), (0.10, 0.30),
)
RISK_BUDGETS = {
    "defensive": (0.00, 0.075, False),
    "balanced": (0.075, 0.10, True),
    "growth": (0.10, 0.12, True),
    "aggressive": (0.12, 0.15, True),
    "maximum_liquid_growth": (0.15, 0.20, True),
}
PRODUCT_COST_BPS = (12.0, 15.0, 20.0, 20.0, 25.0, 5.0)
TRADE_COST_BPS = (8.0, 8.0, 10.0, 12.0, 15.0, 2.0)
MAX_RAW_BYTES = 128_000


class RobustFrontierValidationError(ValueError):
    """Raised when the frozen contract or a synthetic fixture fails closed."""


class SolverUnavailableError(RuntimeError):
    """Raised when synthetic execution is requested without NumPy and SciPy."""


class SyntheticOnlyError(RobustFrontierValidationError):
    """Raised before compilation when an input is not explicitly synthetic."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RobustFrontierValidationError(message)


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RobustFrontierValidationError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise RobustFrontierValidationError(f"non-finite JSON number: {value}")


def _parse_json(raw: bytes) -> dict[str, Any]:
    _require(len(raw) <= MAX_RAW_BYTES, "preregistration exceeds byte limit")
    try:
        payload = json.loads(
            raw.decode("ascii"), object_pairs_hook=_strict_object,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RobustFrontierValidationError("invalid ASCII JSON preregistration") from exc
    _require(isinstance(payload, dict), "preregistration must be a JSON object")
    return payload


def _read_regular_file(path: Path, *, root: Path) -> bytes:
    root = root.resolve()
    _require(not path.is_symlink(), f"symlink is not permitted: {path}")
    resolved = path.resolve(strict=True)
    _require(resolved.is_relative_to(root), f"path escapes repository: {path}")
    _require(resolved.is_file(), f"regular file required: {path}")
    return resolved.read_bytes()


def validate_preregistration_semantics(document: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> None:
    required = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "status", "purpose",
        "remediates", "results_blind_freeze", "sleeves", "objective", "sleeve_bounds",
        "tier_risk_budgets", "forward_prior_contract", "covariance_contract", "constraints",
        "tax_cost_turnover", "solver_contract", "infeasibility_and_failure",
        "synthetic_executor_boundary", "execution_gates", "authority",
    }
    _require(set(document) == required, "optimizer preregistration schema differs")
    semantic_bytes = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    _require(hashlib.sha256(semantic_bytes).hexdigest() == SEMANTIC_SHA256, "optimizer preregistration semantics differ")
    identity = (
        document.get("schema_version"), document.get("artifact"), document.get("as_of_date"),
        document.get("owner_profile_id"), document.get("status"),
    )
    _require(identity == (
        "1.0", "stage4_robust_frontier_optimizer_prereg_v1", "2026-08-08",
        "pilot_project_owner_personal_fund",
        "results_blind_optimizer_methodology_frozen_pending_independent_review_and_owner_acceptance",
    ), "optimizer preregistration identity differs")

    remediation = document["remediates"]
    _require(remediation == {
        "review_path": REVIEW_PATH,
        "review_sha256": REVIEW_SHA256,
        "finding_id": "P1_optimizer_design_can_leak_prior_outcomes_and_is_materially_under_specified",
    }, "optimizer remediation binding differs")
    review_raw = _read_regular_file(repo_root / REVIEW_PATH, root=repo_root)
    _require(hashlib.sha256(review_raw).hexdigest() == REVIEW_SHA256, "bound hybrid v2 review differs")

    blind = document["results_blind_freeze"]
    _require(blind["frozen_before_real_outcome_access"] is True, "results-blind freeze is not asserted")
    for key in (
        "outcome_values_accessed", "backtest_or_calibration_run", "real_forward_prior_values_accessed",
        "real_return_history_accessed", "brokerage_or_portfolio_state_accessed",
    ):
        _require(blind[key] is False, f"results-blind boundary opened: {key}")
    _require(blind["permitted_executor_input_class"] == "deterministic_synthetic_only", "executor input boundary differs")
    _require(blind["any_real_input_requires_new_preregistration_independent_review_and_owner_acceptance"] is True, "real-input gate differs")

    _require(tuple(document["sleeves"]) == SLEEVES, "sleeve order differs")
    objective = document["objective"]
    _require(objective["direction"] == "maximize", "objective direction differs")
    _require(objective["name"] == "worst_case_after_cost_after_tax_second_order_log_growth_proxy", "objective differs")
    _require(objective["not_a_calibrated_return_claim"] is True, "objective claim label differs")

    bounds = document["sleeve_bounds"]
    _require(tuple(bounds) == SLEEVES, "sleeve-bound order differs")
    _require(tuple(tuple(bounds[name]) for name in SLEEVES) == BOUNDS, "sleeve bounds differ")
    _require(sum(low for low, _ in BOUNDS) <= 1.0 <= sum(high for _, high in BOUNDS), "sleeve bounds are structurally infeasible")

    risk = document["tier_risk_budgets"]
    _require(risk["labels_are_uncalibrated_research_hypotheses_not_risk_promises"] is True, "tier labels imply calibration")
    _require(risk["current_mandate_partition"] == "robust_volatility_less_than_or_equal_to_0.10", "current mandate partition differs")
    _require(risk["amendment_required_partition"] == "robust_volatility_strictly_greater_than_0.10", "above-mandate partition differs")
    _require(risk["exactly_0.10_is_within_current_mandate_research"] is True and risk["above_mandate_must_exceed_0.10"] is True, "10 percent separation differs")
    tiers = risk["tiers"]
    _require(tuple(tiers) == TIERS, "risk tier order differs")
    for name, (lower, upper, strict_lower) in RISK_BUDGETS.items():
        tier = tiers[name]
        expected_class = "within_current_mandate_research" if upper <= 0.10 else "amendment_required_research"
        _require(
            (tier["lower"], tier["upper"], tier["lower_operator"], tier["upper_operator"], tier["mandate_class"])
            == (lower, upper, ">" if strict_lower else ">=", "<=", expected_class),
            f"risk budget differs: {name}",
        )

    prior = document["forward_prior_contract"]
    _require(prior["panel_as_of_cutoff_utc"] == "2026-08-07T23:59:59Z", "forward-prior cutoff differs")
    _require(prior["horizon_years"] == 10 and prior["currency"] == "EUR", "forward-prior horizon or currency differs")
    _require(prior["revision_policy"] == "retain_exact_selected_source_vintage_no_revisions_or_backfills", "forward-prior revision policy differs")
    _require(prior["real_panel_values_are_not_frozen_or_authorized_by_this_methodology"] is True, "real prior values appear authorized")

    covariance = document["covariance_contract"]
    _require((covariance["lookback_observations"], covariance["annualization_factor"], covariance["shrinkage_intensity"], covariance["worst_case_multiplier"]) == (60, 12, 0.50, 1.25), "covariance contract differs")
    _require(covariance["missing_data"] == "complete_case_across_all_sleeves_or_fail_closed", "covariance missing-data rule differs")

    constraints = document["constraints"]
    _require((constraints["fully_invested_sum"], constraints["minimum_cash_and_tax_reserve_weight"], constraints["one_way_turnover_ceiling"]) == (1.0, 0.10, 0.25), "numeric constraints differ")
    _require(constraints["long_only"] is True and constraints["leverage_permitted"] is False, "long-only or leverage constraint differs")
    _require(constraints["all_bounds_and_risk_budgets_are_hard_constraints"] is True, "hard-constraint rule differs")

    costs = document["tax_cost_turnover"]
    _require(tuple(costs["annual_product_cost_bps_by_sleeve"]) == PRODUCT_COST_BPS, "product costs differ")
    _require(tuple(costs["one_way_trade_cost_bps_by_sleeve"]) == TRADE_COST_BPS, "trade costs differ")
    _require(costs["research_tax_drag_rate"] == 0.0035 and costs["cost_or_tax_override_permitted"] is False, "tax/cost contract differs")

    solver = document["solver_contract"]
    _require(solver["solver"] == "scipy.optimize.minimize_SLSQP", "solver differs")
    _require((solver["finite_difference_step"], solver["function_tolerance"], solver["maximum_iterations"]) == (1e-8, 1e-12, 2000), "solver tolerances differ")
    _require(solver["multiple_starts_or_solver_fallbacks_permitted"] is False, "solver fallback opened")
    _require(solver["tie_break_order"] == ["higher_frozen_objective_including_regularizer", "lower_one_way_turnover", "lexicographically_smaller_weight_vector_in_sleeve_order"], "tie-break differs")

    failure = document["infeasibility_and_failure"]
    _require(failure["silent_constraint_relaxation_permitted"] is False and failure["manual_weight_edit_permitted"] is False, "failure behavior permits discretion")
    boundary = document["synthetic_executor_boundary"]
    _require(boundary["required_dataset_kind"] == "synthetic_fixture", "synthetic dataset kind differs")
    _require(boundary["file_database_network_brokerage_or_environment_data_reads_permitted"] is False, "external input reads opened")

    authority = document["authority"]
    expected_true = {"methodology_frozen", "synthetic_validation_and_compilation_authorized", "synthetic_optimizer_execution_authorized_when_dependencies_present"}
    _require({key for key, value in authority.items() if value is True} == expected_true, "optimizer authority differs")
    _require(all(value is False for key, value in authority.items() if key not in expected_true), "optimizer authority opened")


def load_canonical_preregistration(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    raw = _read_regular_file(repo_root / DEFAULT_PATH.relative_to(REPO_ROOT), root=repo_root)
    _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "optimizer preregistration byte hash differs")
    document = _parse_json(raw)
    validate_preregistration_semantics(document, repo_root=repo_root)
    return document


def validate_preregistration(raw: bytes | None = None, *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    canonical = load_canonical_preregistration(repo_root=repo_root)
    if raw is not None:
        _require(hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256, "optimizer preregistration exact artifact differs")
        candidate = _parse_json(raw)
        validate_preregistration_semantics(candidate, repo_root=repo_root)
        _require(candidate == canonical, "optimizer preregistration differs from canonical")
    return {
        "valid": True,
        "results_blind": True,
        "synthetic_only": True,
        "tier_count": 5,
        "real_optimizer_execution_authorized": False,
        "optimizer_weights_authorized": False,
        "allocation_authority_granted": False,
        "trades_authorized": False,
    }


def solver_available() -> bool:
    try:
        import numpy  # noqa: F401
        import scipy.optimize  # noqa: F401
    except ImportError:
        return False
    return True


def _finite_number(value: Any, label: str) -> float:
    _require(isinstance(value, (int, float)) and not isinstance(value, bool), f"{label} must be numeric")
    number = float(value)
    _require(math.isfinite(number), f"{label} must be finite")
    return number


def _weights(value: Any, label: str) -> tuple[float, ...]:
    _require(isinstance(value, Mapping) and tuple(value) == SLEEVES, f"{label} sleeve order differs")
    result = tuple(_finite_number(value[name], f"{label}.{name}") for name in SLEEVES)
    _require(abs(sum(result) - 1.0) <= 1e-8, f"{label} must sum to one")
    _require(all(low - 1e-8 <= weight <= high + 1e-8 for weight, (low, high) in zip(result, BOUNDS)), f"{label} violates sleeve bounds")
    return result


def _minimum_eigenvalue_jacobi(matrix: Sequence[Sequence[float]]) -> float:
    work = [list(row) for row in matrix]
    size = len(work)
    for _ in range(100 * size * size):
        p, q = max(((i, j) for i in range(size) for j in range(i + 1, size)), key=lambda ij: abs(work[ij[0]][ij[1]]))
        if abs(work[p][q]) <= 1e-15:
            break
        angle = 0.5 * math.atan2(2.0 * work[p][q], work[q][q] - work[p][p])
        cosine, sine = math.cos(angle), math.sin(angle)
        app, aqq, apq = work[p][p], work[q][q], work[p][q]
        for k in range(size):
            if k in (p, q):
                continue
            akp, akq = work[k][p], work[k][q]
            work[k][p] = work[p][k] = cosine * akp - sine * akq
            work[k][q] = work[q][k] = sine * akp + cosine * akq
        work[p][p] = cosine * cosine * app - 2.0 * sine * cosine * apq + sine * sine * aqq
        work[q][q] = sine * sine * app + 2.0 * sine * cosine * apq + cosine * cosine * aqq
        work[p][q] = work[q][p] = 0.0
    return min(work[i][i] for i in range(size))


def _covariance(rows: Sequence[Sequence[float]]) -> tuple[tuple[float, ...], ...]:
    count, size = len(rows), len(SLEEVES)
    means = [sum(row[i] for row in rows) / count for i in range(size)]
    sample = [[sum((row[i] - means[i]) * (row[j] - means[j]) for row in rows) / (count - 1) * 12.0 for j in range(size)] for i in range(size)]
    shrunk = [[0.5 * sample[i][j] + (0.5 * sample[i][i] if i == j else 0.0) for j in range(size)] for i in range(size)]
    minimum = _minimum_eigenvalue_jacobi(shrunk)
    diagonal_addition = max(0.0, 1e-10 - minimum)
    for i in range(size):
        shrunk[i][i] += diagonal_addition
    _require(_minimum_eigenvalue_jacobi(shrunk) >= 1e-10 - 1e-12, "covariance positive-definite floor failed")
    return tuple(tuple(value for value in row) for row in shrunk)


def compile_synthetic_problem(fixture: Mapping[str, Any], tier: str) -> dict[str, Any]:
    """Validate and compile a synthetic fixture without producing optimizer weights."""
    validate_preregistration()
    expected_keys = {"dataset_kind", "dataset_id", "prior_records", "monthly_returns", "predecision_weights"}
    _require(isinstance(fixture, Mapping) and set(fixture) == expected_keys, "synthetic fixture schema differs")
    if fixture.get("dataset_kind") != "synthetic_fixture":
        raise SyntheticOnlyError("real or unlabelled input rejected before compilation")
    dataset_id = fixture.get("dataset_id")
    _require(isinstance(dataset_id, str) and dataset_id.startswith("synthetic_robust_frontier_"), "synthetic dataset id differs")
    _require(tier in RISK_BUDGETS, "unknown risk tier")

    records = fixture["prior_records"]
    _require(isinstance(records, list) and len(records) == len(SLEEVES), "one forward-prior record per sleeve is required")
    required_fields = ("sleeve_id", "source_id", "source_publication_date", "source_vintage_id", "information_available_at_utc", "mu_mid", "return_half_width")
    mids: list[float] = []
    half_widths: list[float] = []
    for expected_sleeve, record in zip(SLEEVES, records):
        _require(isinstance(record, Mapping) and tuple(record) == required_fields, "forward-prior record schema or order differs")
        _require(record["sleeve_id"] == expected_sleeve, "forward-prior sleeve order differs")
        _require(record["source_id"] == "synthetic_fixture", "synthetic compiler rejects real prior sources")
        _require(isinstance(record["source_vintage_id"], str) and record["source_vintage_id"].startswith("synthetic_vintage_"), "synthetic source vintage differs")
        try:
            available = datetime.fromisoformat(str(record["information_available_at_utc"]).replace("Z", "+00:00"))
            publication = datetime.fromisoformat(str(record["source_publication_date"])).replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise RobustFrontierValidationError("invalid forward-prior vintage date") from exc
        cutoff = datetime(2026, 8, 7, 23, 59, 59, tzinfo=timezone.utc)
        _require(available.tzinfo is not None and available <= cutoff and publication <= cutoff, "post-cutoff forward-prior vintage rejected")
        mid = _finite_number(record["mu_mid"], "mu_mid")
        half_width = _finite_number(record["return_half_width"], "return_half_width")
        _require(-0.05 <= mid <= 0.15 and 0.005 <= half_width <= 0.10, "forward-prior value outside frozen bounds")
        mids.append(mid)
        half_widths.append(half_width)

    raw_rows = fixture["monthly_returns"]
    _require(isinstance(raw_rows, list) and len(raw_rows) == 60, "exactly 60 synthetic monthly observations required")
    rows: list[tuple[float, ...]] = []
    for row_index, raw_row in enumerate(raw_rows):
        _require(isinstance(raw_row, list) and len(raw_row) == len(SLEEVES), f"monthly return row {row_index} differs")
        rows.append(tuple(_finite_number(value, f"monthly_returns[{row_index}]") for value in raw_row))
    covariance = _covariance(rows)
    robust_covariance = tuple(tuple(1.25 * value for value in row) for row in covariance)
    predecision = _weights(fixture["predecision_weights"], "predecision_weights")
    lower, upper, strict_lower = RISK_BUDGETS[tier]
    return {
        "compiler_version": "robust_frontier_optimizer_v1",
        "dataset_kind": "synthetic_fixture",
        "dataset_id": dataset_id,
        "tier": tier,
        "sleeves": SLEEVES,
        "mu_mid": tuple(mids),
        "return_half_width": tuple(half_widths),
        "shrunk_covariance": covariance,
        "robust_covariance": robust_covariance,
        "predecision_weights": predecision,
        "bounds": BOUNDS,
        "risk_lower": lower,
        "risk_lower_strict": strict_lower,
        "risk_upper": upper,
        "turnover_ceiling": 0.25,
        "cash_reserve_minimum": 0.10,
        "produces_optimizer_weights": False,
        "real_optimizer_execution_authorized": False,
        "allocation_authority_granted": False,
    }


def _objective(weights: Sequence[float], problem: Mapping[str, Any]) -> float:
    robust_return = sum((mid - width) * weight for mid, width, weight in zip(problem["mu_mid"], problem["return_half_width"], weights))
    variance = sum(weights[i] * problem["robust_covariance"][i][j] * weights[j] for i in range(len(SLEEVES)) for j in range(len(SLEEVES)))
    product_cost = sum(weight * bps / 10_000.0 for weight, bps in zip(weights, PRODUCT_COST_BPS))
    trade_cost = sum(abs(weight - old) * bps / 10_000.0 for weight, old, bps in zip(weights, problem["predecision_weights"], TRADE_COST_BPS))
    tax_drag = 0.0035 * sum(weights[:-1])
    regularizer = 1e-12 * sum((index + 1) * weight * weight for index, weight in enumerate(weights))
    return robust_return - 0.5 * variance - product_cost - trade_cost - tax_drag - regularizer


def _risk(weights: Sequence[float], problem: Mapping[str, Any]) -> float:
    variance = sum(weights[i] * problem["robust_covariance"][i][j] * weights[j] for i in range(len(SLEEVES)) for j in range(len(SLEEVES)))
    return math.sqrt(max(0.0, variance))


def _turnover(weights: Sequence[float], previous: Sequence[float]) -> float:
    return 0.5 * sum(abs(weight - old) for weight, old in zip(weights, previous))


def _project_bound_midpoints_to_sum_one() -> tuple[float, ...]:
    midpoints = tuple((low + high) / 2.0 for low, high in BOUNDS)
    left, right = -1.0, 1.0
    for _ in range(200):
        shift = (left + right) / 2.0
        projected = tuple(min(high, max(low, midpoint - shift)) for midpoint, (low, high) in zip(midpoints, BOUNDS))
        if sum(projected) > 1.0:
            left = shift
        else:
            right = shift
    result = [min(high, max(low, midpoint - right)) for midpoint, (low, high) in zip(midpoints, BOUNDS)]
    residual = 1.0 - sum(result)
    for index, (low, high) in enumerate(BOUNDS):
        adjustment = min(high - result[index], max(low - result[index], residual))
        result[index] += adjustment
        residual -= adjustment
        if abs(residual) <= 1e-15:
            break
    _require(abs(sum(result) - 1.0) <= 1e-12, "deterministic initial-point projection failed")
    return tuple(result)


def execute_synthetic(fixture: Mapping[str, Any], tier: str) -> dict[str, Any]:
    """Execute the frozen program on synthetic data, when SciPy is installed."""
    problem = compile_synthetic_problem(fixture, tier)
    if not solver_available():
        raise SolverUnavailableError("NumPy/SciPy unavailable; compiled problem contains no optimizer weights")

    import numpy as np
    from scipy.optimize import minimize

    previous = np.asarray(problem["predecision_weights"], dtype=float)
    lower = float(problem["risk_lower"])
    strict_margin = 1e-8 if problem["risk_lower_strict"] else 0.0
    previous_risk = _risk(previous, problem)
    previous_is_feasible = (
        previous_risk <= problem["risk_upper"] + 1e-8
        and (lower == 0.0 or previous_risk > lower)
    )
    initial = previous.copy() if previous_is_feasible else np.asarray(_project_bound_midpoints_to_sum_one(), dtype=float)
    constraints = [
        {"type": "eq", "fun": lambda w: float(np.sum(w) - 1.0)},
        {"type": "ineq", "fun": lambda w: float(problem["risk_upper"] ** 2 - np.asarray(w) @ np.asarray(problem["robust_covariance"]) @ np.asarray(w))},
        {"type": "ineq", "fun": lambda w: float(0.25 - 0.5 * np.sum(np.abs(np.asarray(w) - previous)))},
        {"type": "ineq", "fun": lambda w: float(w[-1] - 0.10)},
    ]
    if lower > 0.0:
        constraints.append({"type": "ineq", "fun": lambda w: float(np.asarray(w) @ np.asarray(problem["robust_covariance"]) @ np.asarray(w) - (lower + strict_margin) ** 2)})
    result = minimize(
        lambda w: -_objective(w, problem), initial, method="SLSQP", bounds=problem["bounds"],
        constraints=constraints,
        options={"ftol": 1e-12, "maxiter": 2000, "disp": False, "eps": 1e-8},
    )
    if not result.success or not np.all(np.isfinite(result.x)):
        raise RobustFrontierValidationError("synthetic solver nonconvergence or nonfinite output; no solution")
    weights = tuple(round(float(value), 12) for value in result.x)
    risk = _risk(weights, problem)
    turnover = _turnover(weights, problem["predecision_weights"])
    tolerance = 1e-8
    feasible = (
        abs(sum(weights) - 1.0) <= tolerance
        and all(low_bound - tolerance <= weight <= high_bound + tolerance for weight, (low_bound, high_bound) in zip(weights, BOUNDS))
        and weights[-1] >= 0.10 - tolerance
        and turnover <= 0.25 + tolerance
        and risk <= problem["risk_upper"] + tolerance
        and (lower == 0.0 or risk > lower)
    )
    _require(feasible, "synthetic postsolve constraint violation; no solution")
    return {
        "status": "synthetic_solution_only",
        "dataset_id": problem["dataset_id"],
        "tier": tier,
        "synthetic_weights": dict(zip(SLEEVES, weights)),
        "robust_volatility": risk,
        "one_way_turnover": turnover,
        "frozen_objective": _objective(weights, problem),
        "optimizer_weights_authorized": False,
        "policy_authority_granted": False,
        "allocation_authority_granted": False,
        "trades_authorized": False,
    }


__all__ = [
    "ARTIFACT_SHA256", "SEMANTIC_SHA256", "DEFAULT_PATH", "REPO_ROOT", "SLEEVES", "TIERS",
    "RobustFrontierValidationError", "SolverUnavailableError", "SyntheticOnlyError",
    "compile_synthetic_problem", "execute_synthetic", "load_canonical_preregistration",
    "solver_available", "validate_preregistration", "validate_preregistration_semantics",
]

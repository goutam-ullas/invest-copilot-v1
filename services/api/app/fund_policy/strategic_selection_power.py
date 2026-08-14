"""Results-blind synthetic selection-power primitives for strategic tournament v4."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[4]
FRAMEWORK_PATH = Path("docs/fund/stage4-strategic-selection-power-framework-2026-08-08.json")
CANONICAL_FILE_SHA256 = "510ef2ab3a01e55e22f80b32b80a90558e1c46efdd412c5bf6e93725b4649b7b"

ORDERED_SLEEVES = (
    "broad_commodities",
    "cash",
    "global_equity",
    "gold",
    "inflation_linked_bonds",
    "nominal_government_bonds",
)
DGP_IDS = (
    "null_iid_gaussian",
    "null_var1_autocorrelation",
    "null_stochastic_volatility",
    "null_cross_correlation",
    "null_student_t_fat_tail",
    "null_structural_break",
    "alternative_persistent_risk_premium",
    "alternative_break_robust_diversification",
    "alternative_fat_tail_defensive",
)
EXPECTED_BINDINGS = {
    "accepted_fold_v4_contract": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json",
        "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b",
        "accepted_date_only_fold_contract",
    ),
    "accepted_fold_v4_implementation": (
        "services/api/app/fund_policy/calendar_fold_contract_v4.py",
        "67e061e158fd6241da955119cf166fb3745007c5e8b5c7e650c23b46d9c56a8a",
        "accepted_date_only_fold_implementation",
    ),
    "accepted_fold_v4_tests": (
        "services/api/tests/test_calendar_fold_contract_v4.py",
        "a04b1e53d893673d45ad1936b1d77728ab163a1c6b83b939a46672642a30b568",
        "accepted_date_only_fold_test_package",
    ),
    "accepted_fold_v4_review": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json",
        "f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54",
        "independent_acceptance_limited_to_date_only_authority",
    ),
    "rejected_tournament_v3": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v3-2026-08-07.json",
        "5b7a3107ef860d66fad6bffdca46462e1a108d0d3c938ee5ae687551190c1a92",
        "results_blind_predecessor_not_method_authority",
    ),
    "tournament_v3_review_requirements": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v3-independent-review-2026-08-07.json",
        "8012f7cd3202c6e28d18bf99942525f12be948a4451c51dab7c2639888b03713",
        "binding_remediation_requirements_for_tournament_v4_and_power_work",
    ),
    "strategic_tournament_v4_contract": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v4-2026-08-08.json",
        "30a96d91d0c72642bf72366f45067ee444dd677ce5a04fbf50615567e939d56f",
        "stable_results_blind_v4_method_contract_pending_independent_review",
    ),
    "strategic_tournament_v4_validator": (
        "services/api/app/fund_policy/strategic_tournament_v4.py",
        "9039df0a102feada5e3d34ec8a42fd43528d36c57f7b90ab3833a1a379cdfcae",
        "stable_v4_semantic_validator_exact_bytes",
    ),
    "strategic_tournament_v4_tests": (
        "services/api/tests/test_strategic_tournament_v4.py",
        "7c6f5e01ad29d7af648c8687de1adb1e84a6d597282faff19dd757d510dad4e3",
        "stable_v4_validator_tests_exact_bytes",
    ),
}


class StrategicSelectionPowerError(ValueError):
    """Raised when a synthetic framework or primitive fails closed."""


@dataclass(frozen=True)
class NestedFold:
    """Results-blind positions used for inner selection and outer scoring."""

    inner_validation_intervals: tuple[tuple[int, int], ...]
    outer_validation_interval: tuple[int, int]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicSelectionPowerError(message)


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def load_framework(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    path = repo_root / FRAMEWORK_PATH
    _require(path.is_file(), "framework artifact missing")
    _require(hashlib.sha256(path.read_bytes()).hexdigest() == CANONICAL_FILE_SHA256, "framework bytes changed")
    document = json.loads(path.read_text(encoding="ascii"))
    validate_framework_semantics(document)
    validate_bound_files(document, repo_root=repo_root)
    return document


def validate_bound_files(document: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> None:
    bindings = document.get("bindings")
    _require(isinstance(bindings, Mapping) and set(bindings) == set(EXPECTED_BINDINGS), "binding registry changed")
    for binding_id, (path, digest, role) in EXPECTED_BINDINGS.items():
        actual = bindings[binding_id]
        expected = {"path": path, "sha256": digest, "role": role}
        _require(actual == expected, f"binding {binding_id} changed")
        bound_path = repo_root / path
        _require(bound_path.is_file(), f"binding {binding_id} missing")
        _require(hashlib.sha256(bound_path.read_bytes()).hexdigest() == digest, f"binding {binding_id} hash mismatch")


def _assert_finite(value: Any, path: str = "document") -> None:
    if isinstance(value, float):
        _require(math.isfinite(value), f"{path} contains non-finite number")
    elif isinstance(value, Mapping):
        for key, item in value.items():
            _assert_finite(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _assert_finite(item, f"{path}[{index}]")


def validate_framework_semantics(document: Mapping[str, Any]) -> None:
    _assert_finite(document)
    expected_identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_selection_power_framework_candidate",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_synthetic_framework_candidate_tournament_v4_bound_complete_replay_and_all_empirical_authorities_closed",
        "purpose": "define_deterministic_synthetic_selection_adjustment_size_power_and_economic_margin_primitives_without_real_outcomes",
    }
    for key, expected in expected_identity.items():
        _require(document.get(key) == expected, f"{key} changed")

    v4 = document.get("tournament_v4_binding")
    _require(v4 == {
        "present_at_framework_freeze": True,
        "contract_path": "docs/fund/stage4-strategic-allocation-tournament-prereg-v4-2026-08-08.json",
        "contract_sha256": "30a96d91d0c72642bf72366f45067ee444dd677ce5a04fbf50615567e939d56f",
        "validator_sha256": "9039df0a102feada5e3d34ec8a42fd43528d36c57f7b90ab3833a1a379cdfcae",
        "tests_sha256": "7c6f5e01ad29d7af648c8687de1adb1e84a6d597282faff19dd757d510dad4e3",
        "stability_check": "two_consecutive_hash_checks_and_test_runs_matched_41_tests_passed",
        "binding_permitted_after_stable_final_bytes_only": True,
        "v4_independent_review_passed": False,
        "framework_implements_complete_v4_family_path_procedure": False,
        "framework_execution_or_calibration_authorized": False,
    }, "tournament v4 binding state changed")

    boundary = document.get("results_blind_boundary")
    _require(isinstance(boundary, Mapping) and boundary.get("synthetic_values_only") is True, "synthetic boundary changed")
    _require(all(value is False for key, value in boundary.items() if key != "synthetic_values_only"), "real access boundary opened")

    universe = document.get("synthetic_universe")
    _require(tuple(universe.get("ordered_sleeves", ())) == ORDERED_SLEEVES, "sleeve order changed")
    _require(universe.get("generator") == "numpy.random.Generator_PCG64DXSM", "generator changed")
    _require(universe.get("master_seed") == 20260808, "master seed changed")

    dgps = document.get("DGP_families")
    _require(isinstance(dgps, list) and tuple(item.get("id") for item in dgps) == DGP_IDS, "DGP registry changed")
    _require(all(item["null"] is (index < 6) for index, item in enumerate(dgps)), "DGP null labels changed")
    _require(document.get("null_enforcement") == {
        "raw_null_DGP_interpretation": "no_planted_predictive_or_mean_signal_not_automatically_equal_CE_for_differently_risky_portfolios",
        "size_simulation_transform": "shift_every_configuration_return_path_by_its_full_development_sample_CE_excess_over_the_benchmark_before_nested_selection",
        "preserves_centered_residual_order_autocorrelation_stochastic_volatility_cross_correlation_fat_tails_and_breaks": True,
        "equal_CE_tolerance": 1e-12,
        "transform_must_be_repeated_for_each_synthetic_replication": True,
        "transform_permitted_for_real_outcomes": False,
    }, "null enforcement changed")

    nested = document.get("nested_selection_kernel")
    _require(nested.get("competition_unit") == "algorithm_family", "competition unit changed")
    _require(nested.get("selection_must_be_repeated_inside_every_simulation_and_every_bootstrap_resample") is True, "nested reselection disabled")
    _require(nested.get("synchronized_resampling_across_all_families_configurations_and_sleeves") is True, "synchronized resampling disabled")
    _require(nested.get("future_outer_or_holdout_rows_may_select_inner_configuration") is False, "selection leakage enabled")
    _require(nested.get("holdout_rows_used_by_synthetic_kernel") is False, "holdout leakage enabled")

    adjustment = document.get("selection_adjustment_candidates")
    bootstrap = adjustment.get("bootstrap")
    _require(bootstrap == {
        "type": "Politis_Romano_stationary_bootstrap",
        "boundary": "circular",
        "synchronized_time_indices": True,
        "restart_probability": "1_divided_by_expected_block_length",
        "frozen_primary_expected_block_length_months": 12,
        "results_blind_sensitivity_block_lengths_months": [6, 18],
        "bootstrap_replications": 10000,
        "bootstrap_seed": 20260808,
    }, "bootstrap candidate changed")
    _require(adjustment.get("v4_primary_method_is_frozen") is True, "v4 primary method changed")
    _require(adjustment.get("framework_complete_v4_replay_implemented") is False, "v4 replay prematurely completed")
    _require(adjustment.get("calibration_authority") is False, "calibration authority opened")
    _require(adjustment.get("p_value_rule") == "add_one_to_numerator_and_denominator_using_greater_than_or_equal_bootstrap_statistics", "p-value rule changed")

    simulation = document.get("simulation_design_candidates")
    _require(simulation.get("outer_Monte_Carlo_replications") == 10000, "Monte Carlo repetitions changed")
    _require(simulation.get("nominal_alpha") == 0.05, "alpha changed")
    _require(simulation.get("maximum_Monte_Carlo_standard_error") == 0.005, "Monte Carlo error changed")
    _require(simulation.get("early_stopping_permitted") is False, "early stopping enabled")
    _require(simulation.get("calibration_complete") is False, "calibration prematurely completed")

    margins = document.get("economic_margin_candidates")
    _require(margins.get("candidate_margins") == [0.005, 0.01, 0.015], "margin grid changed")
    _require(margins.get("margin_selected") is False, "economic margin prematurely selected")

    access = document.get("leakage_and_access_controls")
    _require(access == {
        "synthetic_generator_accepts_external_data_handles": False,
        "module_imports_database_provider_or_broker_clients": False,
        "future_mutation_invariance_required_for_every_inner_selection": True,
        "bootstrap_resamples_complete_synchronized_rows": True,
        "outcome_path_or_provider_identifier_parameters_permitted": False,
        "real_data_adapter_present": False,
    }, "access controls changed")

    gates = document.get("completion_gates")
    _require(gates.get("deterministic_synthetic_primitives_implemented") is True, "primitive status changed")
    _require(gates.get("tournament_v4_final_and_bound") is True, "v4 binding gate changed")
    _require(all(
        value is False
        for key, value in gates.items()
        if key not in {"deterministic_synthetic_primitives_implemented", "tournament_v4_final_and_bound"}
    ), "completion gate opened")
    authority = document.get("authority")
    _require(authority.get("synthetic_primitive_execution_authorized") is True, "synthetic primitive authority changed")
    _require(all(value is False for key, value in authority.items() if key != "synthetic_primitive_execution_authorized"), "operational authority opened")


def _rng(seed: int) -> np.random.Generator:
    _require(type(seed) is int and seed >= 0, "seed must be a nonnegative integer")
    return np.random.Generator(np.random.PCG64DXSM(seed))


def _base_correlation(cross_correlated: bool) -> np.ndarray:
    if not cross_correlated:
        return np.eye(6)
    loadings = np.array(
        [
            [1.00, 0.05, 0.35, 0.10, -0.05, -0.20],
            [0.05, 1.00, -0.05, 0.00, 0.10, 0.15],
            [0.35, -0.05, 1.00, 0.05, -0.10, -0.25],
            [0.10, 0.00, 0.05, 1.00, 0.15, 0.10],
            [-0.05, 0.10, -0.10, 0.15, 1.00, 0.45],
            [-0.20, 0.15, -0.25, 0.10, 0.45, 1.00],
        ],
        dtype=float,
    )
    eigenvalues = np.linalg.eigvalsh(loadings)
    _require(float(eigenvalues.min()) > 0.0, "correlation matrix is not positive definite")
    return loadings


def generate_synthetic_sleeve_returns(
    dgp_id: str,
    *,
    n_months: int = 182,
    seed: int = 20260808,
    annual_ce_margin: float = 0.01,
) -> np.ndarray:
    """Generate synthetic monthly returns without accepting any external data handle."""
    _require(dgp_id in DGP_IDS, "unknown DGP")
    _require(type(n_months) is int and n_months >= 24, "n_months must be an integer >= 24")
    _require(math.isfinite(annual_ce_margin) and annual_ce_margin > 0.0, "annual CE margin must be positive")
    generator = _rng(seed)
    annual_vol = np.array([0.16, 0.01, 0.18, 0.15, 0.07, 0.06], dtype=float)
    monthly_vol = annual_vol / math.sqrt(12.0)
    cross = dgp_id in {
        "null_cross_correlation",
        "null_structural_break",
        "alternative_break_robust_diversification",
        "alternative_fat_tail_defensive",
    }
    correlation = _base_correlation(cross)
    chol = np.linalg.cholesky(correlation)
    innovations = np.einsum(
        "ti,ji->tj", generator.standard_normal((n_months, 6)), chol, optimize=False
    )
    if dgp_id in {"null_student_t_fat_tail", "alternative_fat_tail_defensive"}:
        chi = generator.chisquare(5.0, size=n_months)
        innovations *= np.sqrt(3.0 / chi)[:, None]

    scale = np.ones((n_months, 6), dtype=float)
    if dgp_id == "null_stochastic_volatility":
        log_scale = np.zeros((n_months, 6), dtype=float)
        shocks = generator.standard_normal((n_months, 6)) * 0.15
        for t in range(1, n_months):
            log_scale[t] = 0.95 * log_scale[t - 1] + shocks[t]
        scale = np.exp(log_scale - 0.5 * np.var(log_scale, axis=0, ddof=1))

    returns = innovations * monthly_vol * scale
    if dgp_id == "null_var1_autocorrelation":
        coefficients = np.array([0.15, 0.2, 0.1, 0.05, 0.2, 0.2])
        for t in range(1, n_months):
            returns[t] += coefficients * returns[t - 1]

    break_index = n_months // 2
    if dgp_id in {"null_structural_break", "alternative_break_robust_diversification"}:
        returns[break_index:, :] *= np.array([1.35, 1.0, 1.3, 0.8, 1.15, 1.2])
        returns[break_index:, 2] += 0.35 * returns[break_index:, 0]

    if dgp_id.startswith("alternative_"):
        direction = np.array([0.10, -0.20, 0.45, 0.20, 0.20, 0.25])
        direction -= direction.mean()
        direction /= np.max(np.abs(direction))
        returns += (annual_ce_margin / 12.0) * direction
        if dgp_id == "alternative_break_robust_diversification":
            returns[break_index:, :] += (annual_ce_margin / 24.0) * direction[::-1]
        elif dgp_id == "alternative_fat_tail_defensive":
            tail = np.mean(returns, axis=1) < np.quantile(np.mean(returns, axis=1), 0.1)
            returns[tail, 3:] += annual_ce_margin / 12.0

    _require(returns.shape == (n_months, 6) and np.isfinite(returns).all(), "DGP emitted invalid values")
    return returns


def candidate_return_cube(sleeve_returns: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Map six-sleeve synthetic returns to family/configuration return paths."""
    returns = np.asarray(sleeve_returns, dtype=float)
    catalog = np.asarray(weights, dtype=float)
    _require(returns.ndim == 2 and returns.shape[1] == 6, "sleeve returns must be T by 6")
    _require(catalog.ndim == 3 and catalog.shape[2] == 6, "weights must be family by configuration by 6")
    _require(np.isfinite(returns).all() and np.isfinite(catalog).all(), "inputs must be finite")
    _require(np.all(catalog >= 0.0), "synthetic weights must be long only")
    _require(np.allclose(catalog.sum(axis=2), 1.0, atol=1e-12, rtol=0.0), "synthetic weights must sum to one")
    return np.einsum("ts,fcs->fct", returns, catalog)


def monthly_certainty_equivalent(path: np.ndarray, *, risk_aversion: float = 6.0) -> float:
    values = np.asarray(path, dtype=float)
    _require(values.ndim == 1 and values.size >= 2 and np.isfinite(values).all(), "CE path invalid")
    _require(math.isfinite(risk_aversion) and risk_aversion > 0.0, "risk aversion invalid")
    return float(values.mean() - 0.5 * risk_aversion * values.var(ddof=1))


def _ce_contributions(path: np.ndarray, *, risk_aversion: float) -> np.ndarray:
    """Return additive terms whose mean is the sample certainty equivalent."""
    values = np.asarray(path, dtype=float)
    _require(values.ndim == 1 and values.size >= 2 and np.isfinite(values).all(), "CE path invalid")
    adjustment = values.size / (values.size - 1.0)
    return values - 0.5 * risk_aversion * adjustment * np.square(values - values.mean())


def ce_null_recenter(
    candidate_returns: np.ndarray,
    *,
    benchmark_family: int = 0,
    benchmark_configuration: int = 0,
    risk_aversion: float = 6.0,
) -> np.ndarray:
    """Impose a synthetic finite-sample equal-CE null by location shifts only."""
    cube = np.asarray(candidate_returns, dtype=float)
    _require(cube.ndim == 3 and cube.shape[2] >= 2 and np.isfinite(cube).all(), "candidate cube invalid")
    _require(0 <= benchmark_family < cube.shape[0], "benchmark family invalid")
    _require(0 <= benchmark_configuration < cube.shape[1], "benchmark configuration invalid")
    benchmark = cube[benchmark_family, benchmark_configuration]
    benchmark_ce = monthly_certainty_equivalent(benchmark, risk_aversion=risk_aversion)
    recentered = cube.copy()
    for family in range(cube.shape[0]):
        for config in range(cube.shape[1]):
            excess = monthly_certainty_equivalent(
                cube[family, config], risk_aversion=risk_aversion
            ) - benchmark_ce
            recentered[family, config] -= excess
    recentered[benchmark_family, :, :] = benchmark
    _require(np.isfinite(recentered).all(), "CE null recentering emitted invalid values")
    return recentered


def _interval_values(values: np.ndarray, interval: tuple[int, int]) -> np.ndarray:
    start, end = interval
    _require(type(start) is int and type(end) is int and 0 <= start < end <= values.shape[-1], "fold interval invalid")
    return values[..., start:end]


def validate_folds(folds: Sequence[NestedFold], n_months: int) -> None:
    _require(len(folds) > 0, "at least one fold required")
    last_outer_end = 0
    for fold in folds:
        _require(len(fold.inner_validation_intervals) > 0, "inner folds required")
        outer_start, outer_end = fold.outer_validation_interval
        _require(0 <= outer_start < outer_end <= n_months, "outer interval invalid")
        _require(outer_start >= last_outer_end, "outer intervals must be ordered and disjoint")
        for inner in fold.inner_validation_intervals:
            _interval_values(np.empty(n_months), inner)
            _require(inner[1] <= outer_start, "inner validation leaks into outer validation")
        last_outer_end = outer_end


def nested_selected_paths(
    candidate_returns: np.ndarray,
    folds: Sequence[NestedFold],
    *,
    risk_aversion: float = 6.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Repeat within-family configuration selection independently in every outer fold."""
    cube = np.asarray(candidate_returns, dtype=float)
    _require(cube.ndim == 3 and cube.shape[0] >= 2 and cube.shape[1] >= 1, "candidate cube invalid")
    _require(np.isfinite(cube).all(), "candidate cube must be finite")
    validate_folds(folds, cube.shape[2])
    selections = np.empty((len(folds), cube.shape[0]), dtype=int)
    paths: list[list[np.ndarray]] = [[] for _ in range(cube.shape[0])]
    for fold_index, fold in enumerate(folds):
        for family in range(cube.shape[0]):
            scores = []
            for config in range(cube.shape[1]):
                inner_scores = [
                    monthly_certainty_equivalent(_interval_values(cube[family, config], interval), risk_aversion=risk_aversion)
                    for interval in fold.inner_validation_intervals
                ]
                scores.append(float(np.median(inner_scores)))
            selected = int(np.argmax(np.asarray(scores)))
            selections[fold_index, family] = selected
            paths[family].append(_interval_values(cube[family, selected], fold.outer_validation_interval))
    concatenated = np.stack([np.concatenate(family_paths) for family_paths in paths])
    return selections, concatenated


def family_performance_differentials(
    candidate_returns: np.ndarray,
    folds: Sequence[NestedFold],
    *,
    benchmark_family: int = 0,
    risk_aversion: float = 6.0,
) -> tuple[np.ndarray, np.ndarray]:
    selections, selected_paths = nested_selected_paths(candidate_returns, folds, risk_aversion=risk_aversion)
    _require(0 <= benchmark_family < selected_paths.shape[0], "benchmark family invalid")
    contributions = np.stack(
        [_ce_contributions(path, risk_aversion=risk_aversion) for path in selected_paths]
    )
    differentials = contributions - contributions[benchmark_family]
    return selections, differentials


def stationary_bootstrap_indices(
    n_months: int,
    *,
    expected_block_length: float,
    seed: int,
) -> np.ndarray:
    _require(type(n_months) is int and n_months > 0, "n_months invalid")
    _require(math.isfinite(expected_block_length) and expected_block_length >= 1.0, "block length invalid")
    generator = _rng(seed)
    restart_probability = 1.0 / expected_block_length
    indices = np.empty(n_months, dtype=int)
    indices[0] = int(generator.integers(0, n_months))
    for t in range(1, n_months):
        if generator.random() < restart_probability:
            indices[t] = int(generator.integers(0, n_months))
        else:
            indices[t] = (indices[t - 1] + 1) % n_months
    return indices


def _max_statistic(differentials: np.ndarray, method: str) -> float:
    active = differentials[1:]
    n = active.shape[1]
    means = active.mean(axis=1)
    if method == "White_Reality_Check":
        return float(max(0.0, np.sqrt(n) * means.max(initial=0.0)))
    _require(method == "Hansen_SPA", "unknown selection-adjustment method")
    sigma = np.maximum(active.std(axis=1, ddof=1), 1e-12)
    return float(max(0.0, np.max(np.sqrt(n) * means / sigma)))


def selection_adjusted_bootstrap(
    candidate_returns: np.ndarray,
    folds: Sequence[NestedFold],
    *,
    method: str,
    replications: int,
    expected_block_length: float,
    seed: int,
    risk_aversion: float = 6.0,
) -> dict[str, Any]:
    """Candidate RC/SPA calibration that repeats nested selection in every resample."""
    cube = np.asarray(candidate_returns, dtype=float)
    _require(type(replications) is int and replications >= 1, "replications invalid")
    _, observed_differentials = family_performance_differentials(cube, folds, risk_aversion=risk_aversion)
    observed = _max_statistic(observed_differentials, method)

    benchmark = cube[0, 0]
    n = cube.shape[2]
    benchmark_contributions = _ce_contributions(benchmark, risk_aversion=risk_aversion)
    config_ce = np.empty(cube.shape[:2] + (1,), dtype=float)
    config_sigma = np.empty_like(config_ce)
    for family in range(cube.shape[0]):
        for config in range(cube.shape[1]):
            contributions = _ce_contributions(cube[family, config], risk_aversion=risk_aversion)
            differential = contributions - benchmark_contributions
            config_ce[family, config, 0] = differential.mean()
            config_sigma[family, config, 0] = max(differential.std(ddof=1), 1e-12)
    if method == "White_Reality_Check":
        centered = ce_null_recenter(cube, risk_aversion=risk_aversion)
    else:
        _require(method == "Hansen_SPA", "unknown selection-adjustment method")
        threshold = -config_sigma * math.sqrt(
            2.0 * max(math.log(max(math.log(n), 1.0)), 0.0) / n
        )
        shifts = np.where(config_ce >= threshold, config_ce, 0.0)
        centered = cube - shifts
        centered[0, :, :] = benchmark

    seed_sequence = np.random.SeedSequence(seed)
    child_seeds = seed_sequence.spawn(replications)
    bootstrap_statistics = np.empty(replications, dtype=float)
    for replication, child in enumerate(child_seeds):
        child_seed = int(child.generate_state(1, dtype=np.uint64)[0])
        indices = stationary_bootstrap_indices(
            n,
            expected_block_length=expected_block_length,
            seed=child_seed,
        )
        resampled = centered[:, :, indices]
        _, boot_differentials = family_performance_differentials(resampled, folds, risk_aversion=risk_aversion)
        bootstrap_statistics[replication] = _max_statistic(boot_differentials, method)
    exceedances = int(np.count_nonzero(bootstrap_statistics >= observed))
    p_value = (1.0 + exceedances) / (replications + 1.0)
    return {
        "method": method,
        "observed_statistic": observed,
        "bootstrap_statistics": bootstrap_statistics,
        "exceedances": exceedances,
        "replications": replications,
        "p_value": p_value,
        "nested_selection_repeated_per_resample": True,
    }


def wilson_interval(successes: int, replications: int, *, confidence: float = 0.95) -> tuple[float, float]:
    _require(type(successes) is int and type(replications) is int, "counts must be integers")
    _require(replications > 0 and 0 <= successes <= replications, "counts invalid")
    _require(confidence == 0.95, "only the frozen 95 percent candidate interval is implemented")
    z = 1.959963984540054
    rate = successes / replications
    denominator = 1.0 + z * z / replications
    center = (rate + z * z / (2.0 * replications)) / denominator
    radius = z * math.sqrt(rate * (1.0 - rate) / replications + z * z / (4.0 * replications**2)) / denominator
    lower = 0.0 if successes == 0 else max(0.0, center - radius)
    upper = 1.0 if successes == replications else min(1.0, center + radius)
    return lower, upper


def simulation_bookkeeping(
    *,
    rejections: int,
    replications: int,
    failed_replications: int = 0,
    gate: str,
) -> dict[str, Any]:
    _require(gate in {"size", "power"}, "gate must be size or power")
    _require(type(failed_replications) is int and 0 <= failed_replications <= replications, "failed count invalid")
    lower, upper = wilson_interval(rejections, replications)
    rate = rejections / replications
    monte_carlo_se = math.sqrt(rate * (1.0 - rate) / replications)
    failure_rate = failed_replications / replications
    if gate == "size":
        passed = upper <= 0.07 and monte_carlo_se <= 0.005 and failure_rate <= 0.001
    else:
        passed = lower >= 0.80 and monte_carlo_se <= 0.005 and failure_rate <= 0.001
    return {
        "gate": gate,
        "rejections": rejections,
        "replications": replications,
        "rate": rate,
        "Wilson_95_interval": [lower, upper],
        "Monte_Carlo_standard_error": monte_carlo_se,
        "failed_replications": failed_replications,
        "failed_replication_rate": failure_rate,
        "candidate_gate_passed": passed,
    }


def annualized_ce_excess(
    candidate_path: np.ndarray,
    benchmark_path: np.ndarray,
    *,
    risk_aversion: float = 6.0,
) -> float:
    candidate = monthly_certainty_equivalent(candidate_path, risk_aversion=risk_aversion)
    benchmark = monthly_certainty_equivalent(benchmark_path, risk_aversion=risk_aversion)
    return 12.0 * (candidate - benchmark)

"""Strict, results-blind validator for strategic tournament preregistration v3."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PREREGISTRATION_PATH = Path(
    "docs/fund/stage4-strategic-allocation-tournament-prereg-v3-2026-08-07.json"
)
CANONICAL_FILE_SHA256 = "5b7a3107ef860d66fad6bffdca46462e1a108d0d3c938ee5ae687551190c1a92"

ORDERED_SLEEVES = (
    "broad_commodities", "cash", "global_equity", "gold",
    "inflation_linked_bonds", "nominal_government_bonds",
)
FAMILY_IDS = (
    "static_policy_benchmarks", "equal_weight", "inverse_volatility",
    "equal_risk_contribution", "minimum_variance", "maximum_diversification",
    "shrunk_mean_variance", "ellipsoidal_robust_mean_variance",
    "resampled_mean_variance",
)
EXPECTED_FAMILY_GRIDS = {
    "static_policy_benchmarks": {"member_id": ["cash_100", "global_equity_100", "equity_nominal_60_40", "six_sleeve_equal_weight", "diversified_growth", "defensive_real_asset_balance"]},
    "equal_weight": {},
    "inverse_volatility": {"lookback_months": [36, 60]},
    "equal_risk_contribution": {"lookback_months": [36, 60], "covariance_shrinkage": [0.5, 0.75, 1.0]},
    "minimum_variance": {"lookback_months": [36, 60], "covariance_shrinkage": [0.5, 0.75, 1.0]},
    "maximum_diversification": {"lookback_months": [36, 60], "covariance_shrinkage": [0.5, 0.75, 1.0]},
    "shrunk_mean_variance": {"lookback_months": [36, 60], "covariance_shrinkage": [0.5, 0.75, 1.0], "mean_shrinkage": [0.75, 0.9, 1.0], "risk_aversion": [3.0, 6.0, 12.0]},
    "ellipsoidal_robust_mean_variance": {"lookback_months": [36, 60], "covariance_shrinkage": [0.5, 0.75, 1.0], "mean_shrinkage": [0.75, 0.9, 1.0], "risk_aversion": [3.0, 6.0, 12.0], "uncertainty_radius": [1.0, 1.645]},
    "resampled_mean_variance": {"lookback_months": [36, 60], "covariance_shrinkage": [0.5, 0.75, 1.0], "mean_shrinkage": [0.75, 0.9, 1.0], "risk_aversion": [3.0, 6.0, 12.0], "expected_block_length_months": [6, 12], "bootstrap_replications": [1000]},
}
EXPECTED_ESTIMATOR_IDS = (
    "frozen_static_member", "equal_weight_raw_then_projection",
    "inverse_volatility_raw_then_projection", "equal_risk_contribution_raw_then_projection",
    "constrained_minimum_variance", "maximum_diversification_raw_then_projection",
    "constrained_shrunk_mean_variance", "constrained_ellipsoidal_robust_mean_variance",
    "stationary_bootstrap_resampled_mean_variance",
)
EXPECTED_STATIC_WEIGHTS = {
    "cash_100": [0.0, 1.0, 0.0, 0.0, 0.0, 0.0],
    "global_equity_100": [0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
    "equity_nominal_60_40": [0.0, 0.0, 0.6, 0.0, 0.0, 0.4],
    "six_sleeve_equal_weight": [1.0 / 6.0] * 6,
    "diversified_growth": [0.05, 0.05, 0.5, 0.1, 0.1, 0.2],
    "defensive_real_asset_balance": [0.05, 0.2, 0.25, 0.15, 0.1, 0.25],
}
EXPECTED_BINDINGS = {
    "accepted_calendar_fold_v4_contract": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json",
        "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b",
        "accepted_authoritative_date_only_fold_generation_and_feasibility_arithmetic",
    ),
    "accepted_calendar_fold_v4_independent_review": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json",
        "f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54",
        "independent_acceptance_limited_to_date_only_fold_authority",
    ),
    "rejected_tournament_v2": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v2-2026-08-07.json",
        "c880f8e08b0f6be7a9ffd171652f9b8ac18d62f60e7324fb0bd800a682e0ff6e",
        "rejected_results_blind_predecessor_not_research_authority",
    ),
    "tournament_v2_independent_review": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v2-independent-review-2026-08-07.json",
        "ef0192b026f4b73cbee23b9f23e2e8081978422b710239125fbed83b01ce88e5",
        "binding_remediation_requirements",
    ),
}
EXPECTED_AUTHORITY = {
    "preregistration_candidate_complete": True,
    "source_or_outcome_value_access_authorized": False,
    "candidate_registry_generation_authorized": False,
    "calibration_or_backtest_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "family_or_winner_selection_authorized": False,
    "factor_or_model_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
EXPECTED_TOP_LEVEL_KEYS = {
    "schema_version", "artifact", "tournament_version", "as_of_date",
    "owner_profile_id", "status", "purpose", "bindings", "research_boundary",
    "universe", "competition_contract", "hyperparameter_contract",
    "estimator_and_solver_contract", "portfolio_and_path_contract",
    "calendar_and_nested_validation", "family_level_scoring_and_selection",
    "cost_tax_fx_contract", "holdout_operations", "risk_and_diagnostic_reporting",
    "regime_timing_separation", "completion_gates", "required_next_artifacts",
    "authority",
}


class StrategicTournamentV3ValidationError(ValueError):
    """Raised when the v3 preregistration fails closed."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV3ValidationError(message)


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    _require(isinstance(value, Mapping), f"{name} must be an object")
    return value


def _sequence(value: Any, name: str) -> Sequence[Any]:
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes)), f"{name} must be an array")
    return value


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _finite(value: Any, path: str = "document") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        _require(math.isfinite(float(value)), f"{path} contains a non-finite number")
    elif isinstance(value, Mapping):
        for key, item in value.items():
            _finite(item, f"{path}.{key}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, item in enumerate(value):
            _finite(item, f"{path}[{index}]")


def load_canonical_preregistration(*, repo_root: Path = REPOSITORY_ROOT) -> dict[str, Any]:
    path = repo_root / PREREGISTRATION_PATH
    _require(path.is_file(), f"missing canonical preregistration: {path}")
    _require(_sha256(path) == CANONICAL_FILE_SHA256, "canonical preregistration byte hash mismatch")
    document = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(document, dict), "canonical preregistration must be an object")
    return document


def validate_bound_files(document: Mapping[str, Any], *, repo_root: Path = REPOSITORY_ROOT) -> None:
    bindings = _mapping(document.get("bindings"), "bindings")
    _require(set(bindings) == set(EXPECTED_BINDINGS), "binding registry is not exact")
    for binding_id, expected in EXPECTED_BINDINGS.items():
        path, digest, role = expected
        binding = _mapping(bindings.get(binding_id), f"bindings.{binding_id}")
        _require(set(binding) == {"path", "sha256", "role"}, f"binding {binding_id} schema is not exact")
        _require(binding == {"path": path, "sha256": digest, "role": role}, f"binding {binding_id} changed")
        target = (repo_root / path).resolve()
        _require(target.is_file() and not target.is_symlink(), f"bound file missing or unsafe: {path}")
        _require(target.is_relative_to(repo_root.resolve()), f"bound file escapes repository: {path}")
        _require(_sha256(target) == digest, f"bound file drift: {binding_id}")


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema is not exact")
    identity = {
        "schema_version": "3.0",
        "artifact": "stage4_strategic_allocation_tournament_preregistration_v3",
        "tournament_version": "v3",
        "as_of_date": "2026-08-07",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "results_blind_family_level_preregistration_candidate_pending_independent_review_owner_acceptance_power_and_date_eligibility",
        "purpose": "preregister_a_pre_tax_strategic_allocation_research_screen_without_accessing_outcomes_or_authorizing_selection_or_deployment",
    }
    for key, expected in identity.items():
        _require(document.get(key) == expected, f"identity changed: {key}")
    _finite(document)

    boundary = _mapping(document.get("research_boundary"), "research_boundary")
    _require(boundary.get("label") == "pre_tax_research_screen_not_an_optimal_deployment_decision", "research label changed")
    _require(all(value is False for key, value in boundary.items() if key != "label"), "research boundary opened")

    universe = _mapping(document.get("universe"), "universe")
    _require(tuple(universe.get("ordered_sleeves", ())) == ORDERED_SLEEVES, "sleeve universe changed")
    _require(universe.get("policy_currency") == "EUR" and universe.get("frequency") == "monthly", "measurement basis changed")
    for key in ("substitute_assets_permitted", "managed_futures_included", "individual_security_selection_included", "leverage_permitted", "shorting_permitted"):
        _require(universe.get(key) is False, f"universe control weakened: {key}")

    competition = _mapping(document.get("competition_contract"), "competition_contract")
    _require(competition.get("competition_unit") == "algorithm_family", "competition unit changed")
    _require(tuple(competition.get("ordered_family_ids", ())) == FAMILY_IDS, "family registry changed")
    _require(competition.get("family_count") == 9, "family count changed")
    _require(competition.get("individual_hyperparameter_configurations_are_competitors") is False, "configuration-level competition enabled")
    _require(competition.get("hyperparameters_selected_entirely_inside_each_outer_training_fold") is True, "nested selection weakened")
    _require(competition.get("outer_validation_or_holdout_information_may_select_hyperparameters") is False, "selection leakage enabled")
    _require(competition.get("candidate_registry_generation").startswith("prohibited_"), "registry generation opened")
    specifications = _sequence(competition.get("family_specifications"), "family specifications")
    _require(tuple(item.get("family_id") for item in specifications) == FAMILY_IDS, "family specification order changed")
    _require(tuple(item.get("estimator_id") for item in specifications) == EXPECTED_ESTIMATOR_IDS, "family estimators changed")
    for item in specifications:
        _require(set(item) == {"family_id", "estimator_id", "inner_grid"}, "family specification schema changed")
        _require(item.get("inner_grid") == EXPECTED_FAMILY_GRIDS[item["family_id"]], f"family grid changed: {item['family_id']}")
    static_weights = _mapping(competition.get("static_policy_member_weights_in_sleeve_order"), "static weights")
    _require(static_weights == EXPECTED_STATIC_WEIGHTS, "static policy weights changed")
    for weights in static_weights.values():
        _require(len(weights) == 6 and abs(sum(weights) - 1.0) <= 1e-12, "static policy weights invalid")
    _require(competition.get("static_policy_rebalance") == {
        "rule": "annual_at_first_frozen_month_end_anchor_in_each_calendar_year",
        "between_rebalance_rule": "weights_drift_with_realized_sleeve_returns",
        "member_selected_inside_each_outer_training_fold": True,
    }, "static policy rebalance changed")
    _require(competition.get("configuration_id_rule") == "sha256_of_ASCII_canonical_JSON_object_with_family_id_estimator_id_and_lexicographically_sorted_inner_grid_values", "configuration id rule changed")

    hyper = _mapping(document.get("hyperparameter_contract"), "hyperparameter_contract")
    _require(hyper.get("lookback_months_grid") == [36, 60] and hyper.get("maximum_lookback_months") == 60, "lookback envelope changed")
    _require(hyper.get("full_sample_or_outer_validation_selection_permitted") is False, "outer selection leakage enabled")
    _require(hyper.get("manual_selection_permitted") is False, "manual selection enabled")

    solver = _mapping(document.get("estimator_and_solver_contract"), "solver contract")
    convex = _mapping(solver.get("convex_solver"), "convex solver")
    _require(convex.get("package") == "clarabel" and convex.get("required_exact_version") == "0.11.1", "solver identity changed")
    _require(convex.get("thread_count") == 1 and convex.get("accepted_status") == "Solved_only", "solver determinism weakened")
    projection = _mapping(solver.get("projection"), "projection")
    _require(projection.get("objective").startswith("unique_Euclidean_projection"), "projection objective changed")
    _require(projection.get("post_projection_renormalization_permitted") is False, "post projection mutation enabled")
    rng = _mapping(solver.get("rng"), "rng")
    _require(rng.get("generator") == "numpy.random.Generator_PCG64DXSM" and rng.get("master_seed") == 20260807, "RNG contract changed")
    _require(solver.get("dependency_lock_and_synthetic_golden_solutions_required_before_registry") is True, "solver precondition removed")

    portfolio = _mapping(document.get("portfolio_and_path_contract"), "portfolio contract")
    _require(portfolio.get("historical_initial_target_in_order") == [0.05, 0.05, 0.5, 0.1, 0.1, 0.2], "historical initialization changed")
    _require("independent_of_current_owner_account" in portfolio.get("historical_initialization_rule", ""), "account-independent initialization removed")
    _require(portfolio.get("current_owner_account_transition").startswith("separate_post_research"), "account transition contaminated ranking")
    _require(portfolio.get("constraint_relaxation_or_manual_repair_permitted") is False, "constraint relaxation enabled")

    calendar = _mapping(document.get("calendar_and_nested_validation"), "calendar")
    expected_calendar = {
        "history_ceiling_months_for_date_only_design": 182,
        "effective_maximum_lookback_months": 60,
        "inner_folds_per_outer_fold": 2,
        "inner_validation_months": 6,
        "inner_label_overlap_purge_months": 1,
        "inner_publication_gap_months": 1,
        "inner_post_validation_embargo_months": 1,
        "outer_folds": 5,
        "outer_validation_months": 12,
        "outer_step_months": 12,
        "outer_label_overlap_purge_months": 1,
        "outer_publication_gap_months": 1,
        "outer_post_validation_embargo_months": 1,
        "final_holdout_return_months": 36,
        "pre_holdout_seal_months": 0,
    }
    for key, expected in expected_calendar.items():
        _require(calendar.get(key) == expected, f"calendar parameter changed: {key}")
    _require(calendar.get("date_only_eligibility_proven") is False, "date eligibility falsely opened")
    _require(calendar.get("N_182_five_outer_folds_date_only_feasible") is True, "N182 envelope changed")
    _require(calendar.get("every_outer_fold_recomputes_inner_selection_using_only_outer_training_data") is True, "nested recomputation removed")
    _require(calendar.get("outer_validation_data_may_enter_inner_selection") is False, "outer leakage enabled")

    scoring = _mapping(document.get("family_level_scoring_and_selection"), "scoring")
    adjustment = _mapping(scoring.get("selection_adjustment"), "selection adjustment")
    _require(adjustment.get("status") == "unfrozen_pending_results_blind_size_and_power_simulation", "selection adjustment falsely frozen")
    _require(adjustment.get("method_selected") is False and adjustment.get("passing_required_before_outcome_access") is True, "selection adjustment gate weakened")
    margin = _mapping(scoring.get("positive_economic_margin"), "economic margin")
    _require(margin.get("threshold_frozen") is False and margin.get("passing_required_before_winner_selection") is True, "economic margin falsely resolved")
    _require(scoring.get("winner_selection_authorized") is False, "winner selection enabled")

    costs = _mapping(document.get("cost_tax_fx_contract"), "cost contract")
    _require(costs.get("primary_one_way_cost_bps") == 30.0, "provisional ranking cost changed")
    _require(costs.get("ranking_basis") == "pre_tax_net_of_provisional_implementation_costs", "pre-tax screen changed")
    _require(costs.get("after_tax_candidate_ranking_permitted") is False and costs.get("tax_result_claim_permitted") is False, "tax authority opened")

    holdout = _mapping(document.get("holdout_operations"), "holdout")
    _require(holdout.get("dynamic_re_estimation").startswith("at_each_quarterly_holdout_rebalance"), "holdout re-estimation changed")
    _require("no_change_to_family_grid" in holdout.get("not_refit_meaning", ""), "holdout freeze ambiguous")
    _require(holdout.get("holdout_information_may_change_future_weights") is False, "holdout feedback enabled")
    _require(holdout.get("repeated_holdout_comparisons_permitted") is False and holdout.get("holdout_access_authorized") is False, "holdout opened")

    risk = _mapping(document.get("risk_and_diagnostic_reporting"), "risk reporting")
    _require(risk.get("tail_metric_status") == "descriptive_only_for_36_month_holdout_not_pass_fail_evidence", "tail metrics promoted")
    _require(risk.get("tail_metric_thresholds_may_select_or_reject_family") is False, "tail metrics became gates")
    _require(len(_mapping(risk.get("deterministic_stress_vectors_and_limits"), "stress vectors")) == 4, "stress registry changed")

    regime = _mapping(document.get("regime_timing_separation"), "regime separation")
    _require(regime.get("deployable_regime_timing_weight") == 0.0 and regime.get("regime_timing_allocation_authority") is False, "regime authority opened")
    _require(regime.get("regime_result_can_change_rank_or_gate") is False, "regime result entered selection")

    gates = _mapping(document.get("completion_gates"), "completion gates")
    _require(gates.get("fold_v4_accepted_and_bound") is True and gates.get("preregistration_v3_candidate_complete") is True, "completed foundation gates changed")
    for key, value in gates.items():
        if key not in {"fold_v4_accepted_and_bound", "preregistration_v3_candidate_complete"}:
            _require(value is False, f"completion gate falsely opened: {key}")
    _require(document.get("authority") == EXPECTED_AUTHORITY, "authority block changed")


def validate_fold_v4_envelope(document: Mapping[str, Any]) -> None:
    from app.fund_policy.calendar_fold_contract_v4 import strategic_fold_count

    calendar = document["calendar_and_nested_validation"]
    count = strategic_fold_count(
        n_returns=182,
        effective_lookback=calendar["effective_maximum_lookback_months"],
        inner_folds=calendar["inner_folds_per_outer_fold"],
        inner_validation=calendar["inner_validation_months"],
        outer_validation=calendar["outer_validation_months"],
        outer_step=calendar["outer_step_months"],
        holdout_return_months=calendar["final_holdout_return_months"],
        inner_label_overlap_purge=calendar["inner_label_overlap_purge_months"],
        inner_publication_gap=calendar["inner_publication_gap_months"],
        outer_label_overlap_purge=calendar["outer_label_overlap_purge_months"],
        outer_publication_gap=calendar["outer_publication_gap_months"],
        pre_holdout_seal=calendar["pre_holdout_seal_months"],
    )
    _require(count >= 5, "fold-v4 N182 envelope does not support five outer folds")


def validate_preregistration(
    document: Mapping[str, Any] | None = None, *, repo_root: Path = REPOSITORY_ROOT,
    require_exact_canonical_document: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    canonical = load_canonical_preregistration(repo_root=repo_root)
    candidate = canonical if document is None else dict(document)
    validate_preregistration_semantics(candidate)
    validate_fold_v4_envelope(candidate)
    if require_exact_canonical_document:
        _require(candidate == canonical, "document differs from canonical preregistration")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


__all__ = [
    "CANONICAL_FILE_SHA256", "FAMILY_IDS", "ORDERED_SLEEVES",
    "PREREGISTRATION_PATH", "StrategicTournamentV3ValidationError",
    "load_canonical_preregistration", "validate_bound_files",
    "validate_fold_v4_envelope", "validate_preregistration",
    "validate_preregistration_semantics",
]

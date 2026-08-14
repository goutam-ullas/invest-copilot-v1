"""Fail-closed validator for the results-blind strategic tournament v2.

This module does not read outcomes, estimate weights, rank candidates, select an
allocation, or create orders. It validates the frozen preregistration and its
source-contract bindings before a separate executor may be considered.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


PREREGISTRATION_VERSION = "strategic-allocation-tournament:v2"
PREREGISTRATION_PATH = Path(
    "docs/fund/stage4-strategic-allocation-tournament-prereg-v2-2026-08-07.json"
)
CANONICAL_FILE_SHA256 = "c880f8e08b0f6be7a9ffd171652f9b8ac18d62f60e7324fb0bd800a682e0ff6e"
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]

ORDERED_SLEEVES = (
    "broad_commodities",
    "cash",
    "global_equity",
    "gold",
    "inflation_linked_bonds",
    "nominal_government_bonds",
)
STATIC_CANDIDATE_IDS = (
    "static_cash_100",
    "static_global_equity_100",
    "static_equity_nominal_60_40",
    "static_six_sleeve_equal_weight",
    "static_diversified_growth",
    "static_defensive_real_asset_balance",
)
RISK_ONLY_FAMILY_IDS = (
    "equal_weight",
    "inverse_volatility",
    "equal_risk_contribution",
    "minimum_variance",
    "maximum_diversification",
)
RETURN_AWARE_FAMILY_IDS = (
    "shrunk_mean_variance",
    "ellipsoidal_robust_mean_variance",
    "resampled_mean_variance",
)
EXPECTED_BINDINGS = {
    "outcome_source_manifest": (
        "docs/fund/stage3-existing-outcome-source-manifest-2026-08-06.json",
        "18ea77633ddff8d2a6f8e0ea42ed0b4401900e8632b18b26c916ca6a141e55e9",
        "sealed_exact_sleeve_source_identity_only",
    ),
    "outcome_reconciliation_methodology": (
        "docs/fund/stage3-outcome-reconciliation-methodology-2026-08-06.json",
        "d359d731b2feef0c5e227fde55da291eab6b47c6f0f945aaf7c8d918f5bae0ea",
        "monthly_EUR_total_return_measurement_contract",
    ),
    "measurement_policy": (
        "services/api/config/fund_measurement/pilot_project_owner_personal_fund.json",
        "192b79a6764de90a68d0875b8556fce8bc52cf5462ca827b4d81731a07059109",
        "owner_measurement_cost_tax_hurdle_and_policy_currency_contract",
    ),
    "dutch_tax_research_acceptance": (
        "docs/fund/stage2-dutch-tax-measurement-owner-acceptance-2026-08-06.json",
        "5d8cf0ec415b89b62dbba36d628ec9cdd75906be2bb9e5959c3326397d74cdf4",
        "provisional_research_sensitivity_only_not_after_tax_ranking",
    ),
    "outcome_fx_policy_proposal": (
        "docs/fund/stage3-outcome-FX-policy-proposal-2026-08-06.json",
        "baeee2a212ddb12effd749e80d8a3d0a7b3222bd99b4c962c4f0c4ab90c710a5",
        "pending_fixed_reference_FX_method_that_must_be_accepted_before_outcome_access",
    ),
    "legacy_tournament_code": (
        "services/api/app/fund_policy/tournament.py",
        "7034eb93bd68248b2c21fd0f8593cefe24d5ab76bda234e76c7429c3301b66ab",
        "inspected_legacy_v1_reference_not_an_executable_dependency_for_v2",
    ),
    "legacy_tournament_result": (
        "docs/fund/portfolio-selection-tournament-2026-08-03.json",
        "ebe2283b7cf2f30f4475979c4c482bfdecfb56f0f61ed6ca6f66594202b6a9d6",
        "quarantined_prior_result_not_read_for_candidate_or_threshold_selection",
    ),
}
EXPECTED_AUTHORITY = {
    "preregistration_candidate_complete": True,
    "independent_review_passed": False,
    "owner_accepted": False,
    "outcome_value_access_authorized": False,
    "candidate_registry_generation_authorized": False,
    "calibration_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "winner_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}
EXPECTED_TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "tournament_version",
    "as_of_date",
    "owner_profile_id",
    "status",
    "purpose",
    "bindings",
    "results_blind_attestation",
    "universe",
    "static_benchmark_candidates",
    "dynamic_candidate_generation",
    "portfolio_constraints",
    "cost_tax_and_fx",
    "chronological_validation",
    "objective_and_scoring",
    "hard_gates",
    "regime_timing_separation",
    "execution_preconditions",
    "required_outputs",
    "pending_decisions_and_blockers",
    "authority",
}


class StrategicTournamentV2ValidationError(ValueError):
    """Raised when the frozen preregistration fails closed."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV2ValidationError(message)


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    _require(isinstance(value, Mapping), f"{name} must be an object")
    return value


def _sequence(value: Any, name: str) -> Sequence[Any]:
    _require(
        isinstance(value, Sequence) and not isinstance(value, (str, bytes)),
        f"{name} must be an array",
    )
    return value


def _assert_finite_numbers(value: Any, path: str = "document") -> None:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, (int, float)):
        _require(math.isfinite(float(value)), f"{path} contains a non-finite number")
        return
    if isinstance(value, Mapping):
        for key, nested in value.items():
            _assert_finite_numbers(nested, f"{path}.{key}")
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, nested in enumerate(value):
            _assert_finite_numbers(nested, f"{path}[{index}]")


def load_canonical_preregistration(
    *, repo_root: Path = REPOSITORY_ROOT
) -> dict[str, Any]:
    path = repo_root / PREREGISTRATION_PATH
    _require(path.is_file(), f"missing canonical preregistration: {path}")
    actual_hash = _sha256(path)
    _require(
        actual_hash == CANONICAL_FILE_SHA256,
        "canonical preregistration byte hash mismatch",
    )
    with path.open("r", encoding="utf-8") as handle:
        document = json.load(handle)
    _require(isinstance(document, dict), "canonical preregistration must be an object")
    return document


def validate_bound_files(
    document: Mapping[str, Any], *, repo_root: Path = REPOSITORY_ROOT
) -> None:
    bindings = _mapping(document.get("bindings"), "bindings")
    _require(set(bindings) == set(EXPECTED_BINDINGS), "binding registry is not exact")
    for binding_id, (expected_path, expected_hash, expected_role) in EXPECTED_BINDINGS.items():
        binding = _mapping(bindings.get(binding_id), f"bindings.{binding_id}")
        _require(
            set(binding) == {"path", "sha256", "role"},
            f"binding {binding_id} schema is not exact",
        )
        _require(binding.get("path") == expected_path, f"binding {binding_id} path changed")
        _require(binding.get("sha256") == expected_hash, f"binding {binding_id} hash changed")
        _require(binding.get("role") == expected_role, f"binding {binding_id} role changed")
        bound_path = repo_root / expected_path
        _require(bound_path.is_file(), f"bound file missing: {expected_path}")
        _require(_sha256(bound_path) == expected_hash, f"bound file drift: {binding_id}")


def validate_preregistration_semantics(document: Mapping[str, Any]) -> None:
    """Validate critical semantics independently of the canonical byte hash."""
    _require(set(document) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema is not exact")
    _require(document.get("schema_version") == "2.0", "schema version changed")
    _require(
        document.get("artifact") == "stage4_strategic_allocation_tournament_preregistration_v2",
        "artifact id changed",
    )
    _require(document.get("tournament_version") == PREREGISTRATION_VERSION, "version changed")
    _require(document.get("as_of_date") == "2026-08-07", "as-of date changed")
    _require(document.get("owner_profile_id") == "pilot_project_owner_personal_fund", "owner changed")
    _require(
        document.get("status")
        == "results_blind_preregistration_pending_independent_review_and_owner_acceptance",
        "status is not pending review and owner acceptance",
    )
    _assert_finite_numbers(document)

    universe = _mapping(document.get("universe"), "universe")
    _require(tuple(universe.get("ordered_sleeves", ())) == ORDERED_SLEEVES, "sleeves changed")
    _require(universe.get("policy_currency") == "EUR", "policy currency changed")
    _require(universe.get("frequency") == "monthly", "frequency changed")
    _require(universe.get("all_candidates_must_address_exactly_this_universe") is True, "universe weakened")
    for key in (
        "substitute_assets_permitted",
        "managed_futures_included",
        "individual_security_selection_included",
        "leverage_permitted",
        "shorting_permitted",
    ):
        _require(universe.get(key) is False, f"universe control weakened: {key}")

    static_candidates = _sequence(
        document.get("static_benchmark_candidates"), "static_benchmark_candidates"
    )
    _require(
        tuple(candidate.get("candidate_id") for candidate in static_candidates)
        == STATIC_CANDIDATE_IDS,
        "static candidate registry changed",
    )
    for candidate in static_candidates:
        weights = _mapping(candidate.get("weights"), "static candidate weights")
        _require(tuple(weights) == ORDERED_SLEEVES, "static candidate sleeve order changed")
        values = list(weights.values())
        _require(
            all(
                isinstance(weight, (int, float))
                and not isinstance(weight, bool)
                and math.isfinite(float(weight))
                and 0.0 <= float(weight) <= 1.0
                for weight in values
            ),
            "static candidate has invalid weights",
        )
        _require(abs(sum(float(weight) for weight in values) - 1.0) <= 1e-12, "weights do not sum to one")

    generation = _mapping(document.get("dynamic_candidate_generation"), "dynamic generation")
    _require(generation.get("full_sample_weight_estimation_permitted") is False, "full-sample estimation enabled")
    _require(generation.get("validation_or_holdout_weight_estimation_permitted") is False, "validation leakage enabled")
    _require(generation.get("manual_weight_adjustment_after_outcome_access_permitted") is False, "manual outcome fitting enabled")
    _require(generation.get("lookback_months_grid") == [36, 60, 84], "lookback grid changed")
    _require(generation.get("candidate_registry_must_be_materialized_and_hashed_before_outcome_access") is True, "candidate registry freeze removed")
    covariance = _mapping(generation.get("covariance_contract"), "covariance contract")
    _require(covariance.get("shrinkage_intensity_grid") == [0.25, 0.5, 0.75, 1.0], "covariance grid changed")
    _require(covariance.get("training_only") is True, "covariance training-only gate removed")
    risk_families = _sequence(generation.get("risk_only_families"), "risk-only families")
    return_families = _sequence(generation.get("return_aware_families"), "return-aware families")
    _require(tuple(item.get("family_id") for item in risk_families) == RISK_ONLY_FAMILY_IDS, "risk-only families changed")
    _require(tuple(item.get("family_id") for item in return_families) == RETURN_AWARE_FAMILY_IDS, "return-aware families changed")
    _require(
        generation.get("frozen_candidate_counts")
        == {
            "static_benchmarks": 6,
            "risk_only_dynamic": 40,
            "return_aware_dynamic": 324,
            "total": 370,
        },
        "candidate counts changed",
    )
    for family in return_families:
        parameters = _mapping(family.get("hyperparameters"), "return-aware hyperparameters")
        _require(parameters.get("lookback_months") == [60, 84], "return-aware lookback changed")
        _require(parameters.get("covariance_shrinkage") == [0.5, 0.75, 1.0], "return-aware covariance shrinkage changed")
        _require(parameters.get("mean_shrinkage") == [0.75, 0.9, 1.0], "mean shrinkage changed")
        _require(parameters.get("risk_aversion") == [3.0, 6.0, 12.0], "risk-aversion grid changed")

    constraints = _mapping(document.get("portfolio_constraints"), "portfolio constraints")
    _require(constraints.get("long_only") is True, "long-only constraint removed")
    _require(constraints.get("fully_invested_weight_sum") == 1.0, "full-investment constraint changed")
    _require(
        constraints.get("sleeve_bounds")
        == {
            "broad_commodities": [0.0, 0.15],
            "cash": [0.02, 0.4],
            "global_equity": [0.15, 0.65],
            "gold": [0.0, 0.2],
            "inflation_linked_bonds": [0.0, 0.25],
            "nominal_government_bonds": [0.1, 0.5],
        },
        "sleeve bounds changed",
    )
    _require(constraints.get("constraint_relaxation_permitted") is False, "constraint relaxation enabled")
    _require(constraints.get("one_way_turnover_per_rebalance_maximum") == 0.25, "turnover cap changed")

    costs = _mapping(document.get("cost_tax_and_fx"), "cost tax and FX")
    _require(costs.get("primary_one_way_cost_bps") == 15.0, "primary cost changed")
    _require(costs.get("one_way_cost_sensitivity_bps") == [5.0, 15.0, 30.0], "cost grid changed")
    _require(costs.get("after_tax_candidate_ranking_permitted") is False, "after-tax ranking enabled")
    _require(costs.get("tax_law_inference_permitted") is False, "tax-law inference enabled")
    _require(costs.get("FX_carry_forward_interpolation_or_nearest_date_permitted") is False, "FX fallback enabled")
    _require(costs.get("FX_policy_must_be_independently_reviewed_and_owner_accepted_before_outcome_access") is True, "FX gate weakened")

    validation = _mapping(document.get("chronological_validation"), "chronological validation")
    _require(validation.get("minimum_complete_common_months") == 180, "minimum history changed")
    _require(validation.get("final_holdout_months") == 36, "holdout changed")
    outer = _mapping(validation.get("outer_design"), "outer design")
    inner = _mapping(validation.get("inner_design_for_hyperparameter_selection"), "inner design")
    _require(
        outer == {
            "method": "expanding_window_walk_forward",
            "initial_training_months": 84,
            "validation_months": 12,
            "step_months": 12,
            "minimum_outer_folds_before_holdout": 5,
            "purge_months": 1,
            "embargo_months": 1,
        },
        "outer design changed",
    )
    _require(inner.get("initial_training_months") == 60, "inner training changed")
    _require(inner.get("minimum_inner_folds") == 2, "inner folds changed")
    _require(inner.get("purge_months") == 1 and inner.get("embargo_months") == 1, "inner leakage controls changed")
    _require(validation.get("regime_labels_used_for_training_selection_or_weighting") is False, "regime leakage enabled")
    _require(validation.get("regime_timing_authority") == "zero", "regime authority changed")

    scoring = _mapping(document.get("objective_and_scoring"), "objective and scoring")
    _require(scoring.get("risk_aversion_reporting") == 6.0, "reporting risk aversion changed")
    _require(scoring.get("multiplicity_rule") == "one_development_champion_selected_by_the_frozen_score_then_one_final_holdout_evaluation_no_repeated_holdout_comparisons", "holdout multiplicity rule changed")

    gates = _mapping(document.get("hard_gates"), "hard gates")
    _require(gates.get("annualized_volatility_maximum") == 0.1, "volatility gate changed")
    _require(gates.get("maximum_drawdown_absolute_maximum") == 0.2, "drawdown gate changed")
    _require(gates.get("any_gate_failure_rule") == "candidate_is_ineligible_no_compensating_score_or_manual_override", "hard-gate behavior changed")
    stresses = _sequence(gates.get("deterministic_stress_tests"), "deterministic stresses")
    _require(len(stresses) == 4, "deterministic stress registry changed")
    for stress in stresses:
        _require(len(stress.get("sleeve_simple_returns_in_order", ())) == len(ORDERED_SLEEVES), "stress vector dimension changed")

    regime = _mapping(document.get("regime_timing_separation"), "regime separation")
    _require(regime.get("deployable_regime_timing_weight") == 0.0, "regime weight is not zero")
    _require(regime.get("regime_timing_allocation_authority") is False, "regime authority enabled")
    for key in (
        "regime_features_read",
        "regime_labels_used_for_candidate_generation",
        "regime_labels_used_for_hyperparameter_selection",
        "regime_labels_used_for_weighting",
        "regime_conditioned_weights_permitted",
        "regime_result_can_change_rank_or_gate",
    ):
        _require(regime.get(key) is False, f"regime control weakened: {key}")

    attestation = _mapping(document.get("results_blind_attestation"), "results-blind attestation")
    _require(attestation and all(value is False for value in attestation.values()), "results-blind attestation opened")
    _require(document.get("authority") == EXPECTED_AUTHORITY, "authority block changed")
    pending = _mapping(document.get("pending_decisions_and_blockers"), "pending decisions")
    _require(pending.get("independent_preregistration_review") == "pending", "review is not pending")
    _require(pending.get("owner_preregistration_acceptance") == "pending", "owner decision is not pending")
    _require(pending.get("allocation_decision") == "not_requested", "allocation decision was requested")


def validate_preregistration(
    document: Mapping[str, Any] | None = None,
    *,
    repo_root: Path = REPOSITORY_ROOT,
    require_exact_canonical_document: bool = True,
    verify_bound_files: bool = True,
) -> dict[str, Any]:
    """Return the validated document or raise without reading any outcome data."""
    canonical = load_canonical_preregistration(repo_root=repo_root)
    candidate = canonical if document is None else dict(document)
    validate_preregistration_semantics(candidate)
    if require_exact_canonical_document:
        _require(candidate == canonical, "document differs from the canonical preregistration")
    if verify_bound_files:
        validate_bound_files(candidate, repo_root=repo_root)
    return candidate


__all__ = [
    "CANONICAL_FILE_SHA256",
    "ORDERED_SLEEVES",
    "PREREGISTRATION_PATH",
    "PREREGISTRATION_VERSION",
    "RETURN_AWARE_FAMILY_IDS",
    "RISK_ONLY_FAMILY_IDS",
    "STATIC_CANDIDATE_IDS",
    "StrategicTournamentV2ValidationError",
    "load_canonical_preregistration",
    "validate_bound_files",
    "validate_preregistration",
    "validate_preregistration_semantics",
]

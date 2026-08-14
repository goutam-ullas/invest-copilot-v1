from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy.strategic_tournament_v2 import (
    CANONICAL_FILE_SHA256,
    ORDERED_SLEEVES,
    PREREGISTRATION_PATH,
    RETURN_AWARE_FAMILY_IDS,
    RISK_ONLY_FAMILY_IDS,
    STATIC_CANDIDATE_IDS,
    StrategicTournamentV2ValidationError,
    load_canonical_preregistration,
    validate_bound_files,
    validate_preregistration,
    validate_preregistration_semantics,
)


REPO_ROOT = Path(__file__).resolve().parents[3]


def _document() -> dict:
    return load_canonical_preregistration(repo_root=REPO_ROOT)


def test_canonical_file_hash_and_full_validation_are_clean():
    path = REPO_ROOT / PREREGISTRATION_PATH
    assert hashlib.sha256(path.read_bytes()).hexdigest() == CANONICAL_FILE_SHA256
    assert validate_preregistration(repo_root=REPO_ROOT) == json.loads(
        path.read_text(encoding="utf-8")
    )


def test_all_bound_contract_bytes_are_exact():
    validate_bound_files(_document(), repo_root=REPO_ROOT)


def test_exact_six_sleeves_are_frozen_in_order_everywhere():
    document = _document()
    assert tuple(document["universe"]["ordered_sleeves"]) == ORDERED_SLEEVES
    for candidate in document["static_benchmark_candidates"]:
        assert tuple(candidate["weights"]) == ORDERED_SLEEVES
        assert sum(candidate["weights"].values()) == pytest.approx(1.0)
    for stress in document["hard_gates"]["deterministic_stress_tests"]:
        assert len(stress["sleeve_simple_returns_in_order"]) == len(ORDERED_SLEEVES)


def test_static_and_dynamic_family_registries_are_frozen():
    document = _document()
    assert tuple(
        candidate["candidate_id"] for candidate in document["static_benchmark_candidates"]
    ) == STATIC_CANDIDATE_IDS
    generation = document["dynamic_candidate_generation"]
    assert tuple(item["family_id"] for item in generation["risk_only_families"]) == RISK_ONLY_FAMILY_IDS
    assert tuple(item["family_id"] for item in generation["return_aware_families"]) == RETURN_AWARE_FAMILY_IDS


def test_nested_training_only_and_single_holdout_controls_are_closed():
    document = _document()
    generation = document["dynamic_candidate_generation"]
    validation = document["chronological_validation"]
    assert generation["full_sample_weight_estimation_permitted"] is False
    assert generation["validation_or_holdout_weight_estimation_permitted"] is False
    assert generation["manual_weight_adjustment_after_outcome_access_permitted"] is False
    assert validation["final_holdout_months"] == 36
    assert validation["outer_design"]["minimum_outer_folds_before_holdout"] == 5
    assert validation["inner_design_for_hyperparameter_selection"]["minimum_inner_folds"] == 2
    assert "open_once_only" in validation["holdout_opening_rule"]


def test_return_aware_families_have_frozen_shrinkage_and_uncertainty_grids():
    families = _document()["dynamic_candidate_generation"]["return_aware_families"]
    for family in families:
        parameters = family["hyperparameters"]
        assert parameters["lookback_months"] == [60, 84]
        assert parameters["covariance_shrinkage"] == [0.5, 0.75, 1.0]
        assert parameters["mean_shrinkage"] == [0.75, 0.9, 1.0]
        assert parameters["risk_aversion"] == [3.0, 6.0, 12.0]
    robust = next(item for item in families if item["family_id"] == "ellipsoidal_robust_mean_variance")
    assert robust["hyperparameters"]["uncertainty_radius"] == [1.0, 1.645, 1.96]
    resampled = next(item for item in families if item["family_id"] == "resampled_mean_variance")
    assert resampled["hyperparameters"]["bootstrap_replications"] == [500]


def test_frozen_candidate_counts_match_cartesian_hyperparameter_grids():
    generation = _document()["dynamic_candidate_generation"]

    def count(families):
        total = 0
        for family in families:
            combinations = 1
            for values in family["hyperparameters"].values():
                combinations *= len(values)
            total += combinations
        return total

    risk_count = count(generation["risk_only_families"])
    return_count = count(generation["return_aware_families"])
    assert risk_count == 40
    assert return_count == 324
    assert generation["frozen_candidate_counts"] == {
        "static_benchmarks": 6,
        "risk_only_dynamic": risk_count,
        "return_aware_dynamic": return_count,
        "total": 6 + risk_count + return_count,
    }


def test_cost_tax_fx_and_regime_authority_fail_closed():
    document = _document()
    costs = document["cost_tax_and_fx"]
    regime = document["regime_timing_separation"]
    assert costs["one_way_cost_sensitivity_bps"] == [5.0, 15.0, 30.0]
    assert costs["after_tax_candidate_ranking_permitted"] is False
    assert costs["FX_carry_forward_interpolation_or_nearest_date_permitted"] is False
    assert costs["FX_policy_must_be_independently_reviewed_and_owner_accepted_before_outcome_access"] is True
    assert regime["deployable_regime_timing_weight"] == 0.0
    assert regime["regime_timing_allocation_authority"] is False
    assert regime["regime_result_can_change_rank_or_gate"] is False


def test_every_results_blind_control_and_operational_authority_is_closed():
    document = _document()
    assert all(value is False for value in document["results_blind_attestation"].values())
    authority = document["authority"]
    assert authority["preregistration_candidate_complete"] is True
    assert all(
        value is False
        for key, value in authority.items()
        if key != "preregistration_candidate_complete"
    )


@pytest.mark.parametrize(
    "mutator",
    [
        lambda doc: doc["universe"]["ordered_sleeves"].reverse(),
        lambda doc: doc["static_benchmark_candidates"][0]["weights"].update({"cash": 0.99}),
        lambda doc: doc["dynamic_candidate_generation"]["risk_only_families"].pop(),
        lambda doc: doc["dynamic_candidate_generation"]["return_aware_families"][0]["hyperparameters"]["mean_shrinkage"].append(0.5),
        lambda doc: doc["dynamic_candidate_generation"].update({"full_sample_weight_estimation_permitted": True}),
        lambda doc: doc["portfolio_constraints"].update({"constraint_relaxation_permitted": True}),
        lambda doc: doc["cost_tax_and_fx"].update({"after_tax_candidate_ranking_permitted": True}),
        lambda doc: doc["cost_tax_and_fx"].update({"FX_carry_forward_interpolation_or_nearest_date_permitted": True}),
        lambda doc: doc["chronological_validation"]["outer_design"].update({"purge_months": 0}),
        lambda doc: doc["chronological_validation"].update({"regime_timing_authority": "advisory"}),
        lambda doc: doc["hard_gates"].update({"maximum_drawdown_absolute_maximum": 0.3}),
        lambda doc: doc["regime_timing_separation"].update({"deployable_regime_timing_weight": 0.01}),
        lambda doc: doc["results_blind_attestation"].update({"return_values_read_for_v2": True}),
        lambda doc: doc["authority"].update({"allocation_authorized": True}),
        lambda doc: doc["pending_decisions_and_blockers"].update({"owner_preregistration_acceptance": "accepted"}),
    ],
)
def test_semantic_mutations_fail_even_without_canonical_document_comparison(mutator):
    document = copy.deepcopy(_document())
    mutator(document)
    with pytest.raises(StrategicTournamentV2ValidationError):
        validate_preregistration_semantics(document)


def test_duplicate_static_candidate_id_is_rejected():
    document = copy.deepcopy(_document())
    document["static_benchmark_candidates"][1]["candidate_id"] = STATIC_CANDIDATE_IDS[0]
    with pytest.raises(StrategicTournamentV2ValidationError, match="static candidate registry"):
        validate_preregistration_semantics(document)


def test_nonfinite_numeric_configuration_is_rejected():
    document = copy.deepcopy(_document())
    document["hard_gates"]["annualized_volatility_maximum"] = float("nan")
    with pytest.raises(StrategicTournamentV2ValidationError, match="non-finite"):
        validate_preregistration_semantics(document)


def test_noncritical_text_change_still_fails_exact_canonical_comparison():
    document = copy.deepcopy(_document())
    document["purpose"] += "_changed"
    with pytest.raises(StrategicTournamentV2ValidationError, match="differs from the canonical"):
        validate_preregistration(
            document,
            repo_root=REPO_ROOT,
            verify_bound_files=False,
        )


def test_binding_role_or_registry_change_is_rejected_semantically():
    document = copy.deepcopy(_document())
    document["bindings"]["legacy_tournament_code"]["role"] = "executable_dependency"
    with pytest.raises(StrategicTournamentV2ValidationError, match="role changed"):
        validate_bound_files(document, repo_root=REPO_ROOT)


def test_validator_module_has_no_tournament_execution_surface():
    import app.fund_policy.strategic_tournament_v2 as module

    assert not hasattr(module, "run_tournament")
    assert not hasattr(module, "select_weights")
    assert not hasattr(module, "generate_orders")

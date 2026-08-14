"""Fail-closed validator for the additive calendar-fold v2 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import calendar_fold_contract_v2 as candidate


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = (
    REPO_ROOT
    / "docs/fund/stage3-stage4-calendar-fold-contract-v2-independent-review-2026-08-07.json"
)
CANONICAL_SHA256 = "75cc001f71a803df7f8af4d5cbfbf0fd67884844bc35f1c796a8366e7fac770e"

EXPECTED_BINDINGS = {
    "calendar_fold_v2_json": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v2-2026-08-07.json",
        "94e3d3b002a61bd42a8ed4dd31c65eda02f71ae23454cd8d9f602e850f51e2b0",
        "reviewed_v2_candidate_json_unchanged",
    ),
    "calendar_fold_v2_implementation": (
        "services/api/app/fund_policy/calendar_fold_contract_v2.py",
        "14a9224f7229073537dcb116b8e6cb5451e060e4b95b9e99038143e161f8bfc1",
        "reviewed_v2_candidate_code_unchanged",
    ),
    "calendar_fold_v2_tests": (
        "services/api/tests/test_calendar_fold_contract_v2.py",
        "27ab99001c0430f319652497bc7211eccda6b356c228600a5b5a7b0134a15384",
        "reviewed_v2_candidate_tests_unchanged",
    ),
    "rejected_v1_contract": (
        "docs/fund/stage3-stage4-calendar-fold-contract-2026-08-07.json",
        "7c33fbaa1ca3619e235e7f61d1e314756b5b987cd62e317435f2f311de308529",
        "review_chain_rejected_predecessor",
    ),
    "v1_independent_review": (
        "docs/fund/stage3-stage4-calendar-fold-contract-independent-review-2026-08-07.json",
        "cbef234f407c532f24d6659ff9ddd12cb6a7fa61f16cf3a439800ce27f9ab45e",
        "review_chain_predecessor_findings_and_remediation",
    ),
    "date_only_ceiling": (
        "docs/fund/stage3-stage4-date-only-eligibility-ceiling-2026-08-07.json",
        "7c106a9f050d650c40c10a1d92514beb55ce7ef70c72986563445e9ee768c3cf",
        "review_chain_metadata_only_N_182_upper_ceiling",
    ),
    "rejected_PIT_v4_design": (
        "docs/fund/stage3-pit-v4-continuous-forecast-design-2026-08-07.json",
        "78451fed8b5296eb63faaace792234b0ef93d99ab9ab0c59d5f63ec603f9e3aa",
        "review_chain_positive_PIT_parameter_source_not_authority",
    ),
    "rejected_strategic_v2_design": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v2-2026-08-07.json",
        "c880f8e08b0f6be7a9ffd171652f9b8ac18d62f60e7324fb0bd800a682e0ff6e",
        "review_chain_positive_strategic_parameter_source_not_authority",
    ),
}

EXPECTED_AUTHORITY = {
    "candidate_v2_mutation_authorized": False,
    "source_value_access_authorized": False,
    "outcome_access_authorized": False,
    "database_value_access_authorized": False,
    "calibration_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "champion_or_winner_selection_authorized": False,
    "factor_or_model_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}

EXPECTED_GATE_NAMES = {
    "zero_holdout_identity_is_exact",
    "all_emitted_intervals_are_within_zero_to_N",
    "infeasible_gap_and_seal_inputs_fail_closed",
    "authority_semantics_survive_intentional_rehash_testing",
    "embargo_and_publication_gap_interpretation_frozen",
    "positive_parameter_N_182_N_208_N_213_regression_arithmetic_preserved",
    "new_independent_review_completed",
    "owner_acceptance_recorded_after_clean_review",
}

EXPECTED_FINDINGS = [
    {
        "finding_id": "high_zero_holdout_phantom_return_cells",
        "severity": "high",
        "finding": (
            "a_complete_zero_quantity_forecast_origin_holdout_reserves_H_minus_1_"
            "trailing_return_cells_instead_of_the_empty_terminal_interval"
        ),
        "consequence": (
            "general_fold_capacity_is_understated_and_zero_holdout_unit_identity_is_false"
        ),
        "required_remediation": (
            "special_case_Q_zero_as_origin_interval_M_M_and_return_cell_interval_N_N_"
            "then_exhaustively_test_all_N_and_H_boundaries"
        ),
    },
    {
        "finding_id": "high_negative_oversized_pre_holdout_seal",
        "severity": "high",
        "finding": (
            "an_oversized_pre_holdout_seal_can_emit_negative_intervals_and_a_negative_"
            "champion_freeze_boundary_while_asserting_valid_chronology"
        ),
        "consequence": (
            "the_schedule_surface_does_not_fail_closed_for_validly_typed_but_"
            "infeasible_domain_inputs"
        ),
        "required_remediation": (
            "reject_any_gap_or_seal_configuration_that_places_an_interval_outside_"
            "zero_to_N_or_reverses_interval_order"
        ),
    },
    {
        "finding_id": "high_semantic_rebind_weaknesses",
        "severity": "high",
        "finding": (
            "multiple_authority_defining_semantics_pass_the_v2_validator_after_an_"
            "intentional_canonical_rehash"
        ),
        "consequence": (
            "the_validator_protects_current_bytes_but_not_the_meaning_required_for_"
            "authoritative_governance"
        ),
        "required_remediation": (
            "semantically_validate_every_interval_reuse_freeze_holdout_and_gap_rule_"
            "with_one_after_rehash_mutation_test_per_rule"
        ),
    },
    {
        "finding_id": "medium_provisional_embargo_interpretation",
        "severity": "medium",
        "finding": (
            "the_rejected_strategic_designs_one_embargo_month_is_provisionally_mapped_"
            "to_a_pre_validation_publication_gap_while_v2_also_materializes_a_separate_"
            "post_validation_embargo"
        ),
        "consequence": (
            "N_208_is_correct_for_the_explicit_v2_mapping_but_is_not_a_unique_"
            "interpretation_of_the_rejected_design"
        ),
        "required_remediation": (
            "freeze_owner_accepted_purge_publication_post_validation_embargo_and_pre_"
            "holdout_semantics_before_using_the_arithmetic_in_a_new_preregistration"
        ),
    },
    {
        "finding_id": "medium_boundary_tests_incomplete",
        "severity": "medium",
        "finding": (
            "the_passing_v2_suite_does_not_cover_zero_holdouts_oversized_seals_or_the_"
            "full_set_of_after_rehash_semantic_attacks"
        ),
        "consequence": (
            "passing_candidate_tests_do_not_establish_general_domain_or_semantic_authority"
        ),
        "required_remediation": (
            "add_exhaustive_zero_positive_and_infeasible_domain_tests_plus_strict_"
            "semantic_mutations_to_the_successor"
        ),
    },
]


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict_equal(actual[key], expected[key]) for key in expected
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict_equal(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("calendar v2 review binding registry differs")
    root = repo_root.resolve()
    for key, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        expected = {"path": expected_path, "sha256": expected_sha, "role": expected_role}
        if not _strict_equal(bindings[key], expected):
            raise ValueError("calendar v2 review binding identity differs")
        relative = Path(expected_path)
        path = repo_root / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.is_symlink()
            or root not in path.resolve().parents
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha
        ):
            raise ValueError("calendar v2 review binding is missing or changed")


def _pit_count(n_returns: int) -> int:
    horizon = 12
    holdout_start = n_returns - horizon + 1 - 24
    development_stop = max(0, holdout_start - horizon + 1)
    first = 120 + horizon - 1
    numerator = development_stop - first - 12
    return 0 if numerator < 0 else 1 + numerator // 12


def _strategic_count(n_returns: int) -> int:
    first = 84 + 1 + 1 + 2 * 12 + 1 + 1
    numerator = n_returns - 36 - first - 12
    return 0 if numerator < 0 else 1 + numerator // 12


def _validate_positive_arithmetic(arithmetic: Any) -> None:
    if not isinstance(arithmetic, Mapping) or set(arithmetic) != {
        "scope", "PIT", "strategic", "holdout_units"
    }:
        raise ValueError("calendar v2 review accepted arithmetic fields differ")
    pit = arithmetic["PIT"]
    expected_pit = {
        "parameters": {
            "H": 12, "R": 120, "P": 0, "G": 0, "V": 12, "S": 12,
            "Q_forecast_origins": 24, "K_required": 3,
        },
        "formula": "N_min=R+P+G+V+(K-1)*S+Q+3*(H-1)",
        "folds_at_N_182": 0,
        "minimum_N_for_three_folds": 213,
        "N_213_last_development_return_cells": [155, 178],
        "N_213_holdout_return_cells": [178, 213],
        "strict_holdout_return_cell_isolation_at_N_213": True,
    }
    strategic = arithmetic["strategic"]
    expected_strategic = {
        "parameters": {
            "L": 84, "K_inner": 2, "V_inner": 12, "P_inner": 1,
            "G_inner": 1, "K_outer": 5, "V_outer": 12, "S_outer": 12,
            "P_outer": 1, "G_outer": 1, "Q_return_months": 36,
        },
        "first_outer_validation_start": 112,
        "folds_at_N_182": 2,
        "minimum_N_for_five_folds": 208,
        "N_208_last_development_return_cells": [160, 172],
        "N_208_holdout_return_cells": [172, 208],
        "strict_holdout_return_cell_isolation_at_N_208": True,
    }
    expected_units = {
        "twenty_four_forecast_origins_span_return_months_at_H_12": 35,
        "twenty_four_return_months_contain_complete_origins_at_H_12": 13,
        "units_are_interchangeable": False,
    }
    if (
        arithmetic["scope"] != "positive_bound_parameters_only_not_general_domain_authority"
        or not _strict_equal(pit, expected_pit)
        or not _strict_equal(strategic, expected_strategic)
        or not _strict_equal(arithmetic["holdout_units"], expected_units)
        or _pit_count(182) != 0
        or _pit_count(212) != 2
        or _pit_count(213) != 3
        or _strategic_count(182) != 2
        or _strategic_count(207) != 4
        or _strategic_count(208) != 5
    ):
        raise ValueError("calendar v2 review positive arithmetic differs")


def _validate_adversarial_evidence(evidence: Any) -> None:
    expected = {
        "zero_forecast_origin_holdout": {
            "inputs": {"N": 182, "H": 12, "Q": 0, "unit": "forecast_origins"},
            "actual_origin_interval": [171, 171],
            "actual_return_cell_interval": [171, 182],
            "actual_phantom_return_cell_count": 11,
            "required_return_cell_interval": [182, 182],
            "required_return_cell_count": 0,
        },
        "oversized_pre_holdout_seal": {
            "inputs": {
                "N": 5, "H": 2, "Q": 1, "unit": "forecast_origins",
                "pre_holdout_seal": 10,
            },
            "actual_pre_holdout_seal_interval": [-7, 3],
            "actual_champion_freeze_boundary": -7,
            "actual_validity_flag": True,
            "required_behavior": "reject_input_before_emitting_any_out_of_domain_interval",
        },
        "semantic_rebind_attacks": {
            "attack_method": (
                "mutate_one_authority_defining_statement_recompute_candidate_canonical_"
                "hash_then_invoke_v2_validator_in_memory"
            ),
            "mutations_accepted_by_v2_validator": [
                "champion_freeze_rule_allows_freeze_after_holdout",
                "prior_validation_reuse_rule_allows_immediate_reuse",
                "forecast_origin_holdout_definition_claims_units_are_interchangeable",
                "post_validation_embargo_definition_claims_no_effect",
            ],
            "accepted_mutation_count": 4,
            "required_behavior": (
                "reject_each_semantic_mutation_even_after_intentional_rehash"
            ),
        },
    }
    if not _strict_equal(evidence, expected):
        raise ValueError("calendar v2 review adversarial evidence differs")
    zero = candidate.holdout_layout(
        n_returns=182, horizon=12, quantity=0, unit="forecast_origins"
    )
    seal = candidate.pit_schedule(
        n_returns=5, horizon=2, minimum_mature_labels=1,
        validation_origins=1, step_origins=1, holdout_quantity=1,
        holdout_unit="forecast_origins", requested_folds=0,
        pre_holdout_seal=10,
    )
    if (
        zero["origin_interval"] != [171, 171]
        or zero["return_cell_interval"] != [171, 182]
        or zero["return_cell_count"] != 11
        or seal["pre_holdout_seal_interval"] != [-7, 3]
        or seal["champion_freeze_boundary"] != -7
        or seal["champion_freeze_precedes_any_holdout_return_cell"] is not True
    ):
        raise ValueError("calendar v2 review bound defect evidence no longer reproduces")


def validate_calendar_fold_contract_v2_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer",
        "status", "purpose", "additive_review_only", "bindings", "review_boundary",
        "verdict", "accepted_arithmetic", "adversarial_evidence", "findings",
        "required_successor_gates", "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("calendar v2 review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("calendar v2 review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage3_stage4_calendar_fold_contract_v2_independent_review",
        "as_of_date": "2026-08-07",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "reviewer": "independent_codex_calendar_fold_v2_reviewer",
        "status": "independent_review_complete_v2_rejected_as_authoritative_date_only_foundation",
        "purpose": (
            "record_an_additive_results_blind_adversarial_review_of_calendar_fold_v2_"
            "without_altering_the_candidate_or_authorizing_value_access"
        ),
        "additive_review_only": True,
    }
    if not _strict_equal({key: payload[key] for key in identity}, identity):
        raise ValueError("calendar v2 review identity differs")
    _validate_bindings(payload["bindings"], repo_root)

    expected_boundary = {
        "source_scope": (
            "bound_json_code_tests_reviews_methodology_date_metadata_and_synthetic_"
            "integer_indices_only"
        ),
        "observation_values_accessed": False,
        "return_values_computed": False,
        "account_or_holdings_values_accessed": False,
        "database_rows_accessed": False,
        "provider_endpoints_accessed": False,
        "quarantined_results_accessed": False,
        "calibration_or_empirical_backtest_run": False,
        "candidate_v2_files_edited": False,
        "synthetic_integer_boundary_attacks_performed": True,
        "intentional_in_memory_semantic_rebind_attacks_performed": True,
    }
    if not _strict_equal(payload["review_boundary"], expected_boundary):
        raise ValueError("calendar v2 review no-value boundary differs")
    expected_verdict = {
        "calendar_fold_v2_accepted_as_authoritative_date_only_foundation": False,
        "calendar_fold_v2_positive_parameter_arithmetic_accepted": True,
        "calendar_fold_v2_may_remain_as_rejected_results_blind_candidate": True,
        "PIT_v4_rejection_preserved": True,
        "strategic_v2_rejection_preserved": True,
        "outcome_or_source_value_access_accepted": False,
        "required_disposition": (
            "replace_with_a_fail_closed_v3_successor_and_obtain_new_independent_"
            "review_before_any_value_access"
        ),
    }
    if not _strict_equal(payload["verdict"], expected_verdict):
        raise ValueError("calendar v2 review rejection verdict differs")
    _validate_positive_arithmetic(payload["accepted_arithmetic"])
    _validate_adversarial_evidence(payload["adversarial_evidence"])

    if not _strict_equal(payload["findings"], EXPECTED_FINDINGS):
        raise ValueError("calendar v2 review findings differ")
    gates = payload["required_successor_gates"]
    if (
        not isinstance(gates, Mapping)
        or set(gates) != EXPECTED_GATE_NAMES
        or any(value != "required_unmet" for value in gates.values())
    ):
        raise ValueError("calendar v2 review successor gates differ")
    if not _strict_equal(payload["preserved_authority"], EXPECTED_AUTHORITY):
        raise ValueError("calendar v2 review authority differs")
    return {
        "valid": True,
        "verdict": "calendar_fold_v2_rejected",
        "high_findings": 3,
        "medium_findings": 2,
        "PIT_folds_at_N_182": 0,
        "PIT_minimum_N_for_three": 213,
        "strategic_folds_at_N_182": 2,
        "strategic_minimum_N_for_five": 208,
        "successor_gates_unmet": 8,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_calendar_fold_contract_v2_review(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return validate_calendar_fold_contract_v2_review(payload, repo_root=repo_root)

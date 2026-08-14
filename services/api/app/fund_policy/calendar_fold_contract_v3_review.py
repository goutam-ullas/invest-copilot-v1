"""Fail-closed validator for the additive calendar-fold v3 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import calendar_fold_contract_v3 as candidate


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = (
    REPO_ROOT
    / "docs/fund/stage3-stage4-calendar-fold-contract-v3-independent-review-2026-08-07.json"
)
CANONICAL_SHA256 = "9f591ce8c939d52c7f088140508aa722fc40ee90faf495436ef02c1035a20c05"

EXPECTED_BINDINGS = {
    "calendar_fold_v3_json": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v3-2026-08-07.json",
        "0a7aa597081eba66d48d8baafd66c719cdde33b8b7616c93b7e84c4d5a635fe5",
        "reviewed_v3_candidate_json_unchanged",
    ),
    "calendar_fold_v3_implementation": (
        "services/api/app/fund_policy/calendar_fold_contract_v3.py",
        "c41357c07fff0b20405f60a8f9ea2354a50194c45087ea65c75175c1db213bc5",
        "reviewed_v3_candidate_code_unchanged",
    ),
    "calendar_fold_v3_tests": (
        "services/api/tests/test_calendar_fold_contract_v3.py",
        "fe9f030481dbb8f7f60c219b84927f6ce8e81ec4dedf4bb987811e89c2e696b4",
        "reviewed_v3_candidate_tests_unchanged",
    ),
    "rejected_v2_contract": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v2-2026-08-07.json",
        "94e3d3b002a61bd42a8ed4dd31c65eda02f71ae23454cd8d9f602e850f51e2b0",
        "review_chain_rejected_predecessor",
    ),
    "v2_independent_review": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v2-independent-review-2026-08-07.json",
        "1b025d47aa62f744594a6b1288a011c9eae5a55305a07b57d3c8400306a897e2",
        "review_chain_predecessor_findings_and_positive_arithmetic",
    ),
}

EXPECTED_AUTHORITY = {
    "candidate_v3_mutation_authorized": False,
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

EXPECTED_FINDINGS = [
    {
        "finding_id": "critical_PIT_return_cell_reuse_before_reusable_boundary",
        "severity": "critical",
        "finding": (
            "when_a_prior_PIT_validation_is_not_reusable_the_next_training_origin_stop_"
            "is_capped_at_the_prior_validation_origin_but_its_trailing_H_minus_1_return_"
            "cells_still_overlap_that_validation"
        ),
        "consequence": (
            "the_schedule_consumes_validation_return_cells_before_the_declared_reusable_"
            "boundary_and_breaks_results_blind_validation_reuse"
        ),
        "required_remediation": (
            "cap_training_origins_so_their_return_cell_union_ends_at_or_before_every_"
            "nonreusable_prior_validation_start_and_assert_return_cell_disjointness"
        ),
    },
    {
        "finding_id": "high_top_level_identity_semantic_rebind_weakness",
        "severity": "high",
        "finding": (
            "status_purpose_owner_profile_id_and_as_of_date_can_change_to_contradictory_"
            "values_after_an_intentional_canonical_rehash"
        ),
        "consequence": (
            "the_validator_does_not_independently_preserve_the_candidate_governance_"
            "identity_or_results_blind_purpose"
        ),
        "required_remediation": (
            "exactly_validate_every_top_level_identity_field_and_add_one_after_rehash_"
            "mutation_test_per_field"
        ),
    },
]

EXPECTED_GATES = {
    "PIT_nonreusable_validation_return_cells_are_disjoint_from_later_training",
    "top_level_identity_semantics_survive_intentional_rehash_testing",
    "positive_parameter_N_182_N_208_N_213_arithmetic_preserved",
    "N_208_gap_mapping_remains_explicitly_provisional",
    "new_independent_review_completed",
    "owner_acceptance_recorded_after_clean_review",
}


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
            _strict_equal(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict_equal(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("calendar v3 review binding registry differs")
    root = repo_root.resolve()
    for name, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        binding = bindings[name]
        expected = {
            "path": expected_path,
            "sha256": expected_sha,
            "role": expected_role,
        }
        if not _strict_equal(binding, expected):
            raise ValueError("calendar v3 review binding identity differs")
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
            raise ValueError("calendar v3 review bound file is missing or changed")


def _pit_kwargs() -> dict[str, Any]:
    return {
        "horizon": 12,
        "minimum_mature_labels": 120,
        "validation_origins": 12,
        "step_origins": 12,
        "holdout_quantity": 24,
        "holdout_unit": "forecast_origins",
    }


def _strategic_kwargs() -> dict[str, Any]:
    return {
        "effective_lookback": 84,
        "inner_folds": 2,
        "inner_validation": 12,
        "outer_validation": 12,
        "outer_step": 12,
        "holdout_return_months": 36,
        "inner_label_overlap_purge": 1,
        "inner_publication_gap": 1,
        "outer_label_overlap_purge": 1,
        "outer_publication_gap": 1,
    }


def _validate_arithmetic(arithmetic: Any) -> None:
    expected = {
        "scope": "positive_bound_parameters_only_not_general_design_authority",
        "PIT": {
            "parameters": {
                "H": 12, "R": 120, "P": 0, "G": 0, "V": 12, "S": 12,
                "Q_forecast_origins": 24, "K_required": 3,
            },
            "folds_at_N_182": 0,
            "minimum_N_for_three_folds": 213,
            "N_213_last_development_return_cells": [155, 178],
            "N_213_holdout_return_cells": [178, 213],
            "strict_holdout_return_cell_isolation_at_N_213": True,
        },
        "strategic": {
            "parameters": {
                "L": 84, "K_inner": 2, "V_inner": 12, "P_inner": 1,
                "G_inner": 1, "K_outer": 5, "V_outer": 12, "S_outer": 12,
                "P_outer": 1, "G_outer": 1, "Q_return_months": 36,
            },
            "folds_at_N_182": 2,
            "minimum_N_for_five_folds": 208,
            "N_208_status": "provisional_declared_gap_mapping_not_future_design_authority",
            "N_208_gap_mapping": (
                "one_month_purge_plus_one_month_pre_validation_publication_gap"
            ),
            "N_208_last_development_return_cells": [160, 172],
            "N_208_holdout_return_cells": [172, 208],
            "strict_holdout_return_cell_isolation_at_N_208": True,
        },
        "holdout_units": {
            "twenty_four_forecast_origins_span_return_months_at_H_12": 35,
            "twenty_four_return_months_contain_complete_origins_at_H_12": 13,
            "units_are_interchangeable": False,
        },
    }
    if not _strict_equal(arithmetic, expected):
        raise ValueError("calendar v3 review accepted arithmetic differs")
    pit = _pit_kwargs()
    strategic = _strategic_kwargs()
    if (
        candidate.pit_fold_count(n_returns=182, **pit) != 0
        or candidate.pit_minimum_n(folds=3, **pit) != 213
        or candidate.strategic_fold_count(n_returns=182, **strategic) != 2
        or candidate.strategic_minimum_n(outer_folds=5, **strategic) != 208
    ):
        raise ValueError("calendar v3 review executable arithmetic differs")


def _validate_accepted_controls(controls: Any) -> None:
    expected = {
        "zero_holdouts_reserve_zero_origins_and_zero_return_cells": True,
        "positive_holdout_units_remain_distinct": True,
        "every_successfully_emitted_boundary_is_within_zero_to_N": True,
        "oversized_holdouts_and_pre_holdout_seals_fail_closed": True,
        "development_and_holdout_return_cells_are_disjoint": True,
        "inner_schedules_are_recomputed_for_every_outer_fold": True,
        "champion_freeze_precedes_first_holdout_return_cell": True,
        "partial_blocks_are_not_used": True,
        "positive_post_validation_embargo_moves_the_declared_reusable_boundary": True,
    }
    if not _strict_equal(controls, expected):
        raise ValueError("calendar v3 review accepted controls differ")
    zero = candidate.holdout_layout(
        n_returns=182, horizon=12, quantity=0, unit="forecast_origins"
    )
    origins = candidate.holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="forecast_origins"
    )
    months = candidate.holdout_layout(
        n_returns=182, horizon=12, quantity=24, unit="return_months"
    )
    strategic = candidate.strategic_schedule(
        n_returns=208, outer_folds=5, **_strategic_kwargs()
    )
    if (
        zero["origin_interval"] != [171, 171]
        or zero["return_cell_interval"] != [182, 182]
        or origins["return_cell_count"] != 35
        or months["origin_count"] != 13
        or len(strategic["folds"]) != 5
        or any(
            len(fold["inner_schedule_recomputed_for_this_outer_fold"]) != 2
            for fold in strategic["folds"]
        )
        or strategic["folds"][-1]["outer_validation_return_interval"] != [160, 172]
        or strategic["holdout_return_cell_interval"] != [172, 208]
        or strategic["champion_freeze_boundary"] != 172
    ):
        raise ValueError("calendar v3 review accepted control evidence differs")


def _validate_adversarial_evidence(evidence: Any) -> None:
    expected = {
        "PIT_return_cell_reuse": {
            "inputs": {
                "N": 213, "H": 12, "R": 120, "V": 12, "S": 12,
                "Q_forecast_origins": 24, "post_validation_embargo": 0,
            },
            "prior_fold": 1,
            "next_fold": 2,
            "prior_validation_return_cells": [131, 154],
            "prior_validation_reusable_at_boundary": 154,
            "next_validation_origin_start": 143,
            "next_training_return_cells": [0, 142],
            "unauthorized_overlap_return_cells": [131, 142],
            "unauthorized_overlap_count": 11,
            "required_training_origin_stop_maximum": 120,
            "required_behavior": (
                "while_prior_validation_is_not_reusable_training_return_cells_must_end_"
                "at_or_before_prior_validation_return_cell_start"
            ),
        },
        "identity_semantic_rebind": {
            "attack_method": (
                "mutate_one_top_level_identity_field_recompute_candidate_canonical_hash_"
                "then_invoke_v3_validator_in_memory"
            ),
            "mutations_accepted_by_v3_validator": [
                "status_claims_authoritative_empirical_acceptance",
                "purpose_claims_live_trading_and_holdout_access",
                "owner_profile_id_changes_owner",
                "as_of_date_changes_review_date",
            ],
            "accepted_mutation_count": 4,
            "required_behavior": "reject_each_identity_mutation_even_after_intentional_rehash",
        },
    }
    if not _strict_equal(evidence, expected):
        raise ValueError("calendar v3 review adversarial evidence differs")
    schedule = candidate.pit_schedule(
        n_returns=213, requested_folds=3, **_pit_kwargs()
    )
    prior, following = schedule["folds"][:2]
    overlap_start = max(
        prior["validation_return_cell_union"][0],
        following["training_return_cell_interval"][0],
    )
    overlap_end = min(
        prior["validation_return_cell_union"][1],
        following["training_return_cell_interval"][1],
    )
    if (
        prior["validation_return_cell_union"] != [131, 154]
        or prior["validation_reusable_at_boundary"] != 154
        or following["validation_origin_interval"][0] != 143
        or following["training_return_cell_interval"] != [0, 142]
        or [overlap_start, overlap_end] != [131, 142]
        or overlap_end - overlap_start != 11
        or following["validation_origin_interval"][0]
        >= prior["validation_reusable_at_boundary"]
    ):
        raise ValueError("calendar v3 review PIT reuse defect no longer reproduces")


def validate_calendar_fold_contract_v3_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer",
        "status", "purpose", "additive_review_only", "bindings", "review_boundary",
        "verdict", "accepted_arithmetic", "accepted_controls", "adversarial_evidence",
        "findings", "required_successor_gates", "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("calendar v3 review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("calendar v3 review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage3_stage4_calendar_fold_contract_v3_independent_review",
        "as_of_date": "2026-08-07",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "reviewer": "independent_codex_calendar_fold_v3_reviewer",
        "status": (
            "independent_review_complete_v3_rejected_as_authoritative_date_only_foundation"
        ),
        "purpose": (
            "record_an_additive_results_blind_adversarial_review_of_calendar_fold_v3_"
            "without_altering_the_candidate_or_authorizing_data_access"
        ),
        "additive_review_only": True,
    }
    if not _strict_equal({key: payload[key] for key in identity}, identity):
        raise ValueError("calendar v3 review identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    expected_boundary = {
        "source_scope": (
            "bound_json_code_tests_reviews_and_synthetic_nonnegative_integer_indices_only"
        ),
        "observation_values_accessed": False,
        "return_values_computed": False,
        "account_or_holdings_values_accessed": False,
        "database_rows_accessed": False,
        "provider_endpoints_accessed": False,
        "quarantined_results_accessed": False,
        "calibration_or_empirical_backtest_run": False,
        "candidate_v3_files_edited": False,
        "synthetic_integer_boundary_attacks_performed": True,
        "intentional_in_memory_semantic_rebind_attacks_performed": True,
    }
    if not _strict_equal(payload["review_boundary"], expected_boundary):
        raise ValueError("calendar v3 review no-data boundary differs")
    expected_verdict = {
        "calendar_fold_v3_accepted_as_authoritative_date_only_foundation": False,
        "calendar_fold_v3_positive_parameter_arithmetic_accepted": True,
        "calendar_fold_v3_passed_controls_accepted": True,
        "calendar_fold_v3_may_remain_as_rejected_results_blind_candidate": True,
        "PIT_v4_rejection_preserved": True,
        "strategic_v2_rejection_preserved": True,
        "outcome_or_source_value_access_accepted": False,
        "required_disposition": (
            "replace_with_a_fail_closed_successor_that_enforces_return_cell_reuse_and_"
            "exact_identity_semantics_then_obtain_new_independent_review"
        ),
    }
    if not _strict_equal(payload["verdict"], expected_verdict):
        raise ValueError("calendar v3 review rejection verdict differs")
    _validate_arithmetic(payload["accepted_arithmetic"])
    _validate_accepted_controls(payload["accepted_controls"])
    _validate_adversarial_evidence(payload["adversarial_evidence"])
    if not _strict_equal(payload["findings"], EXPECTED_FINDINGS):
        raise ValueError("calendar v3 review findings differ")
    gates = payload["required_successor_gates"]
    if (
        not isinstance(gates, Mapping)
        or set(gates) != EXPECTED_GATES
        or any(value != "required_unmet" for value in gates.values())
    ):
        raise ValueError("calendar v3 review successor gates differ")
    if not _strict_equal(payload["preserved_authority"], EXPECTED_AUTHORITY):
        raise ValueError("calendar v3 review authority differs")
    return {
        "valid": True,
        "verdict": "calendar_fold_v3_rejected",
        "critical_findings": 1,
        "high_findings": 1,
        "PIT_folds_at_N_182": 0,
        "PIT_minimum_N_for_three": 213,
        "strategic_folds_at_N_182": 2,
        "strategic_minimum_N_for_five_provisional": 208,
        "successor_gates_unmet": 6,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_calendar_fold_contract_v3_review(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_calendar_fold_contract_v3_review(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

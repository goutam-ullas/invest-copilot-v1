"""Strict validator for the additive calendar-fold v4 acceptance."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy import calendar_fold_contract_v4 as candidate


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "0724a06c5675905f41f032187140fa7562c1829e61953da9b34ae8fcacebf8da"

EXPECTED_BINDINGS = {
    "calendar_fold_v4_json": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json",
        "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b",
        "accepted_authoritative_date_only_candidate_json_exact_bytes",
    ),
    "calendar_fold_v4_implementation": (
        "services/api/app/fund_policy/calendar_fold_contract_v4.py",
        "67e061e158fd6241da955119cf166fb3745007c5e8b5c7e650c23b46d9c56a8a",
        "accepted_authoritative_date_only_candidate_code_exact_bytes",
    ),
    "calendar_fold_v4_tests": (
        "services/api/tests/test_calendar_fold_contract_v4.py",
        "a04b1e53d893673d45ad1936b1d77728ab163a1c6b83b939a46672642a30b568",
        "accepted_authoritative_date_only_candidate_tests_exact_bytes",
    ),
    "rejected_v3_contract": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v3-2026-08-07.json",
        "0a7aa597081eba66d48d8baafd66c719cdde33b8b7616c93b7e84c4d5a635fe5",
        "upstream_rejected_predecessor_exact_bytes",
    ),
    "v3_independent_review": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v3-independent-review-2026-08-07.json",
        "ae3d2fa73cd87caa4a123f249dcd80e23c889c1606ecef262d9d8849540364c9",
        "upstream_remediation_and_arithmetic_authority_exact_bytes",
    ),
}

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_stage4_calendar_fold_contract_v4_independent_review",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_calendar_fold_v4_reviewer",
    "status": "independent_review_complete_v4_accepted_as_authoritative_date_only_fold_foundation",
    "purpose": "record_additive_results_blind_acceptance_of_calendar_fold_v4_only_as_the_authoritative_date_only_fold_foundation",
    "additive_review_only": True,
}

EXPECTED_BOUNDARY = {
    "source_scope": "bound_json_code_tests_upstream_and_synthetic_nonnegative_integer_indices_only",
    "observation_values_accessed": False,
    "return_values_computed": False,
    "account_or_holdings_values_accessed": False,
    "database_rows_accessed": False,
    "provider_endpoints_accessed": False,
    "quarantined_results_accessed": False,
    "calibration_or_empirical_backtest_run": False,
    "candidate_v4_files_edited": False,
    "synthetic_integer_boundary_attacks_performed": True,
    "intentional_in_memory_semantic_rebind_attacks_performed": True,
}

EXPECTED_VERDICT = {
    "calendar_fold_v4_accepted_as_authoritative_date_only_fold_foundation": True,
    "date_only_eligibility_proven": False,
    "accepted_as_empirical_preregistration": False,
    "outcome_or_source_value_access_accepted": False,
    "model_or_factor_admission_accepted": False,
    "allocation_or_capital_deployment_accepted": False,
    "orders_or_trades_accepted": False,
    "N_208_strategic_arithmetic_status": "provisional_declared_gap_mapping_not_future_design_authority",
    "disposition": "accept_exact_bound_v4_package_only_for_date_only_fold_generation_and_feasibility_arithmetic",
}

EXPECTED_ARITHMETIC = {
    "scope": "bound_positive_parameters_only_not_empirical_eligibility_or_future_design_authority",
    "N_182": {"strategic_complete_outer_folds": 2, "PIT_complete_outer_folds": 0},
    "N_208": {
        "strategic_complete_outer_folds": 5,
        "status": "provisional_declared_gap_mapping_not_future_design_authority",
        "gap_mapping": "one_month_purge_plus_one_month_pre_validation_publication_gap",
        "last_development_return_cells": [160, 172],
        "holdout_return_cells": [172, 208],
    },
    "N_213": {
        "PIT_complete_outer_folds": 3,
        "last_development_return_cells": [155, 178],
        "holdout_return_cells": [178, 213],
    },
}

EXPECTED_CONTROLS = {
    "PIT_later_training_is_disjoint_from_every_prior_nonreusable_validation_return_cell_interval": True,
    "strategic_outer_training_is_disjoint_from_every_prior_nonreusable_validation_return_cell_interval": True,
    "strategic_inner_estimation_is_disjoint_from_every_prior_nonreusable_validation_return_cell_interval": True,
    "post_validation_embargo_boundaries_are_effective": True,
    "development_and_holdout_return_cells_are_disjoint": True,
    "zero_holdouts_reserve_zero_origins_and_zero_return_cells": True,
    "oversized_holdouts_and_pre_holdout_seals_fail_closed": True,
    "all_generated_boundaries_remain_within_zero_to_N": True,
    "inner_schedules_are_recomputed_for_every_outer_fold": True,
    "champion_freeze_precedes_first_holdout_return_cell": True,
    "holdout_units_are_not_interchangeable": True,
    "partial_blocks_are_not_used": True,
    "semantic_identity_and_authority_survive_intentional_canonical_rebinding": True,
}

EXPECTED_EVIDENCE = {
    "repository_v4_tests_passed": 1193,
    "bounded_exhaustive_PIT_cases": 1238544,
    "bounded_exhaustive_PIT_valid_schedules": 428601,
    "bounded_exhaustive_strategic_cases": 678240,
    "bounded_exhaustive_strategic_valid_schedules": 99040,
    "additional_randomized_cases": 360000,
    "semantic_rebind_mutations_rejected": 53,
    "counterexamples_found": 0,
}

EXPECTED_SCOPE = {
    "authoritative_date_only_fold_generation": True,
    "authoritative_bound_feasibility_arithmetic": True,
    "actual_date_eligibility": False,
    "empirical_preregistration": False,
    "outcome_access": False,
    "model_or_factor_admission": False,
    "calibration": False,
    "winner_selection": False,
    "allocation": False,
    "capital_deployment": False,
    "orders": False,
    "trades": False,
}

EXPECTED_CLOSURE = {
    "reviewed_v4_json_bound_by_exact_sha256": True,
    "reviewed_v4_implementation_bound_by_exact_sha256": True,
    "reviewed_v4_tests_bound_by_exact_sha256": True,
    "upstream_contract_and_review_bound_by_exact_sha256": True,
    "review_record_canonical_hash_required": True,
    "binding_paths_must_be_relative_regular_nonsymlink_files_beneath_repository_root": True,
    "any_bound_byte_change_invalidates_acceptance": True,
}

EXPECTED_AUTHORITY = {
    "candidate_v4_mutation_authorized": False,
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
        raise ValueError("calendar v4 review binding registry differs")
    root = repo_root.resolve()
    for name, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        expected = {"path": expected_path, "sha256": expected_sha, "role": expected_role}
        if not _strict_equal(bindings[name], expected):
            raise ValueError("calendar v4 review binding identity differs")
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
            raise ValueError("calendar v4 review bound file is missing or changed")


def _pit_kwargs() -> dict[str, Any]:
    return {
        "horizon": 12,
        "minimum_mature_labels": 120,
        "validation_origins": 12,
        "step_origins": 12,
        "holdout_quantity": 24,
        "holdout_unit": "forecast_origins",
        "label_overlap_purge": 0,
        "publication_gap": 0,
        "pre_holdout_seal": 0,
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
        "pre_holdout_seal": 0,
    }


def _validate_executable_evidence() -> None:
    pit = _pit_kwargs()
    strategic = _strategic_kwargs()
    if (
        candidate.pit_fold_count(n_returns=182, **pit) != 0
        or candidate.pit_minimum_n(folds=3, **pit) != 213
        or candidate.strategic_fold_count(n_returns=182, **strategic) != 2
        or candidate.strategic_minimum_n(outer_folds=5, **strategic) != 208
    ):
        raise ValueError("calendar v4 review executable arithmetic differs")
    pit_schedule = candidate.pit_schedule(
        n_returns=213, requested_folds=3, post_validation_embargo=12, **pit
    )
    strategic_schedule = candidate.strategic_schedule(
        n_returns=208,
        outer_folds=5,
        inner_post_validation_embargo=1,
        outer_post_validation_embargo=1,
        **strategic,
    )
    candidate.assert_pit_nonreusable_validation_disjoint(pit_schedule)
    candidate.assert_strategic_nonreusable_validation_disjoint(strategic_schedule)
    if (
        pit_schedule["folds"][-1]["validation_return_cell_union"] != [155, 178]
        or pit_schedule["holdout"]["return_cell_interval"] != [178, 213]
        or strategic_schedule["folds"][-1]["outer_validation_return_interval"] != [160, 172]
        or strategic_schedule["holdout_return_cell_interval"] != [172, 208]
    ):
        raise ValueError("calendar v4 review schedule evidence differs")


def validate_calendar_fold_contract_v4_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "as_of_date", "owner_profile_id", "reviewer",
        "status", "purpose", "additive_review_only", "bindings", "review_boundary",
        "severity_counts", "findings", "verdict", "accepted_arithmetic",
        "accepted_controls", "adversarial_evidence", "acceptance_scope",
        "byte_closure", "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("calendar v4 review fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("calendar v4 review differs from canonical content")
    if not _strict_equal({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY):
        raise ValueError("calendar v4 review identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    checks = (
        ("review_boundary", EXPECTED_BOUNDARY, "no-access boundary"),
        ("severity_counts", {"P0": 0, "P1": 0, "P2": 0, "P3": 0}, "severity counts"),
        ("findings", [], "findings"),
        ("verdict", EXPECTED_VERDICT, "verdict"),
        ("accepted_arithmetic", EXPECTED_ARITHMETIC, "accepted arithmetic"),
        ("accepted_controls", EXPECTED_CONTROLS, "accepted controls"),
        ("adversarial_evidence", EXPECTED_EVIDENCE, "adversarial evidence"),
        ("acceptance_scope", EXPECTED_SCOPE, "acceptance scope"),
        ("byte_closure", EXPECTED_CLOSURE, "byte closure"),
        ("preserved_authority", EXPECTED_AUTHORITY, "authority"),
    )
    for field, expected, message in checks:
        if not _strict_equal(payload[field], expected):
            raise ValueError(f"calendar v4 review {message} differs")
    if candidate.load_and_validate_calendar_fold_contract_v4(repo_root=repo_root)["valid"] is not True:
        raise ValueError("calendar v4 review candidate validation differs")
    _validate_executable_evidence()
    return {
        "valid": True,
        "verdict": "calendar_fold_v4_accepted_as_authoritative_date_only_foundation",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 0,
        "P3_findings": 0,
        "PIT_folds_at_N_182": 0,
        "PIT_minimum_N_for_three": 213,
        "strategic_folds_at_N_182": 2,
        "strategic_minimum_N_for_five_provisional": 208,
        "date_only_eligibility_proven": False,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_calendar_fold_contract_v4_review(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_calendar_fold_contract_v4_review(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

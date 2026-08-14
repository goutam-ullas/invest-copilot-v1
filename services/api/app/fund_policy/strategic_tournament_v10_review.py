"""Strict validator for the independent strategic tournament v10 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v10-independent-review-2026-08-08.json"
CANONICAL_SHA256 = "be828322ec0885c3dd24c62f43b26a4fbd9843ed01c059a412355d6fd2efe5d6"
EXPECTED_BINDINGS = {
    "v10_preregistration": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v10-2026-08-08.json",
        "882e55901d5e2d065737943d06c57c58fde6f73c7a18ff6e71f9c065f309342c",
        "reviewed_exact_bytes",
    ),
    "v10_validator": (
        "services/api/app/fund_policy/strategic_tournament_v10.py",
        "821f2f3d626c8a31cde9eb66e163ba295d825b22723525cb28de9e8f05cf20fe",
        "reviewed_exact_bytes",
    ),
    "v10_kernel": (
        "services/api/app/fund_policy/strategic_tournament_kernel_v10.py",
        "2513f1d8e4747963dc737289414d5a1b105ae86a18e68dc89dd1d3b375681f54",
        "reviewed_exact_bytes",
    ),
    "v10_validator_tests": (
        "services/api/tests/test_strategic_tournament_v10.py",
        "6f6a0b021035755e3d1c281e12a0390a9b0bca060959d9d1b256fe513d8caa25",
        "reviewed_exact_bytes",
    ),
    "v10_kernel_tests": (
        "services/api/tests/test_strategic_tournament_kernel_v10.py",
        "256c01d0f8f38a6eb222e75d12690fb77111de02cb66b1a5e07f05e919e71640",
        "reviewed_exact_bytes",
    ),
}
EXPECTED_AUTHORITY = {
    "synthetic_non_empirical_testing_only": True,
    "source_or_outcome_value_access_authorized": False,
    "complete_tournament_power_simulation_authorized": False,
    "calibration_or_backtest_authorized": False,
    "development_tournament_authorized": False,
    "real_holdout_access_authorized": False,
    "family_hyperparameter_or_winner_selection_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


class StrategicTournamentV10ReviewError(ValueError):
    """Raised when the v10 review or one of its exact bindings differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV10ReviewError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_canonical(repo_root: Path) -> dict[str, Any]:
    path = repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)
    _require(path.is_file() and not path.is_symlink(), "canonical v10 review missing or unsafe")
    _require(_sha256(path) == CANONICAL_SHA256, "canonical v10 review byte hash mismatch")
    payload = json.loads(path.read_text(encoding="ascii"))
    _require(isinstance(payload, dict), "canonical v10 review must be an object")
    return payload


def _validate_bindings(payload: Mapping[str, Any], repo_root: Path) -> None:
    bindings = payload.get("bindings")
    _require(isinstance(bindings, Mapping) and set(bindings) == set(EXPECTED_BINDINGS), "bindings differ")
    root = repo_root.resolve()
    for binding_id, (relative, digest, role) in EXPECTED_BINDINGS.items():
        _require(
            bindings[binding_id] == {"path": relative, "sha256": digest, "role": role},
            f"binding differs: {binding_id}",
        )
        target = (repo_root / relative).resolve()
        _require(
            target.is_relative_to(root) and target.is_file() and not target.is_symlink(),
            f"binding unsafe: {binding_id}",
        )
        _require(_sha256(target) == digest, f"bound bytes drifted: {binding_id}")


def validate_strategic_tournament_v10_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    require_exact_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical = _load_canonical(repo_root)
    if require_exact_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_allocation_tournament_prereg_v10_independent_review",
        "review_version": "strategic-allocation-tournament-v10-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_v10_exact_package_accepted_as_synthetic_executor_foundation_only",
        "additive_review_only": True,
    }
    _require(all(payload.get(key) == value for key, value in identity.items()), "review identity differs")
    findings = payload.get("findings")
    expected_ids = [
        "F01_non_regular_FIFO_can_block_before_descriptor_type_validation",
        "F02_exported_strict_parser_allows_exponent_overflow_before_later_guards",
        "F03_runtime_practicality_remains_an_unresolved_capacity_gate",
    ]
    _require(isinstance(findings, Mapping) and list(findings) == expected_ids, "finding registry differs")
    _require([item["severity"] for item in findings.values()] == ["P2", "P3", "P2"], "finding severities differ")
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 0, "P2": 2, "P3": 1}, "severity counts differ")
    fifo = findings[expected_ids[0]]
    _require(fifo["reader_returned_within_bound"] is False, "FIFO observation differs")
    overflow = findings[expected_ids[1]]
    _require(overflow["direct_parser_result"] == "positive_infinity", "overflow parser result differs")
    runtime = findings[expected_ids[2]]
    _require(runtime["end_to_end_capacity_memory_parallel_equivalence_and_failure_recovery_evidence_complete"] is False, "runtime gate opened")
    _require(runtime["package_practicality_or_extrapolation_claimed"] is False, "runtime claim differs")
    verified = payload.get("verified_components")
    for key in (
        "exact_raw_file_hash_checked_before_parse",
        "canonical_exact_byte_equality_checked",
        "whitespace_key_order_and_numeric_representation_drift_rejected",
        "duplicate_object_keys_rejected_at_top_nested_array_and_escaped_equivalent_depths",
        "descriptor_read_remains_anchored_across_atomic_path_replacement",
        "final_component_symlink_and_symlink_race_rejected",
        "directory_rejected_as_non_regular",
        "executor_invokes_shared_full_file_validator_before_schedule_or_target_use",
        "all_outer_and_final_fold_v4_boundaries_independently_checked",
        "arbitrary_caller_schedule_argument_absent",
        "only_N172_schedule_admitted",
        "N148_fails_before_artifact_and_target_use",
        "v9_schedule_and_complete_digest_schema_preserved",
        "v9_projection_numerics_and_truthful_cache_certificate_preserved",
        "v9_float_canonicalization_preserved",
        "v9_complete_digest_economic_identity_and_failure_status_preserved",
        "v9_cached_uncached_full_and_serial_compact_digest_equivalence_preserved",
        "v9_failed_candidate_status_and_non_fail_fast_batch_containment_preserved",
        "zero_operational_authority_surface_preserved",
    ):
        _require(verified[key] is True, f"verified component differs: {key}")
    calendar = payload.get("calendar_blocker")
    _require(calendar == {
        "exact_eligible_return_months": 148,
        "available_outer_folds": 3,
        "required_outer_folds": 5,
        "minimum_registered_N": 172,
        "minimum_additional_eligible_months": 24,
        "current_execution_authorized": False,
        "required_resolution": "extend_governed_history_or_preregister_and_power_test_a_results_blind_lower_data_design",
    }, "calendar blocker differs")
    verdict = payload.get("verdict")
    _require(verdict["v10_exact_package_accepted_as_synthetic_executor_foundation"] is True, "v10 foundation rejected")
    _require(verdict["v10_ready_for_inference_power_or_calibration"] is False, "inference or calibration opened")
    _require(verdict["exact_byte_schedule_authentication_accepted"] is True, "schedule authentication rejected")
    _require(verdict["v9_schedule_N_numerics_digest_cache_failure_and_batch_preservation_accepted"] is True, "v9 preservation rejected")
    _require(verdict["non_regular_file_availability_hardening_required"] is True, "FIFO hardening omitted")
    _require(verdict["calendar_applicability"] == "N148_rejected_separate_blocker", "calendar blocker opened")
    _require(verdict["acceptance_rule_applied"] == "no_P0_or_P1_accepts_synthetic_executor_foundation_only", "acceptance rule differs")
    _require(verdict["operational_or_capital_authority_granted"] is False, "operational authority granted")
    _require(payload.get("preserved_authority") == EXPECTED_AUTHORITY, "preserved authority differs")
    boundary = payload.get("review_boundary")
    for key in (
        "outcome_values_accessed", "price_NAV_FX_or_real_return_values_accessed",
        "account_or_holdings_values_accessed", "database_rows_accessed",
        "provider_endpoints_accessed", "quarantined_results_accessed",
        "real_calibration_or_backtest_run", "development_tournament_run",
        "real_holdout_opened", "reviewed_v10_files_edited",
    ):
        _require(boundary[key] is False, f"review boundary opened: {key}")
    if verify_bound_files:
        _validate_bindings(payload, repo_root)
    return dict(payload)


def load_and_validate_strategic_tournament_v10_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    payload = _load_canonical(repo_root)
    validate_strategic_tournament_v10_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "strategic_tournament_v10_exact_package_accepted_for_synthetic_foundation_only",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 2,
        "P3_findings": 1,
        "exact_schedule_authentication_accepted": True,
        "exact_eligible_months": 148,
        "calendar_blocked": True,
        "runtime_practicality_blocked": True,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_SHA256", "DEFAULT_PATH", "EXPECTED_AUTHORITY", "EXPECTED_BINDINGS",
    "REPO_ROOT", "StrategicTournamentV10ReviewError",
    "load_and_validate_strategic_tournament_v10_review",
    "validate_strategic_tournament_v10_review",
]

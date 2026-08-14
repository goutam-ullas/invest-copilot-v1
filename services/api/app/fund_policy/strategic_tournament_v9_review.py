"""Strict validator for the independent strategic tournament v9 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v9-independent-review-2026-08-08.json"
CANONICAL_SHA256 = "ade18277bea9aef05d957318c4ac257c035f450441033b5537c59bdec5b9dc68"
EXPECTED_BINDINGS = {
    "v9_preregistration": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v9-2026-08-08.json",
        "172c55cd29bb004f49da376702d5d065555e156d79452b3a556df05944b9ec3a",
        "reviewed_exact_bytes",
    ),
    "v9_validator": (
        "services/api/app/fund_policy/strategic_tournament_v9.py",
        "9ffec2f44c17713d41416f5d38da3e0f6a24d2a9c0be94b4e116a992c07f5a36",
        "reviewed_exact_bytes",
    ),
    "v9_kernel": (
        "services/api/app/fund_policy/strategic_tournament_kernel_v9.py",
        "41fac67de038a3608c7c8468583454e65e105f393f43f681d5f97852b977e923",
        "reviewed_exact_bytes",
    ),
    "v9_validator_tests": (
        "services/api/tests/test_strategic_tournament_v9.py",
        "68fe808159ef20898e949c12b549c2921550d7160a7a2c935d05681874d58fc0",
        "reviewed_exact_bytes",
    ),
    "v9_kernel_tests": (
        "services/api/tests/test_strategic_tournament_kernel_v9.py",
        "b8ed7dc6477689697f8ee117b8048313a7464fabd932c0df2a8dd93dad323636",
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


class StrategicTournamentV9ReviewError(ValueError):
    """Raised when the v9 review or one of its exact bindings differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV9ReviewError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_canonical(repo_root: Path) -> dict[str, Any]:
    path = repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)
    _require(path.is_file() and not path.is_symlink(), "canonical v9 review missing or unsafe")
    _require(_sha256(path) == CANONICAL_SHA256, "canonical v9 review byte hash mismatch")
    payload = json.loads(path.read_text(encoding="ascii"))
    _require(isinstance(payload, dict), "canonical v9 review must be an object")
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


def validate_strategic_tournament_v9_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    require_exact_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical = _load_canonical(repo_root)
    if require_exact_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_allocation_tournament_prereg_v9_independent_review",
        "review_version": "strategic-allocation-tournament-v9-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_v9_exact_package_rejected_for_synthetic_executor_foundation",
        "additive_review_only": True,
    }
    _require(all(payload.get(key) == value for key, value in identity.items()), "review identity differs")
    findings = payload.get("findings")
    expected_ids = [
        "F01_schedule_loader_authenticates_post_parse_value_not_exact_bytes_or_unique_object_keys",
        "F02_runtime_practicality_remains_an_unresolved_capacity_gate",
    ]
    _require(isinstance(findings, Mapping) and list(findings) == expected_ids, "finding registry differs")
    _require([item["severity"] for item in findings.values()] == ["P1", "P2"], "finding severities differ")
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 1, "P2": 1, "P3": 0}, "severity counts differ")
    parser_finding = findings[expected_ids[0]]
    for key in (
        "trailing_whitespace_changed_full_file_sha256",
        "trailing_whitespace_artifact_accepted_by_runtime_loader",
        "duplicate_registry_key_changed_full_file_sha256",
        "duplicate_registry_key_artifact_accepted_by_runtime_loader",
    ):
        _require(parser_finding[key] is True, f"parser attack evidence differs: {key}")
    _require(
        parser_finding["accepted_schedule_sha256"]
        == "399b7da595612b0a5511fdb7effd8079dcf44c8a7194107049ad2b7b3a25b4cb",
        "accepted attacked schedule digest differs",
    )
    verified = payload.get("verified_components")
    for key in (
        "strict_independent_parser_reports_no_duplicate_keys_in_canonical_artifact",
        "all_outer_fold_v4_boundaries_independently_checked",
        "all_final_fold_v4_boundaries_independently_checked",
        "runtime_schedule_generation_callable_absent",
        "arbitrary_caller_schedule_argument_absent",
        "only_N172_schedule_admitted",
        "N148_fails_before_target_estimation",
        "v6_projection_counterexample_remains_remediated",
        "projection_cache_weights_equal",
        "projection_cache_original_certificate_preserved",
        "projection_cache_provenance_changes_computed_to_cache_hit",
        "integer_and_float_encoding_distinct",
        "positive_and_negative_zero_encoding_distinct",
        "nonfinite_float_encodings_explicit_and_distinct",
        "complete_digest_economic_identity_and_failure_status_mutations_change_digest",
        "cached_uncached_full_and_serial_compact_complete_digest_equal_for_tested_input",
        "failed_nonselected_candidate_status_preserved",
        "non_fail_fast_batch_records_failure_and_continues",
    ):
        _require(verified[key] is True, f"verified component differs: {key}")
    runtime = findings[expected_ids[1]]
    _require(runtime["severity"] == "P2", "runtime severity differs")
    _require(runtime["end_to_end_capacity_memory_parallel_equivalence_and_failure_recovery_evidence_complete"] is False, "runtime gate opened")
    _require(runtime["package_practicality_or_extrapolation_claimed"] is False, "runtime claim differs")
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
    _require(verdict["v9_exact_package_accepted_as_synthetic_executor_foundation"] is False, "v9 foundation accepted")
    _require(verdict["v9_ready_for_inference_power_or_calibration"] is False, "inference or calibration opened")
    _require(verdict["exact_fold_v4_schedule_content_accepted"] is True, "schedule content result differs")
    _require(verdict["immutable_schedule_JSON_authentication_accepted"] is False, "schedule authentication accepted")
    _require(verdict["v8_economic_digest_numerics_cache_and_failure_preservation_accepted"] is True, "v8 preservation result differs")
    _require(verdict["current_N148_applicability"] == "rejected", "N148 applicability accepted")
    _require(verdict["acceptance_rule_applied"] == "one_material_P1_requires_rejection", "acceptance rule differs")
    _require(payload.get("preserved_authority") == EXPECTED_AUTHORITY, "preserved authority differs")
    boundary = payload.get("review_boundary")
    for key in (
        "outcome_values_accessed", "price_NAV_FX_or_real_return_values_accessed",
        "account_or_holdings_values_accessed", "database_rows_accessed",
        "provider_endpoints_accessed", "quarantined_results_accessed",
        "real_calibration_or_backtest_run", "development_tournament_run",
        "real_holdout_opened", "reviewed_v9_files_edited",
    ):
        _require(boundary[key] is False, f"review boundary opened: {key}")
    if verify_bound_files:
        _validate_bindings(payload, repo_root)
    return dict(payload)


def load_and_validate_strategic_tournament_v9_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    payload = _load_canonical(repo_root)
    validate_strategic_tournament_v9_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "strategic_tournament_v9_exact_package_rejected",
        "P0_findings": 0,
        "P1_findings": 1,
        "P2_findings": 1,
        "exact_schedule_content_accepted": True,
        "immutable_schedule_authentication_accepted": False,
        "exact_eligible_months": 148,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_SHA256", "DEFAULT_PATH", "EXPECTED_AUTHORITY", "EXPECTED_BINDINGS",
    "REPO_ROOT", "StrategicTournamentV9ReviewError",
    "load_and_validate_strategic_tournament_v9_review",
    "validate_strategic_tournament_v9_review",
]

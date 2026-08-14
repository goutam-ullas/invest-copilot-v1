"""Strict validator for the independent strategic tournament v11 low-data review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-independent-review-2026-08-08.json"
CANONICAL_SHA256 = "0cea759d86e920c52fd226901ed97b4b567c3356de8bef329e24129b0ee18694"
EXPECTED_BINDINGS = {
    "v11_preregistration": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v11-low-data-2026-08-08.json",
        "007d080b662b3e29edad05b39bd3ea82ec111f5cb18aa8f36b520bea6f8ef2dc",
        "reviewed_exact_bytes",
    ),
    "v11_validator": (
        "services/api/app/fund_policy/strategic_tournament_v11_low_data.py",
        "0278d7f51a11c612077d90259a274ee6bbd7c44ee89c8c8e6bd908e0e375b146",
        "reviewed_exact_bytes",
    ),
    "v11_kernel": (
        "services/api/app/fund_policy/strategic_tournament_kernel_v11_low_data.py",
        "55e1b653aef5623f095e078f8298f7a788682013b2636520bb854afb0df0791b",
        "reviewed_exact_bytes",
    ),
    "v11_validator_tests": (
        "services/api/tests/test_strategic_tournament_v11_low_data.py",
        "c2627b6d09067cd57edc3a3d6ca7e3022e319c2fc4d628e47e9ed3413cc60a4a",
        "reviewed_exact_bytes",
    ),
    "v11_kernel_tests": (
        "services/api/tests/test_strategic_tournament_kernel_v11_low_data.py",
        "262ce9e47444d23ff7ed596681702d96265df2cb6cc03b35fe3ea210a951766f",
        "reviewed_exact_bytes",
    ),
}
EXPECTED_AUTHORITY = {
    "synthetic_integrity_testing_only": True,
    "synthetic_power_or_calibration_authorized": False,
    "real_source_or_outcome_access_authorized": False,
    "development_tournament_authorized": False,
    "real_holdout_access_authorized": False,
    "inference_authorized": False,
    "family_or_configuration_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}


class StrategicTournamentV11LowDataReviewError(ValueError):
    """Raised when the v11 low-data review or an exact binding differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV11LowDataReviewError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_canonical(repo_root: Path) -> dict[str, Any]:
    path = repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)
    _require(path.is_file() and not path.is_symlink(), "canonical v11 low-data review missing or unsafe")
    _require(_sha256(path) == CANONICAL_SHA256, "canonical v11 low-data review byte hash mismatch")
    payload = json.loads(path.read_text(encoding="ascii"))
    _require(isinstance(payload, dict), "canonical v11 low-data review must be an object")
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


def validate_strategic_tournament_v11_low_data_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    require_exact_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical = _load_canonical(repo_root)
    if require_exact_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_allocation_tournament_prereg_v11_low_data_independent_review",
        "review_version": "strategic-allocation-tournament-v11-low-data-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_v11_exact_package_accepted_as_lower_data_synthetic_research_executor_only",
        "additive_review_only": True,
    }
    _require(all(payload.get(key) == value for key, value in identity.items()), "review identity differs")
    findings = payload.get("findings")
    expected_ids = [
        "F01_fresh_power_gate_is_a_threshold_envelope_not_yet_an_executable_preregistration",
        "F02_heightened_stability_gate_thresholds_lack_executable_measurement_definitions",
        "F03_fresh_power_runtime_capacity_remains_unproven",
    ]
    _require(isinstance(findings, Mapping) and list(findings) == expected_ids, "finding registry differs")
    _require(all(item["severity"] == "P2" for item in findings.values()), "finding severities differ")
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 0, "P2": 3, "P3": 0}, "severity counts differ")
    power = findings[expected_ids[0]]
    _require(power["present_and_closed"] is True, "power gate opened")
    _require("exact_null_DGP_definitions_and_parameters" in power["missing"], "power incompleteness differs")
    stability = findings[expected_ids[1]]
    _require(stability["present_and_closed"] is True, "stability gate opened")
    _require("joint_gate_evaluator" in stability["missing"], "stability incompleteness differs")
    runtime = findings[expected_ids[2]]
    _require(runtime["end_to_end_capacity_memory_parallel_equivalence_and_recovery_evidence_complete"] is False, "runtime gate opened")
    verified = payload.get("verified_components")
    for key in (
        "exact_N148_only",
        "all_outer_final_inner_purge_gap_embargo_and_reuse_boundaries_independently_checked",
        "opposite_synthetic_holdouts_with_identical_pre_holdout_cells_freeze_same_family",
        "opposite_synthetic_holdouts_with_identical_pre_holdout_cells_freeze_same_final_configuration",
        "opposite_synthetic_holdouts_preserve_identical_pre_holdout_family_results",
        "all_selection_path_return_cells_end_before_holdout_start",
        "holdout_replay_may_adapt_only_to_prior_chronologically_available_holdout_cells_after_family_and_configuration_freeze",
        "exact_byte_hash_canonical_parser_duplicate_nonfinite_symlink_FIFO_and_size_security_preserved_from_v10",
        "v10_projection_numerics_and_cache_certificate_preserved",
        "v10_complete_economic_digest_and_float_canonicalization_preserved",
        "v10_candidate_failure_and_cache_semantics_preserved",
        "claim_family_limited_to_three_fold_low_data_synthetic_selection_stability",
        "fresh_power_required_before_empirical_use",
        "higher_stability_thresholds_jointly_required_and_currently_unpassed",
        "zero_empirical_inference_admission_allocation_order_and_trade_authority",
    ):
        _require(verified[key] is True, f"verified component differs: {key}")
    _require(verified["outer_fold_count"] == 3, "outer fold count differs")
    _require(verified["five_fold_v10_replaced"] is False, "v10 replaced")
    _require(verified["five_fold_equivalence_claimed"] is False, "five-fold equivalence claimed")
    verdict = payload.get("verdict")
    _require(verdict["v11_exact_package_accepted_as_lower_data_synthetic_research_executor"] is True, "v11 executor rejected")
    _require(verdict["v11_accepted_as_replacement_for_five_fold_v10"] is False, "v11 replaced v10")
    _require(verdict["v11_five_fold_equivalence_accepted"] is False, "five-fold equivalence accepted")
    _require(verdict["v11_ready_for_fresh_power_execution"] is False, "fresh power opened")
    _require(verdict["v11_ready_for_empirical_use_inference_or_admission"] is False, "empirical authority opened")
    _require(verdict["exact_N148_schedule_and_holdout_isolation_accepted"] is True, "schedule isolation rejected")
    _require(verdict["v10_security_numerics_digest_cache_and_failure_preservation_accepted"] is True, "v10 preservation rejected")
    _require(verdict["acceptance_rule_applied"] == "no_P0_or_P1_accepts_lower_data_synthetic_research_executor_only", "acceptance rule differs")
    _require(verdict["empirical_or_operational_authority_granted"] is False, "empirical or operational authority granted")
    _require(payload.get("preserved_authority") == EXPECTED_AUTHORITY, "preserved authority differs")
    boundary = payload.get("review_boundary")
    for key in (
        "outcome_values_accessed", "price_NAV_FX_or_real_return_values_accessed",
        "account_or_holdings_values_accessed", "database_rows_accessed",
        "provider_endpoints_accessed", "quarantined_results_accessed",
        "real_calibration_or_backtest_run", "synthetic_power_study_run",
        "development_tournament_run", "real_holdout_opened", "reviewed_v11_files_edited",
    ):
        _require(boundary[key] is False, f"review boundary opened: {key}")
    if verify_bound_files:
        _validate_bindings(payload, repo_root)
    return dict(payload)


def load_and_validate_strategic_tournament_v11_low_data_review(
    *, repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    payload = _load_canonical(repo_root)
    validate_strategic_tournament_v11_low_data_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "v11_low_data_accepted_as_synthetic_research_executor_only",
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 3,
        "exact_N": 148,
        "outer_folds": 3,
        "five_fold_equivalence": False,
        "fresh_power_blocked": True,
        "empirical_authority": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_SHA256", "DEFAULT_PATH", "EXPECTED_AUTHORITY", "EXPECTED_BINDINGS",
    "REPO_ROOT", "StrategicTournamentV11LowDataReviewError",
    "load_and_validate_strategic_tournament_v11_low_data_review",
    "validate_strategic_tournament_v11_low_data_review",
]

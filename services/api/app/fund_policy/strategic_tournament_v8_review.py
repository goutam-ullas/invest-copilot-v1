"""Strict validator for the final bounded strategic tournament v8 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v8-independent-review-2026-08-08.json"
CANONICAL_SHA256 = "d987a551be46c471caeb19a1283edc489780737082ac6d834771e7904801c0b6"
EXPECTED_BINDINGS = {
    "v8_preregistration": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v8-2026-08-08.json", "9e1b6d7d095ecff605361f74680948f511c80ee7571a20f014920511268c7d20"),
    "v8_validator": ("services/api/app/fund_policy/strategic_tournament_v8.py", "f57a70f17a145b9226d19e1d67eab8cdf6173da7f6db0a53c9137152b7418ca6"),
    "v8_kernel": ("services/api/app/fund_policy/strategic_tournament_kernel_v8.py", "30dbd98b030d2d71bf6e9eed4dc34dddbc473fb37ccbec8915692fceda619510"),
    "v8_validator_tests": ("services/api/tests/test_strategic_tournament_v8.py", "b9daae405b4b31aa1a03663842e78f275d25dfa0a0bbf32c2a836a4abd6b80f7"),
    "v8_kernel_tests": ("services/api/tests/test_strategic_tournament_kernel_v8.py", "91bc7292d376cdfd97f6f594e7091a8c68fb397ed74b8c2d3d1efd70339ce368"),
    "v7_transitive_kernel": ("services/api/app/fund_policy/strategic_tournament_kernel_v7.py", "578d0f3f02d7e89843e1a595cf2e09f963734498662336b08476f135df546859"),
    "v7_independent_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v7-independent-review-2026-08-08.json", "cc199f005a8077207c4770f8c1f0e1e0e926a968af7d44e24b0e942811be5e08"),
    "current_exact_date_snapshot": ("docs/fund/stage3-stage4-exact-date-eligibility-v2-2026-08-08.json", "bd603a42af14350686f9aeaa47352754030986692c6d1c3578f5ce8fa766e5d5"),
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


class StrategicTournamentV8ReviewError(ValueError):
    """Raised when the v8 review or an exact binding differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV8ReviewError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_canonical(repo_root: Path) -> dict[str, Any]:
    path = repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)
    _require(path.is_file() and not path.is_symlink(), "canonical review missing or unsafe")
    _require(_sha256(path) == CANONICAL_SHA256, "canonical review byte hash mismatch")
    payload = json.loads(path.read_text(encoding="ascii"))
    _require(isinstance(payload, dict), "canonical review must be an object")
    return payload


def _validate_bindings(payload: Mapping[str, Any], repo_root: Path) -> None:
    bindings = payload.get("bindings")
    _require(isinstance(bindings, Mapping) and set(bindings) == set(EXPECTED_BINDINGS), "bindings differ")
    root = repo_root.resolve()
    for binding_id, (relative, digest) in EXPECTED_BINDINGS.items():
        binding = bindings[binding_id]
        _require(binding["path"] == relative and binding["sha256"] == digest, f"binding differs: {binding_id}")
        target = (repo_root / relative).resolve()
        _require(target.is_relative_to(root) and target.is_file() and not target.is_symlink(), f"binding unsafe: {binding_id}")
        _require(_sha256(target) == digest, f"bound bytes drifted: {binding_id}")


def validate_strategic_tournament_v8_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    require_exact_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical = _load_canonical(repo_root)
    if require_exact_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_allocation_tournament_prereg_v8_independent_review",
        "review_version": "strategic-allocation-tournament-v8-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_v8_exact_package_rejected_for_synthetic_executor_foundation",
        "additive_review_only": True,
    }
    _require(all(payload.get(key) == value for key, value in identity.items()), "review identity differs")
    findings = payload.get("findings")
    expected_ids = [
        "F01_internal_scheduler_authentication_does_not_bind_nested_global_resolution",
        "F02_runtime_remains_unproven_for_calibration_scale",
    ]
    _require(isinstance(findings, Mapping) and list(findings) == expected_ids, "finding registry differs")
    _require([item["severity"] for item in findings.values()] == ["P1", "P2"], "finding severities differ")
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 1, "P2": 1, "P3": 0}, "severity counts differ")
    verified = payload.get("verified_components")
    for key in (
        "internal_scheduler_direct_callable_substitution_rejected",
        "complete_digest_economic_identity_and_status_field_mutations_change_digest",
        "different_economic_returns_with_same_identity_change_digest",
        "integer_and_float_encoding_distinct",
        "positive_and_negative_zero_encoding_distinct",
        "finite_float_hex_encoding_deterministic",
        "nan_encoding_deterministic",
        "positive_and_negative_infinity_encoding_distinct",
        "projection_cache_weights_equal",
        "projection_cache_original_iterations_and_residuals_preserved",
        "projection_cache_provenance_changes_computed_to_cache_hit",
        "projection_original_certificate_sha256_preserved",
        "cached_uncached_complete_digest_equal",
        "full_and_serial_compact_complete_digest_equal",
        "two_process_equal_input_complete_digests_equal",
        "N148_fails_before_target_estimation_under_unmodified_runtime",
    ):
        _require(verified[key] is True, f"verified component differs: {key}")
    schedule = findings[expected_ids[0]]
    _require(schedule["runtime_verification_passed"] is True, "scheduler attack result differs")
    _require(schedule["canonical_outer_fold_count"] == 5 and schedule["attacked_outer_fold_count"] == 4, "scheduler fold attack differs")
    _require(schedule["canonical_schedule_sha256"] != schedule["attacked_schedule_sha256"], "scheduler attack digest did not change")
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
    _require(verdict["v8_exact_package_accepted_as_synthetic_executor_foundation"] is False, "v8 foundation accepted")
    _require(verdict["v8_ready_for_inference_power_or_calibration"] is False, "inference power or calibration opened")
    _require(verdict["complete_economic_digest_accepted"] is True, "passing digest result changed")
    _require(verdict["float_canonicalization_accepted_for_executor_output_domain"] is True, "passing float result changed")
    _require(verdict["truthful_projection_cache_certificate_accepted"] is True, "passing certificate result changed")
    _require(verdict["internal_schedule_authentication_accepted"] is False, "schedule authentication accepted")
    _require(verdict["current_N148_applicability"] == "rejected", "N148 applicability accepted")
    _require(verdict["acceptance_rule_applied"] == "one_material_P1_requires_rejection", "acceptance rule differs")
    _require(payload.get("preserved_authority") == EXPECTED_AUTHORITY, "preserved authority differs")
    boundary = payload.get("review_boundary")
    for key in (
        "outcome_values_accessed", "price_NAV_FX_or_return_values_accessed",
        "account_or_holdings_values_accessed", "database_rows_accessed",
        "provider_endpoints_accessed", "quarantined_results_accessed",
        "real_calibration_or_backtest_run", "development_tournament_run",
        "real_holdout_opened", "reviewed_source_files_edited",
    ):
        _require(boundary[key] is False, f"review boundary opened: {key}")
    if verify_bound_files:
        _validate_bindings(payload, repo_root)
    return dict(payload)


def load_and_validate_strategic_tournament_v8_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    payload = _load_canonical(repo_root)
    validate_strategic_tournament_v8_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "strategic_tournament_v8_exact_package_rejected",
        "P0_findings": 0,
        "P1_findings": 1,
        "P2_findings": 1,
        "economic_digest_accepted": True,
        "cache_certificate_accepted": True,
        "exact_eligible_months": 148,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_SHA256", "DEFAULT_PATH", "EXPECTED_AUTHORITY", "EXPECTED_BINDINGS",
    "REPO_ROOT", "StrategicTournamentV8ReviewError",
    "load_and_validate_strategic_tournament_v8_review",
    "validate_strategic_tournament_v8_review",
]

"""Strict validator for the additive strategic tournament v7 independent review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v7-independent-review-2026-08-08.json"
CANONICAL_SHA256 = "cc199f005a8077207c4770f8c1f0e1e0e926a968af7d44e24b0e942811be5e08"
EXPECTED_BINDINGS = {
    "v7_preregistration": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v7-2026-08-08.json", "34dc8e05ee7be8e247b715a9444b4104d3923ec96da9664a2ecca821ab966275"),
    "v7_validator": ("services/api/app/fund_policy/strategic_tournament_v7.py", "5713f4730e7ee15c9868398a3ff76afd1ef9f755c92bed5140c127177fd3f2d9"),
    "v7_kernel": ("services/api/app/fund_policy/strategic_tournament_kernel_v7.py", "578d0f3f02d7e89843e1a595cf2e09f963734498662336b08476f135df546859"),
    "v7_validator_tests": ("services/api/tests/test_strategic_tournament_v7.py", "ddf871ae61f0bd4b2d00b74274c1aa4842b27dba2335f036d619ba65d4c5fcaa"),
    "v7_kernel_tests": ("services/api/tests/test_strategic_tournament_kernel_v7.py", "abaed90cc830edea0246bf2d465cb4d03cd59576d1c32cfbad9363aa8938be60"),
    "fold_v4_runtime_module": ("services/api/app/fund_policy/calendar_fold_contract_v4.py", "67e061e158fd6241da955119cf166fb3745007c5e8b5c7e650c23b46d9c56a8a"),
    "v6_transitive_kernel": ("services/api/app/fund_policy/strategic_tournament_kernel_v6.py", "5c0f7f5596eb79b4958bb815b10e961963b95910d7a861a14e766a9106be7dd2"),
    "v6_independent_review": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v6-independent-review-2026-08-08.json", "9f0afbc554cbd20f6360ff96cc5aa37e5c7bca6f6ddc8f898a1e5c2e382c1340"),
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


class StrategicTournamentV7ReviewError(ValueError):
    """Raised when the v7 review or any exact binding differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV7ReviewError(message)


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


def validate_strategic_tournament_v7_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    require_exact_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical = _load_canonical(repo_root)
    if require_exact_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_allocation_tournament_prereg_v7_independent_review",
        "review_version": "strategic-allocation-tournament-v7-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_v7_exact_package_rejected",
        "additive_review_only": True,
    }
    _require(all(payload.get(key) == value for key, value in identity.items()), "review identity differs")
    findings = payload.get("findings")
    expected_ids = [
        "F01_schedule_runtime_authentication_does_not_bind_transitive_helper_globals",
        "F02_compact_replay_digest_does_not_commit_to_economic_ledger_content",
        "F03_projection_cache_returns_a_synthetic_zero_iteration_certificate",
        "F04_runtime_is_not_yet_practical_for_required_calibration_scale",
    ]
    _require(isinstance(findings, Mapping) and list(findings) == expected_ids, "finding registry differs")
    _require([item["severity"] for item in findings.values()] == ["P1", "P1", "P2", "P2"], "finding severities differ")
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 2, "P2": 2, "P3": 0}, "severity counts differ")
    verified = payload.get("verified_remediations")
    _require(verified["v6_projection_counterexample_remediated"] is True, "v6 projection remediation differs")
    _require(verified["trusted_solver_successful_cases"] == verified["trusted_solver_successful_cases_matched"] == 44, "trusted solver evidence differs")
    _require(verified["trusted_solver_nonconvergences_excluded"] == 16, "solver exclusions differ")
    _require(verified["failed_nonselected_candidate_status_truthful"] is True, "failed-candidate remediation differs")
    _require(verified["non_fail_fast_string_matrix_contained_and_batch_continued"] is True, "batch remediation differs")
    _require(verified["cached_and_uncached_complete_ledger_sha256_equal"] is True, "cache equivalence differs")
    _require(verified["two_process_complete_ledger_sha256_equal"] is True, "process equivalence differs")
    _require(verified["master_month_ledger_exactly_equals_concatenated_path_ledgers"] is True, "ledger completeness differs")
    schedule = findings[expected_ids[0]]
    _require(schedule["runtime_verification_passed"] is True, "schedule attack result differs")
    _require(schedule["canonical_schedule_sha256"] != schedule["attacked_schedule_sha256"], "schedule attack no longer changes schedule")
    digest = findings[expected_ids[1]]
    _require(digest["digest_collision_observed"] is True, "compact digest collision differs")
    _require(digest["compact_digest_first"] == digest["compact_digest_second"], "digest collision removed")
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
    _require(verdict["v7_exact_package_accepted_as_synthetic_executor_foundation"] is False, "v7 package accepted")
    _require(verdict["v7_ready_for_inference_or_power_work"] is False, "inference or power opened")
    _require(verdict["full_projection_accepted"] is True, "passing projection result changed")
    _require(verdict["schedule_runtime_authentication_accepted"] is False, "schedule authentication accepted")
    _require(verdict["compact_calibration_equivalence_attestation_accepted"] is False, "compact equivalence accepted")
    _require(verdict["current_N148_applicability"] == "rejected", "N148 applicability accepted")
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


def load_and_validate_strategic_tournament_v7_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    payload = _load_canonical(repo_root)
    validate_strategic_tournament_v7_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "strategic_tournament_v7_exact_package_rejected",
        "P1_findings": 2,
        "P2_findings": 2,
        "full_projection_accepted": True,
        "complete_ledger_inventory_accepted": True,
        "exact_eligible_months": 148,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_SHA256", "DEFAULT_PATH", "EXPECTED_AUTHORITY", "EXPECTED_BINDINGS",
    "REPO_ROOT", "StrategicTournamentV7ReviewError",
    "load_and_validate_strategic_tournament_v7_review",
    "validate_strategic_tournament_v7_review",
]

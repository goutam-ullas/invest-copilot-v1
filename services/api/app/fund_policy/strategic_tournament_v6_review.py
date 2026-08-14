"""Strict validator for the additive strategic tournament v6 independent review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v6-independent-review-2026-08-08.json"
CANONICAL_SHA256 = "9f0afbc554cbd20f6360ff96cc5aa37e5c7bca6f6ddc8f898a1e5c2e382c1340"
EXPECTED_BINDINGS = {
    "v6_preregistration": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v6-2026-08-08.json", "c54c3a84751095d4edb3fb4f1de70154b814890d70813b198aa186080838ffbd"),
    "v6_validator": ("services/api/app/fund_policy/strategic_tournament_v6.py", "61f21bdce3aa67504221169fde848902b28f38acdf880a948ed9d527fb7d0dad"),
    "v6_kernel": ("services/api/app/fund_policy/strategic_tournament_kernel_v6.py", "5c0f7f5596eb79b4958bb815b10e961963b95910d7a861a14e766a9106be7dd2"),
    "v6_validator_tests": ("services/api/tests/test_strategic_tournament_v6.py", "04104c75c7f5dc9e94bbcd700f00d5b9f42757ce0bdcde2ba3f3a49aa05155a5"),
    "v6_kernel_tests": ("services/api/tests/test_strategic_tournament_kernel_v6.py", "e8594c45ac0942f57857bd6bb00c51ffed7607aec936247e90f018f849ae659d"),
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


class StrategicTournamentV6ReviewError(ValueError):
    """Raised when the v6 review or its exact bindings differ."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicTournamentV6ReviewError(message)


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


def validate_strategic_tournament_v6_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    require_exact_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical = _load_canonical(repo_root)
    if require_exact_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_allocation_tournament_prereg_v6_independent_review",
        "review_version": "strategic-allocation-tournament-v6-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_v6_exact_package_rejected",
        "additive_review_only": True,
    }
    _require(all(payload.get(key) == value for key, value in identity.items()), "review identity differs")
    findings = payload.get("findings")
    expected_ids = [
        "F01_full_intersection_projection_stops_before_Dykstra_dual_convergence",
        "F02_runtime_closure_does_not_authenticate_imported_schedule_implementation",
        "F03_selection_ledger_marks_failed_nonselected_candidates_valid",
        "F04_non_fail_fast_batch_does_not_contain_ordinary_input_failures",
        "F05_current_exact_calendar_remains_inapplicable",
        "F06_batch_and_full_replay_are_not_calibration_ready",
    ]
    _require(isinstance(findings, Mapping) and list(findings) == expected_ids, "finding registry differs")
    _require([item["severity"] for item in findings.values()] == ["P1"] * 5 + ["P2"], "finding severities differ")
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 5, "P2": 1, "P3": 0}, "severity counts differ")
    verified = payload.get("verified_components")
    _require(verified["bounded_simplex_trusted_solver_cases"] == 100, "bounded-simplex evidence differs")
    _require(verified["bounded_simplex_trusted_solver_failures"] == 0, "bounded-simplex failures changed")
    _require(verified["current_N148_fails_before_target_estimation"] is True, "N148 fail-closed result differs")
    projection = findings[expected_ids[0]]
    _require(projection["trusted_solver_solution_feasible"] is True, "projection counterexample feasibility differs")
    _require(projection["trusted_solver_half_squared_distance"] < projection["kernel_half_squared_distance"], "projection counterexample removed")
    verdict = payload.get("verdict")
    _require(verdict["v6_exact_package_accepted_as_synthetic_executor_foundation"] is False, "v6 package accepted")
    _require(verdict["v6_ready_for_inference_or_power_work"] is False, "inference or power opened")
    _require(verdict["bounded_simplex_component_accepted"] is True, "bounded-simplex passing result changed")
    _require(verdict["full_intersection_projection_accepted"] is False, "full projection accepted")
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


def load_and_validate_strategic_tournament_v6_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    payload = _load_canonical(repo_root)
    validate_strategic_tournament_v6_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "strategic_tournament_v6_exact_package_rejected",
        "P1_findings": 5,
        "P2_findings": 1,
        "bounded_simplex_component_accepted": True,
        "full_intersection_projection_accepted": False,
        "exact_eligible_months": 148,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_SHA256", "DEFAULT_PATH", "EXPECTED_AUTHORITY", "EXPECTED_BINDINGS",
    "REPO_ROOT", "StrategicTournamentV6ReviewError",
    "load_and_validate_strategic_tournament_v6_review",
    "validate_strategic_tournament_v6_review",
]

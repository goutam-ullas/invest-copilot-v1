"""Strict validator for the additive strategic tournament v5 rejection review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage4-strategic-allocation-tournament-prereg-v5-independent-review-2026-08-08.json"
CANONICAL_SHA256 = "a928d7f8b2fb3be27ccffe56ac0d3a2526e2ed052d769e8034cc15ee2599fbe4"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage4_strategic_allocation_tournament_prereg_v5_independent_review",
    "review_version": "strategic-allocation-tournament-v5-review:v1",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_strategic_tournament_v5_reviewer",
    "status": "independent_review_complete_v5_kernel_and_preregistration_rejected_for_inference_work",
    "purpose": "record_an_additive_results_blind_adversarial_review_of_the_exact_v5_preregistration_kernel_validator_tests_and_current_date_applicability",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "strategic_tournament_v5_preregistration": ("docs/fund/stage4-strategic-allocation-tournament-prereg-v5-2026-08-08.json", "66463eecff4d41d2194e06c5cee8a72d14edefce9e925703433bad3874c7c436", "reviewed_v5_preregistration_exact_bytes"),
    "strategic_tournament_v5_validator": ("services/api/app/fund_policy/strategic_tournament_v5.py", "4ec5dec03879fcd3982bbcf89ff8b574b1db9021ce24eb76619ad751bcb498f7", "reviewed_v5_validator_exact_bytes"),
    "strategic_tournament_v5_kernel": ("services/api/app/fund_policy/strategic_tournament_kernel.py", "5421736902b9d892d91ee1ec6ecf9e5882c02737f9a95b45b74e46bb8ba14593", "reviewed_v5_synthetic_kernel_exact_bytes"),
    "strategic_tournament_v5_tests": ("services/api/tests/test_strategic_tournament_v5.py", "6876c2de11c53f0b989c57501a36be138d2b4fe594c80914f9c53f27ebffbf87", "reviewed_v5_validator_tests_exact_bytes"),
    "strategic_tournament_kernel_tests": ("services/api/tests/test_strategic_tournament_kernel.py", "748fb4b4b0dad9732fcb395a1e82dffb49eeac6edb8a5e440e065dbe822682f6", "reviewed_v5_kernel_tests_exact_bytes"),
    "exact_date_eligibility_v2_result": ("docs/fund/stage3-stage4-exact-date-eligibility-v2-2026-08-08.json", "bd603a42af14350686f9aeaa47352754030986692c6d1c3578f5ce8fa766e5d5", "governed_current_applicability_result_exact_bytes"),
    "exact_date_eligibility_v2_implementation": ("services/api/app/fund_policy/exact_date_eligibility_v2.py", "b282d9fc8ec98fb76e65a5fefe05f2b91da6665273228cf07942245d46717ec9", "governed_current_applicability_implementation_exact_bytes"),
    "exact_date_eligibility_v2_tests": ("services/api/tests/test_exact_date_eligibility_v2.py", "a77d4a2f481472f442f786815d3822bbffe739860be9214d546dc4d00d47d415", "governed_current_applicability_tests_exact_bytes"),
}

EXPECTED_SECTION_SHA256 = {
    "bindings": "7cafd3f928fa42b223aacc194093ed8d7750ba71917f91b25903536d5288cc63",
    "review_boundary": "e022d13fee688ef4c12c39ab7c13dccdb952d59874e5129b71ba0ec1eb935704",
    "verified_components": "b4c76ada342f2150442c434d588fd328f7011fe17682cbbe805e6bc44bcf29a5",
    "current_applicability": "0b67a7d7c5bc64974685e63e800a4e43d8e80e487397e15ac367d709865c6d6b",
    "findings": "8979bc3349b7e1765b2023f0b44ab70cd4a76fdc5c61217e657bdb199edef5b2",
    "severity_counts": "578e1790309477ad4e4498c63d88be596d127dd32b36484efbfb9c485fd792f2",
    "adversarial_evidence": "30589bd9d99ce11fd3174c856377f82a8b78ab1d5f40603dffa9fd26bb968eae",
    "verdict": "665bbb546277b71b9e9ff930b7bb89777330d0b5b5a7bfbe3b3233b5abc9c3f0",
    "required_successor_sequence": "a315a572bf553b2df8090e5eafb636dd406d1145a81b2d79567806fbab2ed416",
    "preserved_authority": "96b6300fb40d92e547572bbb9f9eabd0063f2f2de6cbb5f1f0a07f7ab252810a",
}
EXPECTED_TOP_LEVEL_KEYS = set(EXPECTED_IDENTITY) | set(EXPECTED_SECTION_SHA256)
EXPECTED_FAMILY_COUNTS = [2, 2, 4, 4, 1, 16, 16]
EXPECTED_AUTHORITY = {
    "synthetic_non_empirical_testing_only": True,
    "source_or_outcome_value_access_authorized": False,
    "candidate_registry_generation_authorized": False,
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


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"strategic tournament v5 review {message}")


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(_strict_equal(actual[key], value) for key, value in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(_strict_equal(left, right) for left, right in zip(actual, expected))
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path, verify_files: bool) -> None:
    _require(isinstance(bindings, Mapping), "bindings must be an object")
    _require(set(bindings) == set(EXPECTED_BINDINGS), "bindings differ")
    root = repo_root.resolve()
    for name, (path, digest, role) in EXPECTED_BINDINGS.items():
        _require(_strict_equal(bindings[name], {"path": path, "sha256": digest, "role": role}), f"binding {name} differs")
        if verify_files:
            relative = Path(path)
            target = repo_root / relative
            _require(not relative.is_absolute() and ".." not in relative.parts, "binding path unsafe")
            _require(target.is_file() and not target.is_symlink() and root in target.resolve().parents, f"bound file unsafe: {name}")
            _require(hashlib.sha256(target.read_bytes()).hexdigest() == digest, f"bound file changed: {name}")


def _validate_bound_methodology(repo_root: Path) -> None:
    from app.fund_policy.strategic_tournament_kernel import FAMILY_IDS, configuration_registry
    from app.fund_policy.strategic_tournament_v5 import generated_schedules

    prereg = json.loads((repo_root / EXPECTED_BINDINGS["strategic_tournament_v5_preregistration"][0]).read_text(encoding="utf-8"))
    configs = configuration_registry()
    counts = [sum(config.family_id == family for config in configs) for family in FAMILY_IDS]
    _require(counts == EXPECTED_FAMILY_COUNTS and len(configs) == 45, "reviewed family registry differs")
    outer, final = generated_schedules(prereg)
    _require([fold["outer_validation_return_interval"] for fold in outer["folds"]] == [[76, 88], [88, 100], [100, 112], [112, 124], [124, 136]], "reviewed outer schedule differs")
    _require([fold["outer_validation_return_interval"] for fold in final["folds"]] == [[134, 140], [140, 146]], "reviewed final schedule differs")
    _require(outer["holdout_return_cell_interval"] == [146, 182], "reviewed holdout differs")
    _require(prereg["unresolved_gates"]["exact_joint_date_eligibility_complete"] is False, "reviewed applicability gate differs")
    _require(all(value is False for key, value in prereg["authority"].items() if key != "synthetic_kernel_testing_authorized"), "reviewed operational authority opened")


def _validate_eligibility(repo_root: Path) -> None:
    eligibility = json.loads((repo_root / EXPECTED_BINDINGS["exact_date_eligibility_v2_result"][0]).read_text(encoding="utf-8"))
    assessment = eligibility["execution"]["exact_assessment"]
    disposition = eligibility["feasibility_disposition"]
    _require(assessment["exact_eligible_return_months"] == 148, "eligibility months differ")
    _require(assessment["strategic_v4_date_only_outer_folds"] == 3, "available folds differ")
    _require(disposition["strategic_v4_required_outer_folds"] == 5, "required folds differ")
    _require(disposition["minimum_additional_eligible_return_months_for_strategic_v4_calendar_target"] == 24, "history shortfall differs")


def validate_strategic_tournament_v5_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, verify_canonical: bool = True, verify_bound_files: bool = True) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "must be an object")
    if verify_canonical:
        _require(canonical_hash(payload) == CANONICAL_SHA256, "canonical content differs")
    _require(set(payload) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema differs")
    _require(_strict_equal({key: payload.get(key) for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY), "identity differs")
    for section, digest in EXPECTED_SECTION_SHA256.items():
        _require(canonical_hash(payload.get(section)) == digest, f"{section} differs")
    _validate_bindings(payload["bindings"], repo_root, verify_bound_files)

    components = payload["verified_components"]
    _require(components["family_count"] == 7 and components["ordered_configuration_counts"] == EXPECTED_FAMILY_COUNTS, "verified family structure differs")
    _require(components["total_configuration_count"] == 45, "verified configuration total differs")
    applicability = payload["current_applicability"]
    _require(applicability["governed_exact_eligible_return_months"] == 148, "review applicability months differ")
    _require(applicability["available_outer_folds"] == 3 and applicability["required_outer_folds"] == 5, "review applicability folds differ")
    _require(applicability["current_five_fold_design_calendar_feasible"] is False, "infeasible design accepted")
    _require(applicability["kernel_remediation_alone_can_make_design_applicable"] is False, "kernel remediation falsely resolves applicability")

    finding_ids = [
        "F01_executor_does_not_authenticate_fold_v4_schedules", "F02_projection_is_not_frozen_Euclidean_projection",
        "F03_declared_family_selection_procedure_absent", "F04_failed_outer_procedures_are_inconsistently_represented",
        "F05_event_ledger_is_not_complete", "F06_current_exact_eligibility_makes_v5_inapplicable",
        "F07_kernel_semantics_are_not_protected_by_validator_or_bundle_closure", "F08_full_replay_runtime_is_not_calibration_ready",
        "F09_input_failures_do_not_all_fail_closed",
    ]
    _require(list(payload["findings"]) == finding_ids, "finding registry differs")
    _require([finding["severity"] for finding in payload["findings"].values()] == ["P1"] * 7 + ["P2", "P3"], "finding severity differs")
    _require(payload["severity_counts"] == {"P0": 0, "P1": 7, "P2": 1, "P3": 1}, "severity counts differ")

    verdict = payload["verdict"]
    _require(verdict["v5_kernel_accepted_as_synthetic_executor_foundation"] is False, "kernel accepted")
    _require(verdict["v5_preregistration_accepted_for_inference_work"] is False, "inference preregistration accepted")
    _require(verdict["current_N148_five_fold_applicability"] == "rejected", "N148 applicability accepted")
    _require(verdict["outcome_access"] == verdict["calibration_or_power"] == verdict["allocation_or_deployment"] == "rejected", "rejected authority changed")
    _require(_strict_equal(payload["preserved_authority"], EXPECTED_AUTHORITY), "preserved authority differs")

    boundary = payload["review_boundary"]
    for key in ("outcome_values_accessed", "price_NAV_FX_or_return_values_accessed", "database_rows_accessed", "provider_endpoints_accessed", "quarantined_results_accessed", "real_calibration_or_backtest_run", "development_tournament_run", "real_holdout_opened", "reviewed_source_files_edited"):
        _require(boundary[key] is False, f"review boundary opened: {key}")
    _validate_bound_methodology(repo_root)
    _validate_eligibility(repo_root)
    return dict(payload)


def load_and_validate_strategic_tournament_v5_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    payload = json.loads((repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)).read_text(encoding="utf-8"))
    validate_strategic_tournament_v5_review(payload, repo_root=repo_root)
    return {"valid": True, "verdict": "strategic_tournament_v5_kernel_and_inference_preregistration_rejected", "P1_findings": 7, "P2_findings": 1, "P3_findings": 1, "family_count": 7, "configuration_count": 45, "exact_eligible_months": 148, "available_outer_folds": 3, "required_outer_folds": 5, "outcome_access_authorized": False, "trades_authorized": False}


__all__ = ["CANONICAL_SHA256", "DEFAULT_PATH", "EXPECTED_AUTHORITY", "EXPECTED_BINDINGS", "EXPECTED_FAMILY_COUNTS", "EXPECTED_IDENTITY", "EXPECTED_SECTION_SHA256", "REPO_ROOT", "canonical_hash", "load_and_validate_strategic_tournament_v5_review", "validate_strategic_tournament_v5_review"]

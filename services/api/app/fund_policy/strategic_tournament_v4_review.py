"""Strict validator for the additive strategic tournament v4 rejection review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy.calendar_fold_contract_v4 import strategic_schedule


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage4-strategic-allocation-tournament-prereg-v4-independent-review-2026-08-08.json"
)
CANONICAL_SHA256 = "13960aa6703c5f85945b0ffc84c1f51b103d284aea973af810e857b00618de94"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage4_strategic_allocation_tournament_prereg_v4_independent_review",
    "review_version": "strategic-allocation-tournament-v4-review:v1",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_strategic_tournament_v4_reviewer",
    "status": "independent_review_complete_v4_rejected_as_executable_preregistration_for_complete_synthetic_calibration_and_power",
    "purpose": "record_an_additive_results_blind_adversarial_review_of_tournament_v4_while_preserving_accepted_fold_v4_date_only_authority",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "strategic_tournament_v4_preregistration": (
        "docs/fund/stage4-strategic-allocation-tournament-prereg-v4-2026-08-08.json",
        "30a96d91d0c72642bf72366f45067ee444dd677ce5a04fbf50615567e939d56f",
        "reviewed_results_blind_v4_preregistration_exact_bytes",
    ),
    "strategic_tournament_v4_validator": (
        "services/api/app/fund_policy/strategic_tournament_v4.py",
        "9039df0a102feada5e3d34ec8a42fd43528d36c57f7b90ab3833a1a379cdfcae",
        "reviewed_v4_integrity_validator_exact_bytes",
    ),
    "strategic_tournament_v4_tests": (
        "services/api/tests/test_strategic_tournament_v4.py",
        "7c6f5e01ad29d7af648c8687de1adb1e84a6d597282faff19dd757d510dad4e3",
        "reviewed_v4_validator_tests_exact_bytes",
    ),
    "accepted_calendar_fold_v4_contract": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json",
        "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b",
        "accepted_authoritative_date_only_fold_contract_exact_bytes",
    ),
    "accepted_calendar_fold_v4_implementation": (
        "services/api/app/fund_policy/calendar_fold_contract_v4.py",
        "67e061e158fd6241da955119cf166fb3745007c5e8b5c7e650c23b46d9c56a8a",
        "accepted_authoritative_date_only_fold_implementation_exact_bytes",
    ),
    "accepted_calendar_fold_v4_tests": (
        "services/api/tests/test_calendar_fold_contract_v4.py",
        "a04b1e53d893673d45ad1936b1d77728ab163a1c6b83b939a46672642a30b568",
        "accepted_authoritative_date_only_fold_tests_exact_bytes",
    ),
    "accepted_calendar_fold_v4_independent_review": (
        "docs/fund/stage3-stage4-calendar-fold-contract-v4-independent-review-2026-08-07.json",
        "f5f0bb67fb30c8ed88478ff0db1fb7a9916b9408d6580db6939250d776727f54",
        "independent_acceptance_limited_to_date_only_fold_authority_exact_bytes",
    ),
}

EXPECTED_SECTION_SHA256 = {
    "bindings": "9e5d58045204f1d35139015bdbea34ae92daf62665c70b24e9865c7113f5b12a",
    "review_boundary": "eedf4a4c50952c539dafd727a45433dd022af6f6c87d60af7bd87c0902c19bcf",
    "verified_tournament_structure": "fb246c208f25d9ffdaea2eaebbf35849951b8ea5f095ebdaa217eaafd378d44d",
    "accepted_fold_v4_scope": "3f8c007255dc8c19fe5d87d1c303214ca8a1895a737061f7e9c384d3856c5f00",
    "findings": "d93a86c6f5e561628ad370d9c7fb5f55350f66b4998ac99b17814f00abab2e67",
    "severity_counts": "aeb027ea24ad74f4707007fa982ad520a1bca08c117c89b628e1c436ac9a0f4c",
    "adversarial_evidence": "7ea0ce488b2e616e8c106c5572cefa9feddf255eea141e5a793505271ee32f69",
    "verdict": "48d1c11137f47b1d2cea96eff2c955280e26541f002a5bbd20fe5612f0ec57a0",
    "required_successor_sequence": "1383c2791d6472c517c648719c94c4d585c21a409096f835d136334490ac7775",
    "preserved_authority": "32ac08c18f50d4a520fe509141074256e910a70ab17e40120b18aee3d00b51bb",
}

EXPECTED_TOP_LEVEL_KEYS = set(EXPECTED_IDENTITY) | set(EXPECTED_SECTION_SHA256)
EXPECTED_FAMILY_COUNTS = [2, 1, 2, 4, 4, 16, 16]
EXPECTED_OUTER_INTERVALS = [[76, 88], [88, 100], [100, 112], [112, 124], [124, 136]]
EXPECTED_AUTHORITY = {
    "source_or_outcome_value_access_authorized": False,
    "candidate_registry_generation_authorized": False,
    "complete_tournament_power_simulation_authorized": False,
    "calibration_or_backtest_authorized": False,
    "development_tournament_authorized": False,
    "holdout_access_authorized": False,
    "family_hyperparameter_or_winner_selection_authorized": False,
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


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"strategic tournament v4 review {message}")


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


def _validate_bindings(bindings: Any, repo_root: Path, verify_files: bool) -> None:
    _require(isinstance(bindings, Mapping), "bindings must be an object")
    _require(set(bindings) == set(EXPECTED_BINDINGS), "bindings differ")
    root = repo_root.resolve()
    for name, (expected_path, expected_sha, expected_role) in EXPECTED_BINDINGS.items():
        expected = {"path": expected_path, "sha256": expected_sha, "role": expected_role}
        _require(_strict_equal(bindings[name], expected), f"binding {name} differs")
        if not verify_files:
            continue
        relative = Path(expected_path)
        target = repo_root / relative
        _require(not relative.is_absolute() and ".." not in relative.parts, "binding path unsafe")
        _require(target.is_file() and not target.is_symlink(), f"bound file missing: {name}")
        _require(root in target.resolve().parents, "binding escapes repository")
        _require(hashlib.sha256(target.read_bytes()).hexdigest() == expected_sha, f"bound file changed: {name}")


def _validate_tournament_evidence(repo_root: Path) -> None:
    path = repo_root / EXPECTED_BINDINGS["strategic_tournament_v4_preregistration"][0]
    tournament = json.loads(path.read_text(encoding="utf-8"))
    specs = tournament["deployable_competition"]["family_specifications"]
    counts = []
    for spec in specs:
        grid = spec["grid"]
        count = 1
        for values in grid.values():
            count *= len(values)
        counts.append(count)
    _require(counts == EXPECTED_FAMILY_COUNTS and sum(counts) == 45, "family counts differ")
    comparators = tournament["reporting_comparators"]
    _require(comparators["may_enter_family_score_or_hyperparameter_selection"] is False, "comparator entered selection")
    _require(comparators["may_be_selected_as_winner"] is False, "comparator may win")
    _require(comparators["may_be_deployed"] is False, "comparator may deploy")
    _require(all(value is False for value in tournament["unresolved_gates"].values()), "candidate unresolved gate opened")
    _require(
        all(value is False for key, value in tournament["authority"].items() if key != "preregistration_candidate_complete"),
        "candidate operational authority opened",
    )


def _validate_fold_evidence() -> None:
    schedule = strategic_schedule(
        n_returns=182,
        effective_lookback=60,
        inner_folds=2,
        inner_validation=6,
        outer_folds=5,
        outer_validation=12,
        outer_step=12,
        holdout_return_months=36,
        inner_label_overlap_purge=1,
        inner_publication_gap=1,
        inner_post_validation_embargo=1,
        outer_label_overlap_purge=1,
        outer_publication_gap=1,
        outer_post_validation_embargo=1,
        pre_holdout_seal=0,
    )
    intervals = [fold["outer_validation_return_interval"] for fold in schedule["folds"]]
    _require(intervals == EXPECTED_OUTER_INTERVALS, "outer fold evidence differs")
    _require(schedule["champion_freeze_boundary"] == 146, "freeze boundary differs")
    _require(schedule["holdout_return_cell_interval"] == [146, 182], "holdout differs")
    _require(
        all(len(fold["inner_schedule_recomputed_for_this_outer_fold"]) == 2 for fold in schedule["folds"]),
        "inner fold evidence differs",
    )


def validate_strategic_tournament_v4_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    verify_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "must be an object")
    if verify_canonical:
        _require(canonical_hash(payload) == CANONICAL_SHA256, "canonical content differs")
    _require(set(payload) == EXPECTED_TOP_LEVEL_KEYS, "top-level schema differs")
    identity = {key: payload.get(key) for key in EXPECTED_IDENTITY}
    _require(_strict_equal(identity, EXPECTED_IDENTITY), "identity differs")
    for section, digest in EXPECTED_SECTION_SHA256.items():
        _require(canonical_hash(payload.get(section)) == digest, f"{section} differs")
    _validate_bindings(payload.get("bindings"), repo_root, verify_bound_files)

    structure = payload["verified_tournament_structure"]
    _require(structure["configuration_count_by_family"] == EXPECTED_FAMILY_COUNTS, "verified counts differ")
    _require(structure["total_configuration_count"] == 45, "verified total differs")
    _require(structure["reporting_comparators_enter_selection"] is False, "comparator selection changed")
    _require(structure["reporting_comparators_may_win"] is False, "comparator winner changed")
    _require(structure["reporting_comparators_may_be_deployed"] is False, "comparator deployment changed")

    fold = payload["accepted_fold_v4_scope"]
    _require(fold["authoritative_date_only_fold_generation"] is True, "fold acceptance removed")
    _require(fold["accepted_as_empirical_preregistration"] is False, "fold empirical authority added")
    _require(fold["accepted_as_outcome_access_authority"] is False, "fold outcome authority added")
    _require(fold["outer_validation_return_intervals"] == EXPECTED_OUTER_INTERVALS, "review fold intervals differ")

    findings = payload["findings"]
    _require(list(findings) == [f"F0{number}_{suffix}" for number, suffix in (
        (1, "complete_seven_family_replay_not_executable"),
        (2, "final_selection_schedule_not_generated_or_cross_validated"),
        (3, "reality_check_inference_not_fully_executable"),
        (4, "holdout_execution_calendar_under_specified"),
        (5, "solver_and_path_reproducibility_incomplete"),
        (6, "semantic_rebinding_can_weaken_methodology"),
        (7, "stress_gate_execution_undefined"),
        (8, "complete_synthetic_calibration_authority_closed"),
    )], "finding registry differs")
    _require([finding["severity"] for finding in findings.values()] == ["P1"] * 6 + ["P2"] * 2, "finding severity differs")
    _require(payload["severity_counts"] == {"P0": 0, "P1": 6, "P2": 2, "P3": 0}, "severity counts differ")

    verdict = payload["verdict"]
    _require(verdict["strategic_tournament_v4_accepted_as_executable_preregistration_for_complete_synthetic_calibration_and_power"] is False, "calibration prereg accepted")
    _require(verdict["accepted_fold_v4_date_only_authority_preserved"] is True, "fold authority not preserved")
    _require(verdict["outcome_access"] == "rejected", "outcome access not rejected")
    _require(verdict["allocation_or_deployment"] == "rejected", "deployment not rejected")
    _require(payload["preserved_authority"] == EXPECTED_AUTHORITY, "authority differs")

    _validate_tournament_evidence(repo_root)
    _validate_fold_evidence()
    return dict(payload)


def load_and_validate_strategic_tournament_v4_review(
    *, repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    path = repo_root / DEFAULT_PATH.relative_to(REPO_ROOT)
    payload = json.loads(path.read_text(encoding="utf-8"))
    validate_strategic_tournament_v4_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "strategic_tournament_v4_rejected_for_complete_synthetic_calibration_and_power",
        "P1_findings": 6,
        "P2_findings": 2,
        "family_count": 7,
        "configuration_count": 45,
        "five_fold_date_only_feasibility_preserved": True,
        "complete_tournament_power_simulation_authorized": False,
        "outcome_access_authorized": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_SHA256", "DEFAULT_PATH", "EXPECTED_AUTHORITY", "EXPECTED_BINDINGS",
    "EXPECTED_FAMILY_COUNTS", "EXPECTED_IDENTITY", "EXPECTED_OUTER_INTERVALS",
    "EXPECTED_SECTION_SHA256", "REPO_ROOT", "canonical_hash",
    "load_and_validate_strategic_tournament_v4_review",
    "validate_strategic_tournament_v4_review",
]

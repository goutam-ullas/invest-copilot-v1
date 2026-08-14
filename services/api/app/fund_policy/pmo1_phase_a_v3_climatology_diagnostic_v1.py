"""Aggregate-only diagnostic for PMO1 Phase A fold climatology coverage."""

from __future__ import annotations

import os
import pathlib
from typing import Mapping

from app.fund_policy import pmo1_phase_a_kernel_v1 as kernel
from app.fund_policy import pmo1_phase_a_runner_v3 as runner


ROOT = pathlib.Path("${PROJECT_ROOT}")
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
SOURCE_ATTEMPT_ID = "619f2e2e671d52f17c0c56f6639bcea83328337f22f170a5ccb19e8fde2c26d5"
SNAPSHOT = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-a-v3/sealed-outcome-snapshot.json"
SNAPSHOT_SHA256 = "d5b6736f2871b83576d98cc38d2e8575ddadc6603d5ad9689861382294ec1952"
SNAPSHOT_BYTES = 156136
REQUEST = ROOT / "docs/fund/PMO1-phase-A-v3-climatology-coverage-diagnostic-owner-decision-request-2026-08-12.json"
REQUEST_SHA256 = "b7f76cb6132adbd6baff4402f6cc14f177b14eb271e0ee423e76343f481621db"
REQUEST_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v3-climatology-coverage-diagnostic-owner-decision-request-independent-review-2026-08-12.json"
REQUEST_REVIEW_SHA256 = "4e43e173c67b16465f2961a415401a58694f87281e6a0f120f4783dc43010127"
OWNER_ACCEPTANCE = ROOT / "docs/fund/PMO1-phase-A-v3-climatology-coverage-diagnostic-owner-acceptance-2026-08-12.json"
IMPLEMENTATION_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v3-climatology-coverage-diagnostic-implementation-independent-review-2026-08-12.json"
EXECUTION_AUTHORIZATION = ROOT / "docs/fund/PMO1-phase-A-v3-climatology-coverage-diagnostic-one-run-owner-authorization-2026-08-12.json"
TERMINAL_RECEIPT = ROOT / "docs/fund/PMO1-phase-A-v3-terminal-failure-public-receipt-2026-08-12.json"
TERMINAL_RECEIPT_SHA256 = "80f8944867e0a0dfbd005c16bce18c755603829dde5f0479b320a65c4e6e11a2"
TERMINAL_REVIEW = ROOT / "docs/fund/PMO1-phase-A-v3-terminal-failure-independent-review-2026-08-12.json"
TERMINAL_REVIEW_SHA256 = "979a89eac1db162d553c8cf05c23b25e7494afd1549f45402dbca2390a2091a3"
OUTPUT = ROOT / "docs/fund/PMO1-phase-A-v3-climatology-coverage-diagnostic-public-receipt-2026-08-12.json"
PENDING = ROOT / "docs/fund/.PMO1-phase-A-v3-climatology-coverage-diagnostic-public-receipt-2026-08-12.json.pending"
ATTEMPT_MARKER = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-a-v3-climatology-diagnostic-v1.run-marker.json"
IMPLEMENTATION_PATHS = (
    ROOT / "services/api/app/fund_policy/pmo1_phase_a_v3_climatology_diagnostic_v1.py",
    ROOT / "services/api/scripts/run_pmo1_phase_a_v3_climatology_diagnostic_v1.py",
    ROOT / "services/api/tests/test_pmo1_phase_a_v3_climatology_diagnostic_v1.py",
    ROOT / "services/api/tests/test_run_pmo1_phase_a_v3_climatology_diagnostic_v1.py",
)


class PMO1ClimatologyDiagnosticError(ValueError):
    pass


def _validate_outcomes(outcomes: Mapping[tuple[str, str], kernel.ClaimOutcome | None]) -> None:
    origins = []
    current = kernel._month_end((2007, 9))
    while current <= kernel._month_end((2023, 8)):
        origins.append(current.isoformat())
        current = kernel._month_end(kernel._month_shift((current.year, current.month), 1))
    expected = {(claim, origin) for claim in kernel.CLAIMS for origin in origins}
    if not isinstance(outcomes, Mapping) or set(outcomes) != expected:
        raise PMO1ClimatologyDiagnosticError("outcome universe differs")
    for identity, outcome in outcomes.items():
        if outcome is not None and (not isinstance(outcome, kernel.ClaimOutcome) or outcome.claim != identity[0] or outcome.label not in {0, 1}):
            raise PMO1ClimatologyDiagnosticError("outcome identity differs")


def coverage_from_outcomes(outcomes: Mapping[tuple[str, str], kernel.ClaimOutcome | None]) -> dict[str, object]:
    _validate_outcomes(outcomes)
    rows = []
    valid_count = 0
    affected_rows = 0
    for claim in kernel.CLAIMS:
        for fold_id in kernel.FOLDS:
            cutoff = kernel.FOLD_TRAINING_CUTOFFS[fold_id]
            training = []
            for origin in kernel._training_origins(fold_id):
                outcome = outcomes[(claim, origin.isoformat())]
                if outcome is not None and outcome.resolution_cutoff <= cutoff:
                    training.append(outcome.label)
            zeros = training.count(0)
            ones = training.count(1)
            valid = zeros >= kernel.MIN_CLASS and ones >= kernel.MIN_CLASS
            resolved_oos = sum(
                1 for observed_fold, origin in kernel.OUTER_ORIGINS
                if observed_fold == fold_id and outcomes[(claim, origin)] is not None
            )
            affected = 0 if valid else resolved_oos * len(kernel.CANDIDATES)
            valid_count += int(valid)
            affected_rows += affected
            rows.append({
                "affected_candidate_cell_rows": affected,
                "claim": claim,
                "climatology_valid": valid,
                "fold_id": fold_id,
                "resolved_oos_count": resolved_oos,
                "resolved_training_count": len(training),
                "training_one_count": ones,
                "training_zero_count": zeros,
            })
    return {
        "affected_candidate_cell_rows": affected_rows,
        "invalid_claim_fold_count": len(rows) - valid_count,
        "rows": rows,
        "valid_claim_fold_count": valid_count,
    }


def _validate_coverage(coverage: Mapping[str, object]) -> None:
    keys = {"affected_candidate_cell_rows", "invalid_claim_fold_count", "rows", "valid_claim_fold_count"}
    if not isinstance(coverage, Mapping) or set(coverage) != keys or not isinstance(coverage["rows"], list):
        raise PMO1ClimatologyDiagnosticError("coverage schema differs")
    rows = coverage["rows"]
    expected = [(claim, fold) for claim in kernel.CLAIMS for fold in kernel.FOLDS]
    if len(rows) != len(expected):
        raise PMO1ClimatologyDiagnosticError("coverage row cardinality differs")
    affected_total = 0
    valid_total = 0
    row_keys = {"affected_candidate_cell_rows", "claim", "climatology_valid", "fold_id", "resolved_oos_count", "resolved_training_count", "training_one_count", "training_zero_count"}
    for row, identity in zip(rows, expected):
        if not isinstance(row, Mapping) or set(row) != row_keys or (row["claim"], row["fold_id"]) != identity or type(row["climatology_valid"]) is not bool:
            raise PMO1ClimatologyDiagnosticError("coverage row schema differs")
        counts = [row[key] for key in ("affected_candidate_cell_rows", "resolved_oos_count", "resolved_training_count", "training_one_count", "training_zero_count")]
        if any(type(value) is not int or value < 0 for value in counts):
            raise PMO1ClimatologyDiagnosticError("coverage count type differs")
        affected, resolved_oos, resolved_training, ones, zeros = counts
        valid = zeros >= kernel.MIN_CLASS and ones >= kernel.MIN_CLASS
        if resolved_oos > 24 or resolved_training != zeros + ones or row["climatology_valid"] is not valid or affected != (0 if valid else resolved_oos * len(kernel.CANDIDATES)):
            raise PMO1ClimatologyDiagnosticError("coverage count invariant differs")
        affected_total += affected
        valid_total += int(valid)
    totals = [coverage[key] for key in ("affected_candidate_cell_rows", "invalid_claim_fold_count", "valid_claim_fold_count")]
    if any(type(value) is not int or value < 0 for value in totals) or totals != [affected_total, len(rows) - valid_total, valid_total]:
        raise PMO1ClimatologyDiagnosticError("coverage totals differ")


def public_receipt(coverage: Mapping[str, object]) -> dict[str, object]:
    _validate_coverage(coverage)
    return {
        "artifact": "PMO1_phase_A_v3_climatology_coverage_diagnostic_public_receipt",
        "authority": {"allocation": False, "calibration": False, "deployment": False, "orders": False, "selection": False, "trades": False},
        "contract_observation": "class_floor_failure_requires_explicit_successor_adjudication_before_scoring",
        "coverage": dict(coverage),
        "input_sha256": SNAPSHOT_SHA256,
        "owner_profile_id": OWNER_PROFILE_ID,
        "schema_version": "1.0",
        "status": "aggregate_diagnostic_complete_no_research_admission",
    }


def validate_public_authority() -> None:
    for path, digest in (
        (REQUEST, REQUEST_SHA256),
        (REQUEST_REVIEW, REQUEST_REVIEW_SHA256),
        (TERMINAL_RECEIPT, TERMINAL_RECEIPT_SHA256),
        (TERMINAL_REVIEW, TERMINAL_REVIEW_SHA256),
    ):
        runner.read_bound(path, mode=0o644, maximum=33554432, expected_sha256=digest)
    acceptance_raw = runner.read_bound(OWNER_ACCEPTANCE, mode=0o644, maximum=33554432)
    acceptance = runner.parse_canonical(acceptance_raw)
    expected = {
        "accepted_request": {"path": runner.relative_path(REQUEST), "sha256": REQUEST_SHA256},
        "accepted_review": {"path": runner.relative_path(REQUEST_REVIEW), "sha256": REQUEST_REVIEW_SHA256},
        "artifact": "PMO1_phase_A_v3_climatology_coverage_diagnostic_owner_acceptance",
        "authority": {"allocation": False, "calibration": False, "deployment": False, "diagnostic_execution": False, "implementation": True, "orders": False, "private_value_access": False, "selection": False, "synthetic_adversarial_testing": True, "trades": False},
        "owner_profile_id": OWNER_PROFILE_ID,
        "schema_version": "1.0",
        "status": "accepted_for_implementation_testing_and_independent_review_only",
    }
    if acceptance != expected:
        raise PMO1ClimatologyDiagnosticError("owner acceptance differs")


def implementation_files() -> dict[str, str]:
    return {runner.relative_path(path): runner.hash_file(path, mode=0o644) for path in IMPLEMENTATION_PATHS}


def require_implementation_review(files: Mapping[str, str]) -> str:
    raw = runner.read_bound(IMPLEMENTATION_REVIEW, mode=0o644, maximum=33554432)
    review = runner.parse_canonical(raw)
    expected = {
        "artifact": "PMO1_phase_A_v3_climatology_coverage_diagnostic_implementation_independent_review",
        "authority": "review_only_no_diagnostic_execution_private_value_calibration_selection_or_investment_actions",
        "findings": [],
        "governing_hashes": {"owner_acceptance": runner.hash_file(OWNER_ACCEPTANCE, mode=0o644), "request": REQUEST_SHA256, "request_review": REQUEST_REVIEW_SHA256, "terminal_receipt": TERMINAL_RECEIPT_SHA256, "terminal_review": TERMINAL_REVIEW_SHA256},
        "reviewed_files": {key: files[key] for key in sorted(files)},
        "reviewer": {"identity": "independent_codex_reviewer", "independent_from_implementation": True, "no_files_modified": True, "private_value_accessed": False, "runner_or_diagnostic_executed": False},
        "schema_version": "1.0",
        "severity_counts": {"P0": 0, "P1": 0, "P2": 0, "P3": 0},
        "test_evidence": {"passed": 0, "synthetic_only": True},
        "verified": {"aggregate_only_output": True, "exact_fold_eligibility": True, "no_feature_access": True, "no_private_execution": True, "no_selection_or_adjudication": True, "snapshot_hash_bound": True},
        "verdict": "pass_for_separate_owner_decision_on_one_bounded_diagnostic_run_only",
    }
    if not isinstance(review, Mapping) or not isinstance(review.get("test_evidence"), Mapping):
        raise PMO1ClimatologyDiagnosticError("implementation review schema differs")
    evidence = review["test_evidence"]
    if set(evidence) != {"passed", "synthetic_only"} or type(evidence["passed"]) is not int or evidence["passed"] <= 0 or evidence["synthetic_only"] is not True:
        raise PMO1ClimatologyDiagnosticError("implementation review test evidence differs")
    expected["test_evidence"] = dict(evidence)
    if review != expected:
        raise PMO1ClimatologyDiagnosticError("implementation review differs")
    return runner.sha256(raw)


def require_execution_authorization(implementation_review_sha: str) -> str:
    raw = runner.read_bound(EXECUTION_AUTHORIZATION, mode=0o644, maximum=33554432)
    authorization = runner.parse_canonical(raw)
    expected = {
        "artifact": "PMO1_phase_A_v3_climatology_coverage_diagnostic_one_run_owner_authorization",
        "authority": {"allocation": False, "calibration": False, "deployment": False, "diagnostic_one_run": True, "orders": False, "private_snapshot_access": True, "selection": False, "trades": False, "v3_retry": False},
        "bound_hashes": {"implementation_review": implementation_review_sha, "snapshot": SNAPSHOT_SHA256, "terminal_receipt": TERMINAL_RECEIPT_SHA256, "terminal_review": TERMINAL_REVIEW_SHA256},
        "owner_profile_id": OWNER_PROFILE_ID,
        "schema_version": "1.0",
        "status": "accepted_for_exactly_one_aggregate_diagnostic_run_only",
    }
    if authorization != expected:
        raise PMO1ClimatologyDiagnosticError("execution authorization differs")
    return runner.sha256(raw)


def consume_one_run_authority(implementation_review_sha: str, execution_authorization_sha: str) -> None:
    marker = {
        "artifact": "PMO1_phase_A_v3_climatology_coverage_diagnostic_consumed_authority",
        "execution_authorization_sha256": execution_authorization_sha,
        "implementation_review_sha256": implementation_review_sha,
        "owner_profile_id": OWNER_PROFILE_ID,
        "schema_version": "1.0",
        "snapshot_sha256": SNAPSHOT_SHA256,
        "status": "attempt_consumed_before_private_access",
    }
    try:
        runner._write_exclusive(ATTEMPT_MARKER, runner.canonical_bytes(marker))
        runner._fsync_parent(ATTEMPT_MARKER)
    except FileExistsError as exc:
        raise PMO1ClimatologyDiagnosticError("diagnostic authority already consumed") from exc


def main() -> int:
    validate_public_authority()
    files = implementation_files()
    implementation_review_sha = require_implementation_review(files)
    execution_authorization_sha = require_execution_authorization(implementation_review_sha)
    if os.path.lexists(OUTPUT) or os.path.lexists(PENDING):
        raise PMO1ClimatologyDiagnosticError("diagnostic output already exists")
    consume_one_run_authority(implementation_review_sha, execution_authorization_sha)
    snapshot = runner.read_bound(SNAPSHOT, mode=0o600, maximum=SNAPSHOT_BYTES, expected_size=SNAPSHOT_BYTES, expected_sha256=SNAPSHOT_SHA256)
    outcomes = runner.outcomes_from_snapshot(snapshot, SOURCE_ATTEMPT_ID)
    raw = runner.canonical_bytes(public_receipt(coverage_from_outcomes(outcomes)))
    runner.publish_no_replace(PENDING, OUTPUT, raw)
    return 0


__all__ = ["PMO1ClimatologyDiagnosticError", "consume_one_run_authority", "coverage_from_outcomes", "implementation_files", "main", "public_receipt", "require_execution_authorization", "require_implementation_review", "validate_public_authority"]

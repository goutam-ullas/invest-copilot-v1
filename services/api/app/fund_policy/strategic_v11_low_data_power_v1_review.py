"""Strict validator for the independent strategic v11 low-data power review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
REVIEW_PATH = Path("docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-independent-review-2026-08-08.json")
CANONICAL_REVIEW_SHA256 = "b670fdf45cea09968bc81f1f363584c982f36a916d50d579320be6cb598e2500"
EXPECTED_BINDINGS = {
    "protocol": ("docs/fund/stage4-strategic-v11-low-data-power-protocol-v1-2026-08-08.json", "432e47db8a0e7d3b70344e8df8b391e0e8b12a7a4a1b734c6b7b6a94108d8c02"),
    "implementation": ("services/api/app/fund_policy/strategic_v11_low_data_power_v1.py", "0b9f08e84d1dd022f52ad413a6b73b2e2b55f3c0b23fa70315fcdcb970043888"),
    "tests": ("services/api/tests/test_strategic_v11_low_data_power_v1.py", "004b3e93c41b024a415298c15e0899bb2bf0c8fde9307642d6f3d0104368126c"),
}


class StrategicV11LowDataPowerReviewError(ValueError):
    """Raised when the independent review or a reviewed binding differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicV11LowDataPowerReviewError(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        _require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _load(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="ascii"), object_pairs_hook=_strict_object)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StrategicV11LowDataPowerReviewError("review is not strict ASCII JSON") from exc
    _require(isinstance(payload, dict), "review must be an object")
    return payload


def validate_strategic_v11_low_data_power_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    require_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical_path = repo_root / REVIEW_PATH
    _require(canonical_path.is_file() and not canonical_path.is_symlink(), "canonical review missing or unsafe")
    _require(_sha256(canonical_path) == CANONICAL_REVIEW_SHA256, "canonical review hash differs")
    canonical = _load(canonical_path)
    if require_canonical:
        _require(dict(payload) == canonical, "review differs from canonical content")
    expected_identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_v11_low_data_power_protocol_v1_independent_review",
        "review_version": "strategic-v11-low-data-power-protocol-v1-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_exact_package_rejected_capacity_and_full_execution_closed",
        "additive_review_only": True,
    }
    _require(all(payload.get(key) == value for key, value in expected_identity.items()), "review identity differs")
    findings = payload.get("findings")
    expected_findings = [
        "F01_calibration_evaluation_split_and_replay_inventory_are_not_enforced",
        "F02_DGP_minimum_effects_do_not_identify_the_claimed_decision",
        "F03_stability_selection_frequencies_are_global_modes_not_paired_agreement",
        "F04_single_fold_contribution_metric_is_algebraically_degenerate",
        "F05_stability_pairing_and_provenance_are_not_authenticated",
        "F06_calibration_invalid_replication_floor_is_missing",
        "F07_capacity_review_authorization_is_forgeable",
        "F08_capacity_measurements_and_restart_evidence_are_not_decision_grade",
    ]
    _require(isinstance(findings, Mapping) and list(findings) == expected_findings, "finding registry differs")
    _require([item.get("severity") for item in findings.values()] == ["P1"] * 7 + ["P2"], "finding severities differ")
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 7, "P2": 1, "P3": 0}, "severity counts differ")
    verdict = payload.get("verdict")
    _require(isinstance(verdict, Mapping), "verdict missing")
    for key in (
        "exact_package_accepted", "capacity_pilot_execution_authorized",
        "synthetic_power_execution_authorized", "full_112000_replay_execution_authorized",
        "power_stability_or_capacity_conclusion_authorized",
        "empirical_use_inference_or_admission_authorized",
        "allocation_order_or_trading_authority_granted",
    ):
        _require(verdict.get(key) is False, f"authority opened: {key}")
    _require(verdict.get("acceptance_rule_applied") == "P1_findings_reject_exact_package_and_keep_capacity_pilot_closed", "acceptance rule differs")
    boundary = payload.get("review_boundary", {})
    for key in (
        "reviewed_package_files_edited", "capacity_pilot_run",
        "full_or_partial_power_simulations_run", "synthetic_tournament_replays_run",
        "outcome_price_NAV_FX_real_return_or_account_values_accessed",
        "provider_or_database_data_accessed", "allocation_order_or_trade_authority_exercised",
    ):
        _require(boundary.get(key) is False, f"review boundary opened: {key}")
    authority = payload.get("preserved_authority", {})
    _require(authority.get("focused_results_blind_review_tests_only") is True, "review-test authority missing")
    _require(all(value is False for key, value in authority.items() if key != "focused_results_blind_review_tests_only"), "preserved authority differs")
    bindings = payload.get("bindings")
    _require(isinstance(bindings, Mapping) and set(bindings) == set(EXPECTED_BINDINGS), "bindings differ")
    if verify_bound_files:
        for key, (relative, digest) in EXPECTED_BINDINGS.items():
            _require(bindings[key] == {"path": relative, "sha256": digest, "role": "reviewed_exact_bytes"}, f"binding differs: {key}")
            target = repo_root / relative
            _require(target.is_file() and not target.is_symlink() and _sha256(target) == digest, f"bound bytes differ: {key}")
    return dict(payload)


def load_and_validate_strategic_v11_low_data_power_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    path = repo_root / REVIEW_PATH
    payload = _load(path)
    validate_strategic_v11_low_data_power_review(payload, repo_root=repo_root)
    return {
        "valid": True,
        "verdict": "rejected",
        "P0_findings": 0,
        "P1_findings": 7,
        "P2_findings": 1,
        "capacity_pilot_authorized": False,
        "full_power_execution_authorized": False,
        "empirical_authority": False,
        "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_REVIEW_SHA256", "EXPECTED_BINDINGS", "REPO_ROOT", "REVIEW_PATH",
    "StrategicV11LowDataPowerReviewError",
    "load_and_validate_strategic_v11_low_data_power_review",
    "validate_strategic_v11_low_data_power_review",
]

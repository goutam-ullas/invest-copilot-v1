"""Strict validator for the independent strategic v11 low-data power v3 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
REVIEW_PATH = Path("docs/fund/stage4-strategic-v11-low-data-power-protocol-v3-independent-review-2026-08-08.json")
CANONICAL_REVIEW_SHA256 = "86dbb2581a245a37241940b7741b04f04bfe197b36c5889c47c2e9bd56ee77df"
EXPECTED_BINDINGS = {
    "protocol": ("docs/fund/stage4-strategic-v11-low-data-power-protocol-v3-2026-08-08.json", "ef6a05cd9fe999b0085e3de110aa8415ead7dd932255a0df8e7dc74132c7050b"),
    "implementation": ("services/api/app/fund_policy/strategic_v11_low_data_power_v3.py", "21a7c99b7d95e6cace4e36d3769bfade072903ab0e74af32d87a96e00fddf90b"),
    "tests": ("services/api/tests/test_strategic_v11_low_data_power_v3.py", "85f13acb76942a0f3ba902a53fa694dfd913b5a8bfb107dbced11c16f0da84c6"),
}


class StrategicV11LowDataPowerV3ReviewError(ValueError):
    """Raised when the exact v3 review or a package binding differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicV11LowDataPowerV3ReviewError(message)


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
        raise StrategicV11LowDataPowerV3ReviewError("review is not strict ASCII JSON") from exc
    _require(isinstance(payload, dict), "review must be an object")
    return payload


def validate_strategic_v11_low_data_power_v3_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    require_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical_path = repo_root / REVIEW_PATH
    _require(canonical_path.is_file() and not canonical_path.is_symlink(), "canonical v3 review missing or unsafe")
    _require(_sha256(canonical_path) == CANONICAL_REVIEW_SHA256, "canonical v3 review hash differs")
    canonical = _load(canonical_path)
    if require_canonical:
        _require(dict(payload) == canonical, "v3 review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_v11_low_data_power_protocol_v3_independent_review",
        "review_version": "strategic-v11-low-data-power-v3-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_exact_v3_rejected_capacity_and_full_execution_closed",
        "additive_review_only": True,
    }
    _require(all(payload.get(key) == value for key, value in identity.items()), "v3 review identity differs")
    expected_findings = [
        "F01_all_45_oracle_rows_do_not_use_exact_v11_family_semantics",
        "F02_minimum_boundary_certificates_inherit_the_nonexact_oracle_and_lack_numerical_error_bounds",
        "F03_trusted_provenance_does_not_reconstruct_execution",
        "F04_calibration_inventory_and_invalid_replay_statistics_are_not_exact",
        "F05_evaluation_statistics_are_not_bound_to_the_global_manifest",
        "F06_global_fold_and_validity_evidence_is_incomplete",
        "F07_non_executable_review_gate_is_not_a_strict_review_schema",
        "F08_signed_checkpoint_chain_is_truncatable_and_does_not_prove_restart_completion",
        "F09_total_timing_RSS_and_exit_status_are_signed_assertions_not_measured_evidence",
    ]
    findings = payload.get("findings")
    _require(isinstance(findings, Mapping) and list(findings) == expected_findings, "v3 finding registry differs")
    _require(all(item.get("severity") == "P1" for item in findings.values()), "v3 finding severities differ")
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 9, "P2": 0, "P3": 0}, "v3 severity counts differ")
    verdict = payload.get("verdict", {})
    for key in (
        "exact_package_accepted", "capacity_pilot_execution_authorized",
        "synthetic_power_execution_authorized", "full_112000_replay_execution_authorized",
        "power_stability_or_capacity_conclusion_authorized",
        "empirical_use_inference_or_admission_authorized",
        "allocation_order_or_trading_authority_granted",
    ):
        _require(verdict.get(key) is False, f"v3 authority opened: {key}")
    _require(verdict.get("acceptance_rule_applied") == "P1_findings_reject_exact_v3_and_keep_capacity_pilot_closed", "v3 acceptance rule differs")
    boundary = payload.get("review_boundary", {})
    for key in (
        "reviewed_package_files_edited", "capacity_pilot_run",
        "full_or_partial_power_or_stability_simulations_run", "synthetic_tournament_replays_run",
        "real_outcome_price_NAV_FX_account_or_database_values_accessed",
        "allocation_order_or_trade_authority_exercised",
    ):
        _require(boundary.get(key) is False, f"v3 review boundary opened: {key}")
    authority = payload.get("preserved_authority", {})
    _require(authority.get("focused_results_blind_review_tests_only") is True, "review-test authority missing")
    _require(all(value is False for key, value in authority.items() if key != "focused_results_blind_review_tests_only"), "v3 preserved authority differs")
    bindings = payload.get("bindings")
    _require(isinstance(bindings, Mapping) and set(bindings) == set(EXPECTED_BINDINGS), "v3 bindings differ")
    if verify_bound_files:
        for key, (relative, digest) in EXPECTED_BINDINGS.items():
            _require(bindings[key] == {"path": relative, "sha256": digest, "role": "reviewed_exact_bytes"}, f"v3 binding differs: {key}")
            target = repo_root / relative
            _require(target.is_file() and not target.is_symlink() and _sha256(target) == digest, f"v3 bound bytes differ: {key}")
    return dict(payload)


def load_and_validate_strategic_v11_low_data_power_v3_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    payload = _load(repo_root / REVIEW_PATH)
    validate_strategic_v11_low_data_power_v3_review(payload, repo_root=repo_root)
    return {
        "valid": True, "verdict": "rejected", "P0_findings": 0,
        "P1_findings": 9, "P2_findings": 0,
        "capacity_pilot_authorized": False,
        "full_power_execution_authorized": False,
        "empirical_authority": False, "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_REVIEW_SHA256", "EXPECTED_BINDINGS", "REPO_ROOT", "REVIEW_PATH",
    "StrategicV11LowDataPowerV3ReviewError",
    "load_and_validate_strategic_v11_low_data_power_v3_review",
    "validate_strategic_v11_low_data_power_v3_review",
]

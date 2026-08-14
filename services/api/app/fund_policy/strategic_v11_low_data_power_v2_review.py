"""Strict validator for the independent strategic v11 low-data power v2 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
REVIEW_PATH = Path("docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-independent-review-2026-08-08.json")
CANONICAL_REVIEW_SHA256 = "34673f81d0f17f3a7bf27f09649b6861c24c21efa66ce551a4fa5bfdea16e655"
EXPECTED_BINDINGS = {
    "protocol": ("docs/fund/stage4-strategic-v11-low-data-power-protocol-v2-2026-08-08.json", "523189d219a09f57025cb52269993c2cc35a612b8bdea03d3a97f3aeea75ffb3"),
    "implementation": ("services/api/app/fund_policy/strategic_v11_low_data_power_v2.py", "a921084f3d41cb265d59dfb7dbe9b5c330012e1a9476dd1e6eff77ffc978e95b"),
    "tests": ("services/api/tests/test_strategic_v11_low_data_power_v2.py", "2477c3dac8ff9e59721a933349427fa2174fb0caafa40b4058498cab855b904f"),
}


class StrategicV11LowDataPowerV2ReviewError(ValueError):
    """Raised when the exact v2 review or a package binding differs."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicV11LowDataPowerV2ReviewError(message)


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
        raise StrategicV11LowDataPowerV2ReviewError("review is not strict ASCII JSON") from exc
    _require(isinstance(payload, dict), "review must be an object")
    return payload


def validate_strategic_v11_low_data_power_v2_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT,
    require_canonical: bool = True, verify_bound_files: bool = True,
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "review must be an object")
    canonical_path = repo_root / REVIEW_PATH
    _require(canonical_path.is_file() and not canonical_path.is_symlink(), "canonical v2 review missing or unsafe")
    _require(_sha256(canonical_path) == CANONICAL_REVIEW_SHA256, "canonical v2 review hash differs")
    canonical = _load(canonical_path)
    if require_canonical:
        _require(dict(payload) == canonical, "v2 review differs from canonical content")
    identity = {
        "schema_version": "1.0",
        "artifact": "stage4_strategic_v11_low_data_power_protocol_v2_independent_review",
        "review_version": "strategic-v11-low-data-power-v2-review:v1",
        "as_of_date": "2026-08-08",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "independent_review_complete_exact_v2_rejected_capacity_and_full_execution_closed",
        "additive_review_only": True,
    }
    _require(all(payload.get(key) == value for key, value in identity.items()), "v2 review identity differs")
    expected_findings = [
        "F01_population_oracle_identification_excludes_most_of_the_45_configuration_inventory",
        "F02_minimum_effect_is_a_named_point_not_an_identified_minimum",
        "F03_executor_provenance_is_self_asserted",
        "F04_selection_adjusted_FWER_result_is_not_bound_to_calibration_statistics",
        "F05_stability_provenance_and_path_completeness_are_incomplete",
        "F06_validator_hash_before_import_has_a_path_reopen_race",
        "F07_checkpoint_restart_and_capacity_measurements_are_not_authoritative",
        "F08_worker_memory_and_exit_metrics_are_not_the_declared_process_evidence",
    ]
    findings = payload.get("findings")
    _require(isinstance(findings, Mapping) and list(findings) == expected_findings, "v2 finding registry differs")
    _require([item.get("severity") for item in findings.values()] == ["P1"] * 7 + ["P2"], "v2 finding severities differ")
    _require(payload.get("severity_counts") == {"P0": 0, "P1": 7, "P2": 1, "P3": 0}, "v2 severity counts differ")
    observations = payload.get("oracle_observations", {})
    _require([observations.get(f"A{index}_valid_rows_of_45") for index in range(1, 5)] == [5, 3, 3, 3], "oracle observations differ")
    verdict = payload.get("verdict", {})
    for key in (
        "exact_package_accepted", "capacity_pilot_execution_authorized",
        "synthetic_power_execution_authorized", "full_112000_replay_execution_authorized",
        "power_stability_or_capacity_conclusion_authorized",
        "empirical_use_inference_or_admission_authorized",
        "allocation_order_or_trading_authority_granted",
    ):
        _require(verdict.get(key) is False, f"v2 authority opened: {key}")
    _require(verdict.get("acceptance_rule_applied") == "P1_findings_reject_exact_v2_and_keep_capacity_pilot_closed", "v2 acceptance rule differs")
    boundary = payload.get("review_boundary", {})
    for key in (
        "reviewed_package_files_edited", "capacity_pilot_run",
        "full_or_partial_power_or_stability_simulations_run", "synthetic_tournament_replays_run",
        "real_outcome_price_NAV_FX_account_or_database_values_accessed",
        "allocation_order_or_trade_authority_exercised",
    ):
        _require(boundary.get(key) is False, f"v2 review boundary opened: {key}")
    authority = payload.get("preserved_authority", {})
    _require(authority.get("focused_results_blind_review_tests_only") is True, "review-test authority missing")
    _require(all(value is False for key, value in authority.items() if key != "focused_results_blind_review_tests_only"), "v2 preserved authority differs")
    bindings = payload.get("bindings")
    _require(isinstance(bindings, Mapping) and set(bindings) == set(EXPECTED_BINDINGS), "v2 bindings differ")
    if verify_bound_files:
        for key, (relative, digest) in EXPECTED_BINDINGS.items():
            _require(bindings[key] == {"path": relative, "sha256": digest, "role": "reviewed_exact_bytes"}, f"v2 binding differs: {key}")
            target = repo_root / relative
            _require(target.is_file() and not target.is_symlink() and _sha256(target) == digest, f"v2 bound bytes differ: {key}")
    return dict(payload)


def load_and_validate_strategic_v11_low_data_power_v2_review(*, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    payload = _load(repo_root / REVIEW_PATH)
    validate_strategic_v11_low_data_power_v2_review(payload, repo_root=repo_root)
    return {
        "valid": True, "verdict": "rejected", "P0_findings": 0,
        "P1_findings": 7, "P2_findings": 1,
        "capacity_pilot_authorized": False,
        "full_power_execution_authorized": False,
        "empirical_authority": False, "trades_authorized": False,
    }


__all__ = [
    "CANONICAL_REVIEW_SHA256", "EXPECTED_BINDINGS", "REPO_ROOT", "REVIEW_PATH",
    "StrategicV11LowDataPowerV2ReviewError",
    "load_and_validate_strategic_v11_low_data_power_v2_review",
    "validate_strategic_v11_low_data_power_v2_review",
]

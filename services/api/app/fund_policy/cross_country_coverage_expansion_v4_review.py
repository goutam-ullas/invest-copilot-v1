"""Strict validation for the additive cross-country expansion v4 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-cross-country-coverage-expansion-v4-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "a72670c80189683eb07219211ac0f2c265edb1a06824243f519ab9ffffb599c6"

IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_cross_country_coverage_expansion_v4_independent_review",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "status": "independent_review_complete_v4_rejected_as_accepted_unpopulated_requirements_foundation",
    "purpose": "preserve_v4_unchanged_while_recording_results_blind_adversarial_rejection_of_self_authenticating_completion_evidence_and_successor_requirements",
    "additive_review_only": True,
}
EXPECTED_BINDINGS = {
    "reviewed_v4_json": ("docs/fund/stage3-cross-country-coverage-expansion-contract-v4-2026-08-07.json", "2f2c79120b7af0d586bfb7a1b650478774bf20a080a63f5c02a8818ea0092e7d", "reviewed_unpopulated_v4_candidate_preserved_unchanged"),
    "reviewed_v4_validator": ("services/api/app/fund_policy/cross_country_coverage_expansion_v4.py", "4c43ffd589bf5b3e10a9b99b8278df1ca310ddd37017296726a7fa97431b18d2", "reviewed_v4_expansion_evidence_and_completion_surface"),
    "reviewed_v4_tests": ("services/api/tests/test_cross_country_coverage_expansion_v4.py", "041c1e34bd6c6b058d355c21c04e25abd6cd680de7b4c645de5a5903a2ad839c", "reviewed_v4_mutation_and_completion_tests"),
    "v3_independent_review": ("docs/fund/stage3-cross-country-coverage-expansion-v3-independent-review-2026-08-07.json", "132bee10c28fe6a8d8cb52e9550c73608a510dfc8b76c8abb45b70aade3eb78b", "governing_v4_remediation_requirements"),
    "pit_v7_independent_review": ("docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-independent-review-2026-08-07.json", "6f42efb093ddd528fb49a1597cfa51ea40435f8a2949c7be49f10d9943bc4603", "bound_feature_predecessor_rejection"),
    "fold_v3_independent_review": ("docs/fund/stage3-stage4-calendar-fold-contract-v3-independent-review-2026-08-07.json", "ae3d2fa73cd87caa4a123f249dcd80e23c889c1606ecef262d9d8849540364c9", "bound_fold_predecessor_rejection"),
    "pit_v8_candidate": ("docs/fund/stage3-pit-v8-process-trust-feature-foundation-2026-08-07.json", "2f10692b07c5f646cff415752c460b6fffff372f84fa492032b3f865be0b1fc1", "pending_feature_successor_candidate_not_authority"),
    "fold_v4_candidate": ("docs/fund/stage3-stage4-calendar-fold-contract-v4-2026-08-07.json", "3ca7c93b016470ca47799e8728570ee1cb494fd7869e79e1547856692fa4bf5b", "pending_fold_successor_candidate_not_authority"),
}
EXPECTED_BOUNDARY = {
    "source_scope": "bound_local_repository_artifacts_only",
    "reviewed_v4_modified": False,
    "synthetic_payloads_only": True,
    "web_or_external_access_performed": False,
    "provider_metadata_or_endpoints_accessed": False,
    "provider_or_series_values_accessed": False,
    "private_database_queried": False,
    "predictor_or_outcome_values_accessed": False,
    "quarantined_results_accessed": False,
    "vendor_contact_trial_or_purchase_performed": False,
    "calibration_allocation_order_or_trade_run": False,
    "files_outside_this_review_validator_and_tests_modified": False,
}
SECTION_HASHES = {
    "verdict": "f2a1852c8b49e5b481749cbe59e691be4379979582601fc9cba766e0c652be2b",
    "preserved_strengths": "8b6fddcc4df7537220ec5f0f2fb6ca7c07236433812c8654b934bac297b875ee",
    "ranked_findings": "a3b1610fde004a1c351a69c6fb462a876be46035bf3feaa1d83a72075fb9a3f5",
    "observed_adversarial_evidence": "1e164c4ee12ca98e155eef0e693d2082644ee9b6d2402f51d30f70cc51b278e1",
    "required_successor_contract": "805b8d595de43a06ffb79b86dd8df14396de92a6ca91175c374889a27add1f14",
    "completion_sequence": "f8e52ef7afe3874cd0b2967cf4a003eeeac00911b735f4191db90d1f4f6432c2",
    "authority": "4679456443db7bb89a701df62f327e74c0d72a691626d36b67b6c929e9d19b40",
}
FINDING_IDS = [
    "P1-CCEV4-001", "P1-CCEV4-002", "P1-CCEV4-003", "P1-CCEV4-004",
    "P1-CCEV4-005", "P2-CCEV4-006", "P2-CCEV4-007",
]
AUTHORITY_KEYS = [
    "this_review_owner_accepted", "v4_unpopulated_requirements_foundation_accepted",
    "v4_coverage_evidence_accepted", "successor_foundation_accepted",
    "metadata_population_authorized", "provider_metadata_access_authorized",
    "vendor_contact_or_trial_authorized", "vendor_purchase_authorized",
    "series_value_fetch_authorized", "private_database_access_authorized",
    "predictor_value_access_authorized", "outcome_value_access_authorized",
    "power_analysis_authorized", "calibration_authorized",
    "factor_or_sleeve_admission_authorized", "holdout_access_authorized",
    "allocation_authorized", "capital_deployment_authorized", "orders_authorized", "trades_authorized",
]


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _strict_equal(actual: Any, expected: Any, label: str) -> None:
    if type(actual) is not type(expected):
        raise ValueError(f"expansion v4 review {label} differs")
    if isinstance(expected, dict):
        if set(actual) != set(expected):
            raise ValueError(f"expansion v4 review {label} differs")
        for key, value in expected.items():
            _strict_equal(actual[key], value, label)
    elif isinstance(expected, list):
        if len(actual) != len(expected):
            raise ValueError(f"expansion v4 review {label} differs")
        for left, right in zip(actual, expected):
            _strict_equal(left, right, label)
    elif actual != expected:
        raise ValueError(f"expansion v4 review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("expansion v4 review bindings differ")
    root = repo_root.resolve()
    for name, (path_text, digest, role) in EXPECTED_BINDINGS.items():
        _strict_equal(bindings[name], {"path": path_text, "sha256": digest, "role": role}, f"binding {name}")
        relative = Path(path_text)
        candidate = repo_root / relative
        if relative.is_absolute() or ".." in relative.parts or candidate.is_symlink() or not candidate.is_file() or root not in candidate.resolve().parents:
            raise ValueError(f"expansion v4 review binding missing: {name}")
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != digest:
            raise ValueError(f"expansion v4 review binding changed: {name}")


def validate_cross_country_coverage_expansion_v4_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_top = {*IDENTITY, "bindings", "review_boundary", *SECTION_HASHES}
    if not isinstance(payload, Mapping) or set(payload) != expected_top:
        raise ValueError("expansion v4 review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("expansion v4 review differs from frozen content")
    _strict_equal({key: payload[key] for key in IDENTITY}, IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _strict_equal(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")
    for section, digest in SECTION_HASHES.items():
        if canonical_hash(payload[section]) != digest:
            raise ValueError(f"expansion v4 review {section} semantics differ")

    verdict = payload["verdict"]
    if verdict["accepted_as_unpopulated_requirements_foundation"] is not False or verdict["accepted_as_coverage_evidence"] is not False:
        raise ValueError("expansion v4 review rejection weakened")
    if verdict["deterministic_175_key_expansion_accepted"] is not True or verdict["metadata_population_may_start"] is not False:
        raise ValueError("expansion v4 review disposition weakened")
    strengths = payload["preserved_strengths"]
    arithmetic = ("predictor_key_count", "country_local_outcome_key_count", "global_outcome_key_count", "owner_bridge_key_count")
    if strengths["expected_key_count"] != 175 or sum(strengths[key] for key in arithmetic) != 175:
        raise ValueError("expansion v4 review preserved arithmetic differs")
    if strengths["empty_population_count"] != 0 or strengths["empty_missing_key_count"] != 175 or strengths["empty_coverage_complete"] is not False:
        raise ValueError("expansion v4 review empty-state conclusion differs")

    findings = payload["ranked_findings"]
    if [row.get("finding_id") for row in findings] != FINDING_IDS or [row.get("rank") for row in findings] != list(range(1, 8)):
        raise ValueError("expansion v4 review findings differ")
    if [row.get("severity") for row in findings] != ["P1"] * 5 + ["P2"] * 2:
        raise ValueError("expansion v4 review severities differ")
    attacks = payload["observed_adversarial_evidence"]
    if attacks["synthetic_expected_cell_count"] != 175 or attacks["forged_full_population_reported_complete"] is not True or attacks["forged_full_population_unresolved_key_count"] != 0:
        raise ValueError("expansion v4 review forged-grid evidence differs")
    for key in (
        "post_evidence_material_cell_mutation_remained_complete",
        "arbitrary_nonempty_legal_payload_remained_complete",
        "single_series_self_compatibility_remained_complete",
        "caller_forged_review_and_gap_records_remained_complete",
        "canonical_rebinding_attacks_against_scope_topology_policy_and_authority_rejected",
    ):
        if attacks[key] is not True:
            raise ValueError("expansion v4 review attack evidence weakened")
    if attacks["candidate_files_changed_for_attacks"] is not False:
        raise ValueError("expansion v4 review attack boundary differs")
    successor = payload["required_successor_contract"]
    if len(successor) != 11 or any(value is not True for value in successor.values()):
        raise ValueError("expansion v4 review successor requirements weakened")
    sequence = payload["completion_sequence"]
    if len(sequence) != 8 or sequence[0] != "preserve_v4_as_rejected_fail_closed_scaffold" or sequence[-1] != "only_then_consider_provider_value_power_model_or_allocation_authority":
        raise ValueError("expansion v4 review completion sequence differs")
    authority = payload["authority"]
    if list(authority) != AUTHORITY_KEYS or any(value is not False for value in authority.values()):
        raise ValueError("expansion v4 review authority differs")
    return {
        "valid": True,
        "classification": "additive_independent_review",
        "reviewed_candidate": "rejected_as_accepted_unpopulated_requirements_foundation",
        "reviewed_v4_preserved": True,
        "deterministic_expected_keys": 175,
        "findings": 7,
        "external_access_performed": False,
        "metadata_population_authorized": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_cross_country_coverage_expansion_v4_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_cross_country_coverage_expansion_v4_review(json.loads(path.read_text(encoding="ascii")))

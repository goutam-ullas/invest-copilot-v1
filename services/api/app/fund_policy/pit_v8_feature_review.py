"""Strict validator for the additive independent PIT v8 feature review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v8-process-trust-feature-foundation-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "5080a4b978a848f9378b458d1dd84d4de4efd10094acec22732652244722f7f2"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v8_process_trust_feature_foundation_independent_review",
    "review_version": "stage3-pit-v8-process-trust-feature-review:v1",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_v8_rejected_as_accepted_process_trust_feature_foundation",
    "purpose": "record_an_additive_exact_bundle_results_blind_adversarial_review_of_PIT_v8_without_mutating_v8_or_opening_any_data_model_or_investment_authority",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "pit_v8_contract": {"path": "docs/fund/stage3-pit-v8-process-trust-feature-foundation-2026-08-07.json", "sha256": "2f10692b07c5f646cff415752c460b6fffff372f84fa492032b3f865be0b1fc1", "role": "reviewed_v8_contract_unchanged"},
    "pit_v8_foundation": {"path": "services/api/app/fund_policy/pit_v8_feature_foundation.py", "sha256": "63eeea122481a4bf93a022dffa52097f14ac5dc08306baa3a0bed8871a598186", "role": "reviewed_v8_process_trust_feature_foundation_unchanged"},
    "pit_v8_tests": {"path": "services/api/tests/test_pit_v8_feature_foundation.py", "sha256": "7a5d6286b705a2ec17a5b62b85aa544740d2d6aa0da6129d7ff55d25760d2e0a", "role": "reviewed_v8_existing_adversarial_tests_unchanged"},
    "pit_v7_contract": {"path": "docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-2026-08-07.json", "sha256": "8ba781310a1cd2aa26cc61bb1cf16b209c1c45e3ff18b1e854b9a8cf8ea6f326", "role": "rebound_v8_declared_rejected_predecessor_contract"},
    "pit_v7_foundation": {"path": "services/api/app/fund_policy/pit_v7_feature_foundation.py", "sha256": "69bdb42327ef63943776ec67a8532832320b6d9bb0085e3bf0baef599575a382", "role": "rebound_v8_declared_rejected_predecessor_code"},
    "pit_v7_tests": {"path": "services/api/tests/test_pit_v7_feature_foundation.py", "sha256": "1a42ecf0ba6a60ec2bff7e1e37b5ec84cfe9a82461fb6232bdc1c1fe23064510", "role": "rebound_v8_declared_predecessor_attack_baseline"},
    "pit_v7_review": {"path": "docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-independent-review-2026-08-07.json", "sha256": "6f42efb093ddd528fb49a1597cfa51ea40435f8a2949c7be49f10d9943bc4603", "role": "rebound_v8_declared_rejection_and_threat_model"},
}

EXPECTED_BOUNDARY = {
    "source_scope": "exact_bound_files_metadata_only_fields_and_synthetic_in_memory_attacks",
    "real_predictor_values_accessed": False,
    "outcome_values_accessed": False,
    "database_rows_accessed": False,
    "provider_endpoints_accessed": False,
    "provider_series_values_fetched": False,
    "private_payload_bytes_accessed": False,
    "quarantined_results_accessed": False,
    "calibration_run": False,
    "backtest_run": False,
    "allocation_run": False,
    "reviewed_v8_files_edited": False,
    "synthetic_in_memory_attacks_run": True,
    "metadata_only_hashes_counts_and_statuses_read": True,
}

EXPECTED_BUNDLE_CLOSURE = {
    "v8_contract_code_and_tests_bound_by_this_review": True,
    "all_v8_declared_upstream_bindings_rebound_by_this_review": True,
    "all_bound_file_hashes_verified": True,
    "v8_itself_contains_a_mutual_binding_to_this_review": False,
    "review_closure_changes_v8_acceptance": False,
}

EXPECTED_VERDICT = {
    "v8_may_remain_as_non_authoritative_results_blind_synthetic_test_harness": True,
    "v8_accepted_as_process_trust_feature_foundation": False,
    "v8_same_process_adversarial_trust_boundary_accepted": False,
    "v8_production_dataset_consumption_accepted": False,
    "v8_predictor_value_access_accepted": False,
    "v8_model_or_calibration_use_accepted": False,
    "required_disposition": "build_a_successor_with_an_external_or_explicitly_narrowed_trust_boundary_authenticated_policy_content_reusable_transactional_dataset_handles_unambiguous_release_chronology_external_payload_provenance_and_exact_package_review_closure_then_obtain_new_independent_review",
}

EXPECTED_ATTACKS = {
    "module_exposed_factory_guard_minted_nominal_production_resolver": True,
    "reachable_resolver_slots_bypassed_replay_by_replacing_resolve_and_consume": True,
    "governed_policy_replaced_without_changing_declared_identity_and_contract_still_validated": True,
    "ten_year_stale_credit_observation_calculated_after_policy_replacement": "candidate_value_400",
    "same_release_sequence_with_different_availability_and_value": "accepted_later_value_900",
    "failed_revision_coverage_check_consumed_handle_before_later_valid_use": "later_valid_use_rejected_as_nonce_replay",
    "focused_and_adjacent_tests_passed_before_review_artifact": 164,
    "public_production_entry_point_remained_hard_disabled": True,
    "canonical_payload_row_correspondence_controls_passed": True,
    "all_v8_downstream_authorities_observed_closed": True,
}

EXPECTED_FINDING_IDS = {
    "P1": [
        "P1_same_process_trust_capability_forgeable_and_mutable",
        "P1_governed_policy_identity_not_authenticated",
        "P1_dataset_handle_lifetime_is_destructive_and_non_reusable",
        "P1_release_sequence_chronology_remains_ambiguous",
        "P1_v8_package_acceptance_closure_absent",
    ],
    "P2": ["P2_payload_correspondence_does_not_prove_external_authenticity"],
}

EXPECTED_FINDING_HASHES = {
    "P1_same_process_trust_capability_forgeable_and_mutable": "079fc4b51e32d74be97be048d479d8bd358420f1e2f183987c7d422ad5b9c24e",
    "P1_governed_policy_identity_not_authenticated": "4bd20a73fc0905d0a4ae841e0e36a2406bbe2f1361d7d1c238021ca6af7d5669",
    "P1_dataset_handle_lifetime_is_destructive_and_non_reusable": "a012e54ce3b38791cd58ba8956e7d5b7b6ff80422164f5f6ac50bd54c2e4ea7c",
    "P1_release_sequence_chronology_remains_ambiguous": "621906712b59f24ec2c8519f8253f4a8c820050cba675e0aa6a605a7b23af354",
    "P1_v8_package_acceptance_closure_absent": "f6ea519e76d9656c833b737b440c138aadfa526bd69ce3fe3f8228554b8cb45d",
    "P2_payload_correspondence_does_not_prove_external_authenticity": "10b6a71f852fbfed8fcdf0394aca85532e96d599f0b7d3fca2525a92811e6ea7",
}

REQUIRED_GATES = {
    "external_or_explicitly_narrowed_same_process_trust_boundary",
    "authenticated_immutable_governed_policy_content",
    "reusable_or_origin_bound_transactional_handle_lifecycle",
    "unambiguous_evidence_backed_release_chronology",
    "externally_authenticated_payload_manifest_registry_and_archive_provenance",
    "exact_successor_bundle_review_and_acceptance_closure",
}

EXPECTED_AUTHORITIES = {
    "v8_mutation_authorized_by_this_review": False,
    "foundation_contract_acceptance_authorized": False,
    "feature_contract_acceptance_authorized": False,
    "production_resolver_authorized": False,
    "production_dataset_consumption_authorized": False,
    "source_value_fetch_authorized": False,
    "predictor_value_access_authorized": False,
    "outcome_value_access_authorized": False,
    "model_specification_authorized": False,
    "calibration_authorized": False,
    "backtest_authorized": False,
    "live_prediction_authorized": False,
    "factor_or_model_admission_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}

EXPECTED_VERIFICATION = {
    "bound_artifact_hashes_verified": 7,
    "focused_and_adjacent_tests_passed_before_review_artifact": 164,
    "synthetic_attacks_used_only_in_memory_data": True,
    "v8_contract_code_and_tests_remain_byte_identical": True,
    "real_values_or_external_endpoints_used": False,
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _strict_equal(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(_strict_equal(actual[key], expected[key]) for key in expected)
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(_strict_equal(left, right) for left, right in zip(actual, expected))
    return actual == expected


def _require_exact(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"PIT v8 feature review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    _require_exact(bindings, EXPECTED_BINDINGS, "bindings")
    root = repo_root.resolve()
    for binding in bindings.values():
        relative = Path(binding["path"])
        path = repo_root / relative
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.is_symlink()
            or root not in path.resolve().parents
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]
        ):
            raise ValueError("PIT v8 feature review binding is missing or changed")


def _validate_findings(findings: Any) -> None:
    if not isinstance(findings, Mapping) or set(findings) != set(EXPECTED_FINDING_IDS):
        raise ValueError("PIT v8 feature review findings differ")
    fields = {"finding_id", "severity", "finding", "evidence", "required_remediation"}
    for severity, expected_ids in EXPECTED_FINDING_IDS.items():
        entries = findings[severity]
        if not isinstance(entries, list) or [item.get("finding_id") for item in entries] != expected_ids:
            raise ValueError(f"PIT v8 feature review {severity} finding registry differs")
        for item in entries:
            if set(item) != fields or item.get("severity") != severity:
                raise ValueError(f"PIT v8 feature review {severity} finding semantics differ")
            if canonical_hash(item) != EXPECTED_FINDING_HASHES[item["finding_id"]]:
                raise ValueError(f"PIT v8 feature review {severity} finding content differs")


def validate_pit_v8_feature_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "review_version", "as_of_date", "owner_profile_id",
        "reviewer", "status", "purpose", "additive_review_only", "bindings", "review_boundary",
        "exact_bundle_closure", "verdict", "synthetic_attack_evidence", "findings",
        "required_successor_gates", "preserved_authorities", "verification",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("PIT v8 feature review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v8 feature review differs from canonical content")
    _require_exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _require_exact(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")
    _require_exact(payload["exact_bundle_closure"], EXPECTED_BUNDLE_CLOSURE, "bundle closure")
    _require_exact(payload["verdict"], EXPECTED_VERDICT, "rejection verdict")
    _require_exact(payload["synthetic_attack_evidence"], EXPECTED_ATTACKS, "attack evidence")
    _validate_findings(payload["findings"])
    gates = payload["required_successor_gates"]
    if not isinstance(gates, Mapping) or set(gates) != REQUIRED_GATES or any(type(value) is not str or value != "required_unmet" for value in gates.values()):
        raise ValueError("PIT v8 feature review successor gates differ")
    _require_exact(payload["preserved_authorities"], EXPECTED_AUTHORITIES, "authorities")
    _require_exact(payload["verification"], EXPECTED_VERIFICATION, "verification")
    return {
        "valid": True,
        "verdict": "v8_rejected_as_accepted_process_trust_feature_foundation",
        "synthetic_only_status_preserved": True,
        "P1_findings": 5,
        "P2_findings": 1,
        "successor_gates_unmet": 6,
        "predictor_value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v8_feature_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v8_feature_review(json.loads(path.read_text(encoding="utf-8")))

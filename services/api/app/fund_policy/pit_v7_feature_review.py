"""Strict validator for the additive independent PIT v7 feature review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-independent-review-2026-08-07.json"
CANONICAL_SHA256 = "489c68349d0667058e18738c8174b0668286b322b51f47f36f86c53a39f8a2f8"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v7_trusted_manifest_feature_foundation_independent_review",
    "review_version": "stage3-pit-v7-trusted-feature-review:v1",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_v7_rejected_as_trusted_results_blind_feature_foundation",
    "purpose": "record_an_additive_exact_bundle_results_blind_adversarial_review_of_PIT_v7_without_mutating_v7_or_opening_any_data_model_or_investment_authority",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "pit_v7_contract": {"path": "docs/fund/stage3-pit-v7-trusted-manifest-feature-foundation-2026-08-07.json", "sha256": "8ba781310a1cd2aa26cc61bb1cf16b209c1c45e3ff18b1e854b9a8cf8ea6f326", "role": "reviewed_v7_contract_unchanged"},
    "pit_v7_foundation": {"path": "services/api/app/fund_policy/pit_v7_feature_foundation.py", "sha256": "69bdb42327ef63943776ec67a8532832320b6d9bb0085e3bf0baef599575a382", "role": "reviewed_v7_trusted_manifest_feature_foundation_unchanged"},
    "pit_v7_tests": {"path": "services/api/tests/test_pit_v7_feature_foundation.py", "sha256": "1a42ecf0ba6a60ec2bff7e1e37b5ec84cfe9a82461fb6232bdc1c1fe23064510", "role": "reviewed_v7_existing_adversarial_tests_unchanged"},
    "pit_v6_contract": {"path": "docs/fund/stage3-pit-v6-sealed-feature-adapter-2026-08-07.json", "sha256": "83c3aabe8cb4e5fdc3a8691426c4354f6b0176097638a4170d569ec44038bfc9", "role": "reviewed_rejected_predecessor_contract"},
    "pit_v6_adapter": {"path": "services/api/app/fund_policy/pit_v6_feature_adapter.py", "sha256": "38100fe110e9e86abde3c959df34326411c233d0ea4cc3426412d9668168f1db", "role": "reviewed_rejected_predecessor_code_semantics"},
    "pit_v6_tests": {"path": "services/api/tests/test_pit_v6_feature_adapter.py", "sha256": "fc32631d9fb803eab38e9f12337cbd093a8d1dd2131d714c6ef8051f3865c61a", "role": "reviewed_predecessor_attack_baseline"},
    "pit_v6_independent_review": {"path": "docs/fund/stage3-pit-v6-sealed-feature-adapter-independent-review-2026-08-07.json", "sha256": "f677d6ef1aeabf52b9060b0ef51dcb2ea6b83abfb33f38cc8a7e4fc84b33d471", "role": "reviewed_predecessor_rejection_and_v7_threat_model"},
    "successor_factor_binding_v3": {"path": "services/api/config/fund_factor_bindings/pilot_project_owner_personal_fund-successor-v3.json", "sha256": "ab1c46afea5ed2be5b4aa3db8e30e7264fe7509d07a2bc734c8e60d1f03db640", "role": "reviewed_series_identity_predecessor_without_admission_authority"},
    "vintage_foundation_status": {"path": "docs/fund/stage3-pit-vintage-foundation-status-2026-08-06.json", "sha256": "207b0fbd84a9190fa9cfbac717a18aa2dd7daedd496d5ee20ae5c10832dea34c", "role": "reviewed_current_manifest_inventory_and_closed_authority"},
    "macro_vintage_manifest": {"path": "services/api/app/fund_policy/macro_vintage_manifest.py", "sha256": "c0fc4f737e2660b9b097db0f5e249b3f3a52c2e4e1995111abb11c2c3d28bb5f", "role": "reviewed_upstream_manifest_semantics_requiring_a_process_owned_bridge"},
    "fred_vintage_ingestion": {"path": "services/api/app/fund_policy/fred_vintages.py", "sha256": "3c9231d26a0687e336faf745cd6c642713aa5740cd7cf9e8accebe2dbed4eebc", "role": "reviewed_upstream_date_and_revision_limitations"},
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
    "reviewed_v7_files_edited": False,
    "synthetic_in_memory_attacks_run": True,
    "metadata_only_hashes_counts_and_statuses_read": True,
}

EXPECTED_BUNDLE_CLOSURE = {
    "v7_contract_code_and_tests_bound_by_this_review": True,
    "all_v7_declared_upstream_bindings_rebound_by_this_review": True,
    "all_bound_file_hashes_verified": True,
    "v7_itself_contains_a_mutual_binding_to_this_review": False,
    "review_closure_changes_v7_acceptance": False,
}

EXPECTED_VERDICT = {
    "v7_may_remain_as_non_authoritative_synthetic_arithmetic_scaffold": True,
    "v7_accepted_as_trusted_results_blind_feature_foundation": False,
    "v7_trust_root_authentication_accepted": False,
    "v7_production_dataset_consumption_accepted": False,
    "v7_predictor_value_access_accepted": False,
    "v7_model_or_calibration_use_accepted": False,
    "required_disposition": "build_a_v8_successor_with_a_process_owned_non_caller_mutable_resolver_key_lifecycle_and_replay_controls_payload_to_row_provenance_governed_source_policies_complete_revision_chronology_and_exact_package_closure_then_obtain_new_independent_review",
}

EXPECTED_ATTACKS = {
    "caller_controlled_registered_subclass_with_forged_lineage_and_invalid_attestation": "accepted_by_v7",
    "direct_global_trusted_resolver_registry_injection": "accepted_by_v7",
    "trust_root_and_record_store_reachable_through_python_object_attributes": True,
    "same_key_and_fixture_replayed_across_distinct_stores_with_same_handle": True,
    "row_value_9999_linked_to_unrelated_payload_bytes": "candidate_calculated_as_999900",
    "maximum_staleness_one_million_days_with_2020_fixture_at_2030_origin": "four_candidates_calculated",
    "inverted_revision_coverage_interval": "accepted_by_v7",
    "row_and_payload_retrieval_dates_disagreed": "accepted_by_v7",
    "focused_and_adjacent_tests_passed_before_review_artifact": 108,
    "decimal_timezone_duplicate_future_and_current_semantic_rebind_controls_passed": True,
    "all_v7_downstream_authorities_observed_closed": True,
}

EXPECTED_FINDING_IDS = {
    "P1": [
        "P1_caller_forgeable_trust_boundary",
        "P1_key_secrecy_and_replay_controls_absent",
        "P1_payload_row_provenance_unproven",
        "P1_source_policies_self_authorized",
        "P1_revision_chronology_incomplete",
    ],
    "P2": [
        "P2_row_payload_retrieval_chronology_disconnected",
        "P2_v7_package_not_yet_hash_closed",
    ],
}

EXPECTED_FINDING_HASHES = {
    "P1_caller_forgeable_trust_boundary": "0b94fa3b7fa556e6e37206382045c21ee648185d21465f7d1636d9d9264b1374",
    "P1_key_secrecy_and_replay_controls_absent": "f633d050d7cadc596082288e3dd67fb7372b79c9577334585a0938f7efed2633",
    "P1_payload_row_provenance_unproven": "420f11da138bfe2fc04461f7381194672fa9c41203f27e671993fb3b593cfcf3",
    "P1_source_policies_self_authorized": "03957c2edbfb278b6975794adf7f73e992558ce373f23cd9294210bc62817998",
    "P1_revision_chronology_incomplete": "d39513123c4dc8b1872fc8a834056bd2d63b9708314c4913a8082ba8841eeb18",
    "P2_row_payload_retrieval_chronology_disconnected": "287620a3e323ad36d41c9674ef6af7983c6fa7de0ff65ead6fcc9f258e8ee703",
    "P2_v7_package_not_yet_hash_closed": "c66b55c356fa6e9112f7f913077289d2901d50fdf2d4fb8b5118106c4b99e4b7",
}

REQUIRED_GATES = {
    "process_owned_non_caller_mutable_resolver_and_trust_anchor",
    "key_lifecycle_rotation_revocation_replay_and_freshness_policy",
    "payload_to_row_and_governed_object_provenance",
    "governed_series_publication_staleness_and_missingness_policies",
    "ordered_evidence_backed_revision_release_and_retrieval_chronology",
    "exact_successor_bundle_review_and_acceptance_closure",
}

EXPECTED_AUTHORITIES = {
    "v7_mutation_authorized_by_this_review": False,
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
    "bound_artifact_hashes_verified": 11,
    "focused_and_adjacent_tests_passed_before_review_artifact": 108,
    "synthetic_attacks_used_only_in_memory_data": True,
    "v7_contract_code_and_tests_remain_byte_identical": True,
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
        raise ValueError(f"PIT v7 feature review {label} differs")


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
            raise ValueError("PIT v7 feature review binding is missing or changed")


def _validate_findings(findings: Any) -> None:
    if not isinstance(findings, Mapping) or set(findings) != set(EXPECTED_FINDING_IDS):
        raise ValueError("PIT v7 feature review findings differ")
    fields = {"finding_id", "severity", "finding", "evidence", "required_remediation"}
    for severity, expected_ids in EXPECTED_FINDING_IDS.items():
        entries = findings[severity]
        if not isinstance(entries, list) or [item.get("finding_id") for item in entries] != expected_ids:
            raise ValueError(f"PIT v7 feature review {severity} finding registry differs")
        for item in entries:
            if set(item) != fields or item.get("severity") != severity:
                raise ValueError(f"PIT v7 feature review {severity} finding semantics differ")
            if canonical_hash(item) != EXPECTED_FINDING_HASHES[item["finding_id"]]:
                raise ValueError(f"PIT v7 feature review {severity} finding content differs")


def validate_pit_v7_feature_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    fields = {
        "schema_version", "artifact", "review_version", "as_of_date", "owner_profile_id",
        "reviewer", "status", "purpose", "additive_review_only", "bindings", "review_boundary",
        "exact_bundle_closure", "verdict", "synthetic_attack_evidence", "findings",
        "required_successor_gates", "preserved_authorities", "verification",
    }
    if not isinstance(payload, Mapping) or set(payload) != fields:
        raise ValueError("PIT v7 feature review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v7 feature review differs from canonical content")
    _require_exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _require_exact(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")
    _require_exact(payload["exact_bundle_closure"], EXPECTED_BUNDLE_CLOSURE, "bundle closure")
    _require_exact(payload["verdict"], EXPECTED_VERDICT, "rejection verdict")
    _require_exact(payload["synthetic_attack_evidence"], EXPECTED_ATTACKS, "attack evidence")
    _validate_findings(payload["findings"])
    gates = payload["required_successor_gates"]
    if not isinstance(gates, Mapping) or set(gates) != REQUIRED_GATES or any(type(value) is not str or value != "required_unmet" for value in gates.values()):
        raise ValueError("PIT v7 feature review successor gates differ")
    _require_exact(payload["preserved_authorities"], EXPECTED_AUTHORITIES, "authorities")
    _require_exact(payload["verification"], EXPECTED_VERIFICATION, "verification")
    return {
        "valid": True,
        "verdict": "v7_rejected_as_trusted_results_blind_feature_foundation",
        "P1_findings": 5,
        "P2_findings": 2,
        "successor_gates_unmet": 6,
        "predictor_value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v7_feature_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    return validate_pit_v7_feature_review(json.loads(path.read_text(encoding="utf-8")))

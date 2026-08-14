"""Strict validator for the results-blind PIT v9 architecture contract.

This module implements no service, IPC client, resolver, parser, credential
handling, or data access. It validates the frozen architecture and its closed
authority state only.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / "docs/fund/stage3-pit-v9-external-trust-service-contract-2026-08-07.json"
CANONICAL_SHA256 = "d4193783c64d5bcf8e5e44a93324c85bb78c79f958c9ecd88c9491de411534c4"


def canonical_hash(value: Any) -> str:
    encoded = json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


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


EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v9_external_trust_service_contract",
    "contract_version": "stage3-pit-external-trust-service:v9-architecture-candidate",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "research_profile_id": "account_independent_v1",
    "status": "results_blind_architecture_contract_withheld_pending_deployment_attestation_penetration_review_and_independent_acceptance",
    "purpose": "specify_but_not_implement_an_external_OS_isolated_PIT_trust_service_that_remediates_the_rejected_v8_same_process_boundary_without_opening_any_data_model_or_investment_authority",
}

EXPECTED_BINDINGS = {
    "pit_v8_contract": {
        "path": "docs/fund/stage3-pit-v8-process-trust-feature-foundation-2026-08-07.json",
        "sha256": "2f10692b07c5f646cff415752c460b6fffff372f84fa492032b3f865be0b1fc1",
        "role": "rejected_predecessor_contract",
    },
    "pit_v8_foundation": {
        "path": "services/api/app/fund_policy/pit_v8_feature_foundation.py",
        "sha256": "63eeea122481a4bf93a022dffa52097f14ac5dc08306baa3a0bed8871a598186",
        "role": "rejected_predecessor_same_process_implementation",
    },
    "pit_v8_tests": {
        "path": "services/api/tests/test_pit_v8_feature_foundation.py",
        "sha256": "7a5d6286b705a2ec17a5b62b85aa544740d2d6aa0da6129d7ff55d25760d2e0a",
        "role": "predecessor_attack_baseline",
    },
    "pit_v8_rejection": {
        "path": "docs/fund/stage3-pit-v8-process-trust-feature-foundation-independent-review-2026-08-07.json",
        "sha256": "6f96c2933ced341ef5b47a4ce8d02909a1b76887f9a3c58c8943512b4ffb5fbf",
        "role": "binding_rejection_and_required_v9_threat_model",
    },
}

TOP_LEVEL_FIELDS = set(EXPECTED_IDENTITY) | {
    "bindings",
    "architecture_boundary",
    "authenticated_IPC_contract",
    "manifest_and_provenance_contract",
    "governed_policy_registry_contract",
    "request_lifecycle_contract",
    "key_lifecycle_contract",
    "audit_contract",
    "threat_model",
    "required_deployment_evidence",
    "attack_model_acceptance_tests",
    "results_blind_boundary",
    "authority",
}

CLOSED_AUTHORITY_KEYS = {
    "foundation_accepted",
    "external_service_deployment_authorized",
    "production_service_authorized",
    "production_data_consumption_authorized",
    "source_value_fetch_authorized",
    "predictor_value_access_authorized",
    "outcome_value_access_authorized",
    "feature_or_model_admission_authorized",
    "model_specification_authorized",
    "calibration_authorized",
    "backtest_authorized",
    "live_prediction_authorized",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}

FALSE_DEPLOYMENT_KEYS = {
    "deployment_attestation_present",
    "penetration_review_passed",
    "independent_code_and_configuration_review_passed",
    "exact_package_and_deployment_bundle_closed",
    "owner_acceptance_recorded",
}

EXPECTED_REQUEST_FIELDS = [
    "protocol_version", "request_id", "request_nonce", "research_workload_id",
    "immutable_dataset_manifest_id", "forecast_origin",
    "requested_feature_contract_id", "requested_policy_registry_id",
]
EXPECTED_RESPONSE_FIELDS = [
    "protocol_version", "request_id", "request_nonce", "service_identity",
    "manifest_digest", "policy_registry_digest", "result_digest", "decision",
    "reason_codes", "service_signature", "audit_event_id",
]
EXPECTED_MANIFEST_BINDINGS = [
    "source_registry_digest", "archive_digest", "payload_digests",
    "parser_artifact_digest", "parser_recipe_id", "canonical_row_set_digest",
    "row_to_payload_index_map_digest", "governed_policy_registry_digest",
    "revision_evidence_digests", "publication_calendar_evidence_digests",
    "created_at", "valid_from", "valid_until", "signing_key_id",
]
EXPECTED_POLICY_BINDINGS = [
    "series_identity", "source_identity", "frequency", "source_local_calendar",
    "known_by_rule", "publication_lag", "staleness_limit",
    "revision_completeness_rule", "release_sequence_authority",
    "transformation_formula", "numeric_bounds", "missingness_and_abstention_rule",
    "effective_period", "review_evidence_digest",
]
EXPECTED_REQUEST_LIFECYCLE_KEYS = {
    "immutable_dataset_manifest_may_support_multiple_origins_when_still_valid",
    "each_request_has_a_unique_cryptographic_nonce_and_idempotency_key",
    "idempotent_retry_returns_the_same_signed_result_or_same_failure_for_identical_request_digest",
    "same_idempotency_key_with_different_request_digest_is_rejected",
    "nonce_replay_across_identity_manifest_origin_or_policy_is_rejected",
    "nonce_and_idempotency_state_is_durable_transactional_and_service_owned",
    "failed_precondition_does_not_consume_the_dataset_manifest",
    "request_commit_occurs_only_after_authentication_authorization_manifest_policy_and_provenance_validation",
    "forecast_origin_is_bound_into_request_digest",
}
EXPECTED_KEY_LIFECYCLE_KEYS = {
    "separate_keys_for_service_identity_manifest_signing_response_signing_and_audit_sealing",
    "keys_are_non_exportable_or_held_in_OS_or_managed_key_store_unavailable_to_research_process",
    "key_ids_algorithms_activation_expiry_rotation_and_revocation_are_bound",
    "verification_supports_prior_nonrevoked_keys_for_retention_period",
    "revocation_is_checked_online_or_against_a_fresh_signed_status",
    "compromised_key_and_affected_manifest_or_result_revocation_supported",
    "key_rotation_and_revocation_events_are_audited",
    "shared_static_application_secret_allowed",
}
EXPECTED_AUDIT_KEYS = {
    "audit_log_is_append_only_tamper_evident_and_external_to_research_process",
    "every_authentication_authorization_resolution_parse_policy_decision_abstention_error_key_event_and_admin_action_logged",
    "audit_event_binds_request_response_identity_manifest_policy_code_and_evidence_digests",
    "audit_events_have_monotonic_sequence_trusted_time_and_hash_chain_or_equivalent_immutability",
    "sensitive_values_and_credentials_are_redacted_or_cryptographically_committed_not_logged_in_plaintext",
    "retention_access_export_and_independent_reconciliation_rules_required",
    "research_process_cannot_delete_rewrite_or_suppress_service_audit_events",
}
EXPECTED_THREATS = [
    "hostile_or_compromised_research_process",
    "Python_monkeypatch_subclass_and_module_global_mutation",
    "forged_or_replayed_request",
    "cross_identity_cross_manifest_cross_origin_and_cross_policy_replay",
    "network_or_IPC_eavesdropping_tampering_and_peer_impersonation",
    "forged_mutated_or_rolled_back_manifest_policy_payload_parser_or_rows",
    "ambiguous_release_sequence_and_revision_chronology",
    "credential_exfiltration_attempt_from_research_process",
    "stale_revoked_or_rotated_key_use",
    "audit_deletion_reordering_or_suppression",
    "malformed_oversized_and_resource_exhaustion_requests",
    "service_restart_concurrency_and_partial_transaction_failure",
]
EXPECTED_NOT_PROVEN = [
    "OS_kernel_hypervisor_or_managed_key_service_compromise_resistance",
    "provider_truth_or_source_data_economic_correctness",
    "absence_of_implementation_vulnerabilities",
    "deployment_configuration_correctness",
    "operational_monitoring_and_incident_response_effectiveness",
    "model_validity_or_investment_performance",
]
EXPECTED_DEPLOYMENT_EVIDENCE = [
    "independent_deployment_attestation_binding_service_binary_container_or_package_digest",
    "OS_service_identity_and_process_isolation_evidence",
    "credential_and_network_policy_evidence",
    "managed_key_store_configuration_and_key_ceremony_evidence",
    "authenticated_IPC_configuration_and_peer_authorization_evidence",
    "immutable_manifest_policy_archive_and_audit_store_configuration_evidence",
    "disaster_recovery_rotation_revocation_and_replay_drill_evidence",
    "independent_penetration_review_covering_the_frozen_threat_model",
    "independent_code_and_configuration_review",
    "exact_v9_contract_code_tests_and_deployment_evidence_bundle_hash_closure",
    "owner_acceptance_after_independent_reviews",
]
EXPECTED_ATTACK_KEYS = {
    "same_process_resolver_or_guard_cannot_satisfy_external_boundary",
    "research_process_possession_of_service_credentials_fails_contract",
    "unauthenticated_or_plaintext_IPC_fails_contract",
    "unsigned_mutable_or_caller_controlled_manifest_fails_contract",
    "payload_without_parser_bound_row_provenance_fails_contract",
    "unhashed_or_request_overridable_policy_fails_contract",
    "nonce_replay_or_idempotency_conflict_fails_contract",
    "stale_revoked_or_shared_key_fails_contract",
    "mutable_or_research_controlled_audit_log_fails_contract",
    "claim_of_deployment_from_code_only_fails_contract",
    "authority_opened_without_complete_attestation_and_reviews_fails_contract",
}
EXPECTED_BLIND_KEYS = {
    "real_service_created", "real_predictor_values_accessed",
    "outcome_values_accessed", "database_rows_accessed",
    "provider_endpoints_accessed", "private_payloads_accessed",
    "credentials_or_keys_accessed", "calibration_run", "backtest_run",
    "allocation_run",
}


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not _strict_equal(bindings, EXPECTED_BINDINGS):
        raise ValueError("PIT v9 binding registry differs")
    root = repo_root.resolve()
    for binding in EXPECTED_BINDINGS.values():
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
            raise ValueError("PIT v9 bound file is missing or changed")


def validate_pit_v9_external_trust_contract(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) != TOP_LEVEL_FIELDS:
        raise ValueError("PIT v9 top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v9 differs from canonical content")
    if not _strict_equal(
        {key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY
    ):
        raise ValueError("PIT v9 identity differs")
    _validate_bindings(payload["bindings"], repo_root)

    architecture = payload["architecture_boundary"]
    required_architecture = {
        "artifact_scope": "architecture_contract_only_no_service_client_server_resolver_parser_credentials_or_deployment_created",
        "trust_service_runs_in_separate_OS_process_or_separately_deployed_service": True,
        "research_process_and_trust_service_have_distinct_OS_service_identities": True,
        "research_process_cannot_import_instantiate_subclass_monkeypatch_or_mutate_service_internals": True,
        "research_process_has_no_filesystem_credentials_database_credentials_provider_credentials_signing_keys_or_decryption_keys_used_by_service": True,
        "trust_service_has_least_privilege_read_only_source_access_and_append_only_audit_access": True,
        "service_administration_uses_a_separate_operator_identity": True,
        "synthetic_test_harness_is_not_a_trust_service_and_cannot_satisfy_deployment_gates": True,
        "network_or_local_IPC_endpoint_implemented": False,
        "production_service_deployed": False,
    }
    if not _strict_equal(architecture, required_architecture):
        raise ValueError("PIT v9 external architecture boundary differs")

    ipc = payload["authenticated_IPC_contract"]
    if (
        set(ipc) != {
            "transport", "minimum_protocol", "request_exact_fields",
            "response_exact_fields", "authorization_is_deny_by_default",
            "request_schema_and_size_limits_required", "peer_identity_bound_to_request_and_response",
            "service_signature_covers_complete_response", "plaintext_fallback_allowed",
            "caller_supplied_resolver_policy_parser_rows_payload_or_keys_authorized",
        }
        or ipc["transport"] != "mutually_authenticated_encrypted_channel_with_service_and_research_workload_identity"
        or ipc["minimum_protocol"] != "TLS_1_3_or_OS_authenticated_local_IPC_with_equivalent_peer_identity_and_confidentiality"
        or ipc["authorization_is_deny_by_default"] is not True
        or ipc["request_schema_and_size_limits_required"] is not True
        or ipc["peer_identity_bound_to_request_and_response"] is not True
        or ipc["service_signature_covers_complete_response"] is not True
        or ipc["plaintext_fallback_allowed"] is not False
        or ipc["caller_supplied_resolver_policy_parser_rows_payload_or_keys_authorized"] is not False
        or not _strict_equal(ipc["request_exact_fields"], EXPECTED_REQUEST_FIELDS)
        or not _strict_equal(ipc["response_exact_fields"], EXPECTED_RESPONSE_FIELDS)
    ):
        raise ValueError("PIT v9 authenticated IPC contract differs")

    provenance = payload["manifest_and_provenance_contract"]
    required_true = {
        "manifest_is_content_addressed_immutable_and_service_signed",
        "manifest_signature_verified_against_non_caller_controlled_trust_root",
        "payload_authenticity_resolves_to_governed_archive_or_provider_receipt",
        "parser_executes_inside_trust_service_from_hash_verified_artifact",
        "rows_are_derived_only_by_the_bound_parser_from_bound_payload_bytes",
        "row_hashes_and_payload_offsets_or_indices_are_recomputed_before_use",
        "manifest_or_payload_mutation_fails_closed",
    }
    if (
        set(provenance) != required_true | {
            "manifest_exactly_binds", "caller_supplied_extracted_rows_authorized",
            "external_payload_authenticity_claimed_by_this_code_contract",
        }
        or any(provenance[key] is not True for key in required_true)
        or provenance["caller_supplied_extracted_rows_authorized"] is not False
        or provenance["external_payload_authenticity_claimed_by_this_code_contract"] is not False
        or not _strict_equal(provenance["manifest_exactly_binds"], EXPECTED_MANIFEST_BINDINGS)
    ):
        raise ValueError("PIT v9 manifest or provenance contract differs")

    policy = payload["governed_policy_registry_contract"]
    if (
        set(policy) != {
            "registry_is_content_addressed_immutable_service_signed_and_independently_reviewed",
            "computed_registry_digest_must_equal_manifest_and_request_digest", "policy_exactly_binds",
            "dataset_or_request_may_override_policy", "unreviewed_policy_change_fails_closed",
            "all_real_series_admitted",
        }
        or policy["registry_is_content_addressed_immutable_service_signed_and_independently_reviewed"] is not True
        or policy["computed_registry_digest_must_equal_manifest_and_request_digest"] is not True
        or policy["dataset_or_request_may_override_policy"] is not False
        or policy["unreviewed_policy_change_fails_closed"] is not True
        or policy["all_real_series_admitted"] is not False
        or not _strict_equal(policy["policy_exactly_binds"], EXPECTED_POLICY_BINDINGS)
    ):
        raise ValueError("PIT v9 governed policy contract differs")

    lifecycle = payload["request_lifecycle_contract"]
    if not isinstance(lifecycle, Mapping) or set(lifecycle) != EXPECTED_REQUEST_LIFECYCLE_KEYS or any(
        value is not True for value in lifecycle.values()
    ):
        raise ValueError("PIT v9 request lifecycle differs")

    keys = payload["key_lifecycle_contract"]
    if not isinstance(keys, Mapping) or set(keys) != EXPECTED_KEY_LIFECYCLE_KEYS or any(
        value is not True for key, value in keys.items() if key != "shared_static_application_secret_allowed"
    ) or keys.get("shared_static_application_secret_allowed") is not False:
        raise ValueError("PIT v9 key lifecycle differs")

    audit = payload["audit_contract"]
    if not isinstance(audit, Mapping) or set(audit) != EXPECTED_AUDIT_KEYS or any(
        value is not True for value in audit.values()
    ):
        raise ValueError("PIT v9 audit contract differs")

    threat = payload["threat_model"]
    if (
        set(threat) != {"in_scope", "explicitly_not_proven_by_architecture_contract", "fail_closed_on_unverifiable_identity_signature_digest_policy_provenance_chronology_nonce_key_or_audit_state"}
        or not _strict_equal(threat["in_scope"], EXPECTED_THREATS)
        or not _strict_equal(threat["explicitly_not_proven_by_architecture_contract"], EXPECTED_NOT_PROVEN)
        or threat["fail_closed_on_unverifiable_identity_signature_digest_policy_provenance_chronology_nonce_key_or_audit_state"] is not True
    ):
        raise ValueError("PIT v9 threat model differs")

    deployment = payload["required_deployment_evidence"]
    if (
        set(deployment) != {
            "code_contract_proves_external_service_deployment",
            "architecture_validation_is_not_deployment_attestation",
            "required_before_any_production_or_value_authority",
        } | FALSE_DEPLOYMENT_KEYS
        or deployment["code_contract_proves_external_service_deployment"] is not False
        or deployment["architecture_validation_is_not_deployment_attestation"] is not True
        or not _strict_equal(deployment["required_before_any_production_or_value_authority"], EXPECTED_DEPLOYMENT_EVIDENCE)
        or any(deployment[key] is not False for key in FALSE_DEPLOYMENT_KEYS)
    ):
        raise ValueError("PIT v9 deployment evidence state differs")

    attacks = payload["attack_model_acceptance_tests"]
    if not isinstance(attacks, Mapping) or set(attacks) != EXPECTED_ATTACK_KEYS or any(
        value is not True for value in attacks.values()
    ):
        raise ValueError("PIT v9 attack model differs")

    blind = payload["results_blind_boundary"]
    if not isinstance(blind, Mapping) or set(blind) != EXPECTED_BLIND_KEYS or any(
        value is not False for value in blind.values()
    ):
        raise ValueError("PIT v9 results-blind boundary differs")

    authority = payload["authority"]
    if (
        set(authority) != CLOSED_AUTHORITY_KEYS | {"architecture_contract_complete"}
        or authority["architecture_contract_complete"] is not True
        or any(authority[key] is not False for key in CLOSED_AUTHORITY_KEYS)
    ):
        raise ValueError("PIT v9 authority differs")

    return {
        "valid": True,
        "status": "withheld_results_blind_architecture_contract",
        "external_service_implemented": False,
        "deployment_attested": False,
        "penetration_review_passed": False,
        "production_data_authorized": False,
        "value_access_authorized": False,
        "model_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v9_external_trust_contract(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_pit_v9_external_trust_contract(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

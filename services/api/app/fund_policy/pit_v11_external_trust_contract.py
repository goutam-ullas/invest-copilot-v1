"""Strict architecture-only validator for the PIT v11 trust protocol.

This module creates no service, transport, credentials, keys, data access,
feature values, model, allocation, order, or trade authority.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-pit-v11-external-trust-protocol-contract-2026-08-08.json"
)
SEMANTIC_DOMAIN = b"PIT_V11_SEMANTIC_CONTRACT_V1_NUL"
SEMANTIC_SHA256 = "5d5ffbf1aa1d6f0c1cffc85b9cf8e0022748bd9fe1481ff9fa2188c9fa45ab1e"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v11_external_trust_protocol_contract",
    "contract_version": "stage3-pit-external-trust-protocol:v11-architecture-candidate",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "research_profile_id": "account_independent_v1",
    "status": "results_blind_architecture_only_successor_withheld_pending_independent_review_implementation_deployment_attestation_and_owner_acceptance",
    "purpose": "remediate_the_bound_v10_review_with_a_fully_specified_external_PIT_trust_protocol_without_creating_a_service_or_opening_data_model_or_investment_authority",
}
EXPECTED_BINDING = {
    "pit_v10_independent_review": {
        "path": "docs/fund/stage3-pit-v10-external-trust-protocol-independent-review-2026-08-08.json",
        "sha256": "d07193eeaf6f3c7bed75cc49dec4878b97e93699aefd7f74ab0e48325fd87838",
        "role": "binding_rejection_and_exact_required_v11_remediation",
    }
}
EXPECTED_SEMANTIC_HASH = {
    "algorithm": "SHA-256",
    "canonicalization": "RFC8785_JCS_UTF8",
    "domain": "PIT_V11_SEMANTIC_CONTRACT_V1_NUL",
    "input": "domain_UTF8_bytes_followed_by_RFC8785_canonical_contract_body_bytes",
    "value": SEMANTIC_SHA256,
}
TOP_LEVEL_FIELDS = set(EXPECTED_IDENTITY) | {"bindings", "semantic_hash", "contract_body"}
BODY_SECTIONS = {
    "architecture_boundary",
    "canonicalization_and_cryptography",
    "exact_schemas",
    "authenticated_transport_and_handshake",
    "request_idempotency_replay_state_machine",
    "result_content_and_equality",
    "sign_commit_and_delivery",
    "authorization_and_policy",
    "resource_exhaustion_and_failure",
    "historical_exception_lifecycle",
    "deployment_and_review_gates",
    "results_blind_boundary",
    "authority",
}

CLOSED_AUTHORITY_KEYS = {
    "architecture_contract_accepted",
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
FALSE_GATE_KEYS = {
    "independent_v11_review_passed",
    "bundle_hash_closed",
    "service_implemented",
    "deployment_attested",
    "key_ceremony_attested",
    "penetration_test_passed",
    "owner_acceptance_recorded",
}

EXACT_SCHEMA_FIELDS = {
    "logical_request": [
        "protocol_version", "idempotency_key", "created_at", "expires_at",
        "research_workload_id", "owner_profile_id", "research_profile_id",
        "immutable_dataset_manifest_id", "immutable_dataset_manifest_digest",
        "forecast_origin", "requested_feature_contract_id",
        "requested_feature_contract_digest", "requested_policy_lineage_id",
        "requested_policy_epoch", "requested_policy_registry_digest", "purpose",
        "resource_budget_id", "expected_service_identity",
        "client_trust_registry_digest",
    ],
    "attempt_envelope": [
        "logical_request", "logical_request_digest", "attempt_id", "attempt_nonce",
        "attempted_at", "client_identity", "client_key_id", "attempt_digest",
        "client_signature",
    ],
    "result_object": [
        "result_schema_version", "logical_request_digest", "forecast_origin",
        "immutable_dataset_manifest_digest", "feature_contract_digest",
        "policy_lineage_id", "policy_registry_digest", "policy_epoch", "decision",
        "reason_codes", "features",
    ],
    "result_reference": [
        "scheme", "object_digest", "media_type", "byte_length", "service_identity",
        "authorization_scope_digest", "available_at", "expires_at",
    ],
    "precommit_envelope": [
        "protocol_version", "logical_request_digest", "idempotency_key",
        "service_identity", "service_deployment_digest", "deployment_epoch",
        "policy_registry_digest", "policy_epoch", "result_reference", "signed_at",
        "response_expires_at", "service_response_key_id",
        "service_response_key_epoch", "service_signature",
    ],
    "commit_receipt": [
        "protocol_version", "logical_request_digest", "idempotency_key",
        "precommit_digest", "result_object_digest", "audit_event_id",
        "audit_commit_sequence", "audit_previous_hash", "audit_event_hash",
        "transaction_id", "committed_at", "audit_signing_key_id",
        "audit_key_epoch", "receipt_signature",
    ],
    "client_trust_registry": [
        "registry_version", "registry_epoch", "client_identity", "service_identity",
        "approved_deployments", "minimum_deployment_epoch", "approved_response_keys",
        "approved_transport_roots", "minimum_service_key_epoch",
        "minimum_transport_key_epoch", "revoked_deployments", "revoked_key_ids",
        "valid_from", "valid_until", "previous_registry_digest",
        "registry_signing_key_id", "registry_signature",
    ],
    "service_key_registry": [
        "registry_version", "registry_epoch", "service_identity", "response_keys",
        "audit_keys", "transport_keys", "revocations", "valid_from", "valid_until",
        "previous_registry_digest", "offline_root_key_id", "registry_signature",
    ],
    "historical_exception": [
        "exception_id", "exception_epoch", "owner_profile_id", "research_profile_id",
        "research_workload_id", "manifest_digest", "feature_contract_digest",
        "policy_lineage_id", "policy_epoch", "origin_start", "origin_end", "purpose",
        "valid_from", "expires_at", "supersedes_exception_id", "issuer_identity",
        "issuer_key_id", "issuer_key_epoch", "exception_signature",
    ],
    "exception_status_registry": [
        "registry_version", "registry_epoch", "exception_issuer_identity",
        "minimum_exception_epoch_by_lineage", "active_exception_digests",
        "revoked_exception_digests", "superseded_exception_digests", "valid_from",
        "valid_until", "previous_registry_digest", "registry_signing_key_id",
        "registry_signature",
    ],
}

EXPECTED_DOMAINS = {
    "logical_request_digest": "PIT_V11_LOGICAL_REQUEST_V1_NUL",
    "attempt_digest": "PIT_V11_ATTEMPT_V1_NUL",
    "client_attempt_signature": "PIT_V11_CLIENT_ATTEMPT_SIGNATURE_V1_NUL",
    "result_object_digest": "PIT_V11_RESULT_OBJECT_V1_NUL",
    "precommit_signature": "PIT_V11_PRECOMMIT_SIGNATURE_V1_NUL",
    "commit_receipt_signature": "PIT_V11_COMMIT_RECEIPT_SIGNATURE_V1_NUL",
    "registry_signature": "PIT_V11_REGISTRY_SIGNATURE_V1_NUL",
    "handshake_transcript": "PIT_V11_HANDSHAKE_TRANSCRIPT_V1_NUL",
    "historical_exception_signature": "PIT_V11_HISTORICAL_EXCEPTION_V1_NUL",
}

EXPECTED_STATES = ["ABSENT", "PROCESSING", "COMMITTED", "FAILED_RETRYABLE", "FAILED_FINAL"]
EXPECTED_STATE_RULES = {
    "COMMITTED_same_logical_digest": "return_exact_stored_precommit_and_commit_receipt_bytes_without_reexecution_and_record_retry_observation_in_separate_bounded_audit_event",
    "COMMITTED_different_logical_digest": "signed_audited_conflict_result_without_execution",
    "PROCESSING_same_logical_digest": "return_signed_audited_in_progress_abstain_or_retry_after_without_execution",
    "PROCESSING_different_logical_digest": "signed_audited_conflict_result_without_execution",
    "FAILED_FINAL_same_logical_digest": "return_exact_stored_final_failure_artifacts_without_reexecution",
    "FAILED_RETRYABLE_same_logical_digest": "permit_takeover_only_after_lease_expiry_with_atomic_lease_epoch_increment_and_a_fresh_attempt_nonce",
    "any_different_logical_digest": "never_execute_or_replace_binding",
}


def canonical_bytes(value: Any) -> bytes:
    """The contract's ASCII-only subset has the same bytes under JCS here."""
    return json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")


def semantic_hash(body: Any) -> str:
    return hashlib.sha256(SEMANTIC_DOMAIN + canonical_bytes(body)).hexdigest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"PIT v11 {message}")


def _exact(actual: Any, expected: Any, label: str) -> None:
    _require(type(actual) is type(expected) and actual == expected, f"{label} differs")


def _validate_binding(bindings: Any, repo_root: Path) -> None:
    _exact(bindings, EXPECTED_BINDING, "v10 review binding")
    binding = EXPECTED_BINDING["pit_v10_independent_review"]
    relative = Path(binding["path"])
    root = repo_root.resolve()
    path = repo_root / relative
    _require(
        not relative.is_absolute()
        and ".." not in relative.parts
        and not path.is_symlink()
        and path.is_file()
        and root in path.resolve().parents
        and hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"],
        "bound v10 review is missing or changed",
    )


def _validate_schemas(schemas: Mapping[str, Any]) -> None:
    _exact(set(schemas), set(EXACT_SCHEMA_FIELDS), "schema registry")
    for name, fields in EXACT_SCHEMA_FIELDS.items():
        _exact(schemas[name]["exact_fields"], fields, f"{name} exact fields")

    logical = schemas["logical_request"]
    _exact(logical["protocol_version"], "PIT/11", "logical protocol version")
    _exact(logical["validity_seconds_maximum"], 300, "request validity")
    _exact(
        logical["purpose_enum"],
        ["historical_reconstruction_research", "prospective_paper_research"],
        "purpose enum",
    )
    attempt = schemas["attempt_envelope"]
    _exact(attempt["logical_request_digest_input"], "logical_request", "logical digest input")
    _exact(
        attempt["attempt_digest_input"],
        "attempt_envelope_with_attempt_digest_and_client_signature_omitted",
        "attempt digest input",
    )
    _exact(
        attempt["client_signature_input"],
        "attempt_envelope_with_client_signature_omitted_and_attempt_digest_present",
        "attempt signature input",
    )

    result = schemas["result_object"]
    _exact(result["result_schema_version"], "PIT_RESULT/11", "result schema version")
    _exact(
        result["decision_enum"],
        ["admit", "abstain", "deny", "invalid_request", "conflict", "expired", "overloaded", "internal_failure"],
        "decision enum",
    )
    _require(result["decision_and_reason_codes_exist_only_in_result_object"] is True, "duplicates result decision semantics")
    _exact(
        result["feature_exact_fields"],
        ["feature_id", "value_decimal", "unit", "known_by_date", "lineage_digest"],
        "feature schema",
    )

    reference = schemas["result_reference"]
    _exact(reference["scheme"], "pit-v11-result-sha256", "result reference scheme")
    _require("domain_digest" in reference["object_digest_rule"], "result reference digest is not domain bound")
    precommit = schemas["precommit_envelope"]
    _require(precommit["no_inline_result_or_duplicate_decision_fields"] is True, "precommit permits duplicate result semantics")
    _require("before_atomic_commit" in precommit["signed_at_rule"], "precommit signed_at order differs")
    receipt = schemas["commit_receipt"]
    _require("during_atomic_commit_preparation" in receipt["committed_at_rule"], "receipt commit timing differs")
    _require("no_artifact_released_before_durable_commit" in receipt["temporal_rule"], "receipt release timing differs")

    trust = schemas["client_trust_registry"]
    _exact(trust["registry_owner"], "client_trust_administrator_not_the_service", "client trust ownership")
    _require("strictly_monotonic" in trust["registry_epoch_rule"], "client trust rollback protection differs")
    key_registry = schemas["service_key_registry"]
    _require(key_registry["offline_root_pinning_required"] is True, "offline key root is not pinned")
    _exact(key_registry["key_status_enum"], ["active", "retiring", "revoked"], "key statuses")
    exception = schemas["historical_exception"]
    _exact(exception["purpose"], "historical_reconstruction_research", "exception purpose")
    _require("strictly_monotonic" in exception["exception_epoch_rule"], "exception epoch differs")
    status = schemas["exception_status_registry"]
    _require("rollback_protected" in status["registry_epoch_rule"], "exception registry rollback protection differs")


def _validate_protocol(body: Mapping[str, Any]) -> None:
    _exact(set(body), BODY_SECTIONS, "contract body sections")
    boundary = body["architecture_boundary"]
    _require(boundary["successor_is_additive_and_does_not_modify_v10"] is True, "is not additive")
    for key in (
        "service_client_transport_storage_keys_credentials_and_endpoint_implemented",
        "contract_validation_or_synthetic_conformance_is_deployment_proof",
        "production_service_or_data_path_created",
    ):
        _require(boundary[key] is False, f"architecture boundary {key} opened")

    crypto = body["canonicalization_and_cryptography"]
    _exact(crypto["wire_encoding"], "application/pit-v11+jcs-json; charset=utf-8", "wire encoding")
    _exact(crypto["canonicalization"], "RFC8785_JCS_UTF8", "canonicalization")
    _exact(crypto["domain_separators"], EXPECTED_DOMAINS, "domain separators")
    _require(crypto["only_one_semantic_hash_path"] is True, "single semantic hash path disabled")
    _require(crypto["section_or_alternate_semantic_hashes_for_acceptance_forbidden"] is True, "alternate semantic hash path enabled")
    _validate_schemas(body["exact_schemas"])

    handshake = body["authenticated_transport_and_handshake"]
    _exact(handshake["transport"], "TLS_1.3_mutual_authentication_only", "transport")
    _exact(handshake["allowed_cipher_suites"], ["TLS_AES_256_GCM_SHA384"], "cipher suites")
    required_client_checks = {
        "service_identity_exact_match", "deployment_digest_approved",
        "deployment_epoch_at_or_above_minimum", "deployment_not_revoked",
        "semantic_digest_equals_this_v11_contract",
        "response_key_id_and_epoch_approved_and_not_revoked",
        "transport_key_epoch_at_or_above_minimum",
        "all_registries_current_monotonic_and_signature_valid",
    }
    _exact(set(handshake["client_checks_before_request"]), required_client_checks, "client deployment checks")
    _require("terminate_handshake" in handshake["failure_rule"], "handshake does not fail closed")

    state = body["request_idempotency_replay_state_machine"]
    _exact(state["states"], EXPECTED_STATES, "idempotency states")
    _exact(state["existing_state_rules"], EXPECTED_STATE_RULES, "idempotency transitions")
    steps = state["ordered_steps"]
    _require(
        steps.index("lookup_idempotency_state_before_nonce_replay_decision")
        < steps.index("for_ABSENT_only_check_attempt_nonce_replay_and_authorization"),
        "idempotency lookup does not precede replay decision",
    )
    _require(
        "every_attempt_uses_a_fresh_nonce_including_retries" in state["nonce_rules"],
        "retry nonce rule differs",
    )
    _require(
        "crash_after_COMMITTED_before_delivery_returns_stored_artifacts" in state["crash_recovery"],
        "committed retry recovery differs",
    )

    result = body["result_content_and_equality"]
    _exact(result["single_delivery_mode"], "content_addressed_result_object_only", "result delivery mode")
    _require(result["result_object_is_canonical_source_of_truth"] is True, "result object is not canonical")
    _require(len(result["cross_object_equalities"]) == 7, "cross-object equality set differs")
    _require("reject_entire_result" in result["partial_mismatch_or_expiry"], "result mismatch does not fail closed")

    commit = body["sign_commit_and_delivery"]
    _require(commit["precommit_signed_at_precedes_atomic_commit"] is True, "precommit timing is circular")
    _require(commit["receipt_committed_at_is_assigned_inside_atomic_commit_preparation"] is True, "commit receipt timing differs")
    _require(commit["rollback_discards_precommit_receipt_and_result_publication_and_releases_nothing"] is True, "rollback can release artifacts")
    _exact(commit["transaction_isolation"], "strict_serializability", "transaction isolation")
    _require(commit["ordered_steps"].index("sign_precommit_with_active_approved_response_key") < commit["ordered_steps"].index("begin_single_serializable_atomic_transaction"), "precommit is not signed before transaction")
    _require(commit["ordered_steps"][-1] == "release_exact_precommit_and_receipt_bytes", "release is not last")

    authorization = body["authorization_and_policy"]
    _require("deny_by_default" in authorization["service_authorization_registry"], "authorization is not deny by default")
    _exact(authorization["revoked_policy_epoch"], "never_admissible_for_any_purpose", "revoked policy rule")
    _exact(authorization["checkpoints"], ["after_digest_and_peer_validation_before_data_resolution", "immediately_before_atomic_commit"], "authorization checkpoints")

    resources = body["resource_exhaustion_and_failure"]
    _require("separate_preallocated_capacity" in resources["reserved_rejection_lane"], "reserved rejection lane absent")
    _require("do_not_accept_application_request" in resources["admission_rule"], "resource admission is not fail closed")
    _require("complete_normal_sign_commit_receipt_path" in resources["normal_exhaustion_rule"], "resource failure is not audited and committed")
    _require("disable_application_admission" in resources["reserved_lane_exhaustion_rule"], "reserved exhaustion is unbounded")
    _require("emergency_journal" in resources["audit_failure_rule"], "audit failure path absent")
    _exact(resources["unbounded_fallback_plaintext_unsigned_response_or_untrusted_cache"], "forbidden", "resource fallback")

    lifecycle = body["historical_exception_lifecycle"]
    for key, token in {
        "exception_authority_registry": "client_pinned",
        "activation_rule": "inactive_until",
        "revocation_rule": "revoked_set",
        "supersession_rule": "higher_epoch",
        "expiry_rule": "cannot_be_reactivated",
        "rollback_rule": "fails_closed",
        "audit_rule": "revocation_supersession_expiry",
    }.items():
        _require(token in lifecycle[key], f"historical exception {key} differs")

    gates = body["deployment_and_review_gates"]
    _exact(set(gates) - {"required_before_any_service_or_value_authority"}, FALSE_GATE_KEYS, "deployment gate fields")
    for key in FALSE_GATE_KEYS:
        _require(gates[key] is False, f"deployment gate {key} opened")
    blind = body["results_blind_boundary"]
    _require(all(value is False for value in blind.values()), "results-blind boundary opened")
    authority = body["authority"]
    _exact(set(authority), CLOSED_AUTHORITY_KEYS | {"architecture_contract_complete"}, "authority fields")
    _require(authority["architecture_contract_complete"] is True, "architecture contract not complete")
    for key in CLOSED_AUTHORITY_KEYS:
        _require(authority[key] is False, f"authority {key} opened")


def validate_pit_v11_external_trust_contract(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "payload is not a mapping")
    _exact(set(payload), TOP_LEVEL_FIELDS, "top-level fields")
    _exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_binding(payload["bindings"], repo_root)
    _exact(payload["semantic_hash"], EXPECTED_SEMANTIC_HASH, "semantic hash declaration")
    _require(semantic_hash(payload["contract_body"]) == SEMANTIC_SHA256, "semantic digest differs")
    _validate_protocol(payload["contract_body"])
    return {
        "valid": True,
        "status": "withheld_results_blind_architecture_only_v11_contract",
        "v10_review_bound": True,
        "one_semantic_hash": True,
        "service_implemented": False,
        "deployment_attested": False,
        "value_access_authorized": False,
        "model_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v11_external_trust_contract(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_pit_v11_external_trust_contract(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

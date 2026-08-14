"""Strict validator for the additive independent PIT v10 protocol review."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-pit-v10-external-trust-protocol-independent-review-2026-08-08.json"
)
CANONICAL_SHA256 = "9e361c2cc75aba0f8db4bc3fcfeba06198e48209013e8742b1dc56a0822f09fe"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v10_external_trust_protocol_independent_review",
    "review_version": "stage3-pit-v10-external-trust-protocol-review:v1",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_v10_rejected_as_implementable_external_trust_protocol_architecture_contract",
    "purpose": "record_an_additive_exact_package_results_blind_adversarial_review_of_PIT_v10_without_mutating_v10_creating_a_service_or_opening_any_data_model_or_investment_authority",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "pit_v10_contract": {
        "path": "docs/fund/stage3-pit-v10-external-trust-protocol-contract-2026-08-08.json",
        "sha256": "65dcd6f0841d65f12e2b1168cbe7d03c47fe5151f1f2751dae397f754bdcfd0e",
        "role": "reviewed_v10_protocol_contract_unchanged",
    },
    "pit_v10_validator": {
        "path": "services/api/app/fund_policy/pit_v10_external_trust_contract.py",
        "sha256": "154bf3eda7a2f49657f18b8018e39908fd63d59a44bc083ce753079471c48c1a",
        "role": "reviewed_v10_strict_validator_unchanged",
    },
    "pit_v10_tests": {
        "path": "services/api/tests/test_pit_v10_external_trust_contract.py",
        "sha256": "ee4ae6c54e9cfdd41b500374125f4cf2a943d7c45192370ffce5f46385420a17",
        "role": "reviewed_v10_protocol_mutation_tests_unchanged",
    },
}

EXPECTED_BOUNDARY = {
    "source_scope": "exact_bound_v10_package_protocol_metadata_and_in_memory_dual_hash_semantic_rebinding_attacks",
    "real_service_created": False,
    "credentials_or_keys_accessed": False,
    "real_predictor_values_accessed": False,
    "outcome_values_accessed": False,
    "database_rows_accessed": False,
    "provider_endpoints_accessed": False,
    "private_payload_bytes_accessed": False,
    "quarantined_results_accessed": False,
    "calibration_run": False,
    "backtest_run": False,
    "allocation_run": False,
    "reviewed_v10_files_edited": False,
    "synthetic_protocol_and_semantic_rebinding_attacks_run": True,
}

EXPECTED_CLOSURE = {
    "v10_contract_validator_and_tests_bound_by_this_review": True,
    "all_bound_file_hashes_verified": True,
    "v10_itself_contains_a_mutual_binding_to_this_review": False,
    "review_closure_is_service_implementation_or_deployment_evidence": False,
    "review_closure_changes_v10_zero_authority_posture": False,
}

EXPECTED_VERDICT = {
    "v10_may_remain_as_a_non_authoritative_results_blind_protocol_draft": True,
    "v10_accepted_as_implementable_architecture_contract": False,
    "v10_accepted_as_service_implementation_or_deployment_evidence": False,
    "v10_production_service_or_data_use_accepted": False,
    "v10_model_calibration_or_investment_use_accepted": False,
    "required_disposition": "build_PIT_v11_with_a_noncircular_sign_commit_protocol_an_unambiguous_nonce_and_idempotency_state_machine_exact_result_and_reference_semantics_client_enforced_deployment_and_key_trust_reserved_overload_handling_historical_exception_lifecycle_and_independent_semantic_validation_then_obtain_new_review_and_separate_deployment_attestation",
}

EXPECTED_ATTACK_EVIDENCE = {
    "focused_v10_v9_and_v9_review_tests_passed": 155,
    "ordinary_v10_canonical_and_section_hash_checks_passed": True,
    "dual_hash_semantic_rebinding_attacks_run": 7,
    "dual_hash_semantic_rebinding_attacks_accepted_by_v10_validator": 7,
    "authority_escalation_observed": False,
    "signed_at_and_atomic_commit_temporal_cycle_found": True,
    "nonce_and_idempotent_retry_state_machine_conflict_found": True,
    "result_payload_and_response_decision_equality_rule_present": False,
    "client_approved_deployment_registry_present": False,
    "service_key_and_authenticated_transport_lifecycle_complete": False,
    "reserved_bounded_overload_response_path_present": False,
    "historical_exception_revocation_and_supersession_lifecycle_complete": False,
    "all_v10_operational_authorities_observed_closed": True,
}

EXPECTED_FINDING_IDS = {
    "P1": [
        "P1_signed_response_and_atomic_commit_order_is_circular",
        "P1_nonce_replay_and_idempotent_retry_state_machine_conflict",
        "P1_result_delivery_and_duplicate_decision_semantics_are_ambiguous",
        "P1_deployment_binding_is_declarative_not_client_authorized",
        "P1_service_key_and_authenticated_transport_trust_is_incomplete",
        "P1_validator_semantic_rebinding_protection_is_not_independent",
    ],
    "P2": [
        "P2_resource_exhaustion_response_path_is_not_reserved",
        "P2_historical_exception_lifecycle_is_incomplete",
    ],
}

EXPECTED_FINDING_HASHES = {
    "P1_signed_response_and_atomic_commit_order_is_circular": "c10c8a13cee0d25aa6d1f6187b18f975588fd9dcd39f503b4ae78a054138fc36",
    "P1_nonce_replay_and_idempotent_retry_state_machine_conflict": "0d0c4732c635890f1702b30f1d7fd83a342a7aa39f9426bca560f54985106a15",
    "P1_result_delivery_and_duplicate_decision_semantics_are_ambiguous": "e37682517bd783aa452bbb3917e20250514f81c02f188b9ad873d1a9d868780a",
    "P1_deployment_binding_is_declarative_not_client_authorized": "7aa4df3c360ba37942ac8a19329b581323621c6c49e1a8a22a561c3288237d83",
    "P1_service_key_and_authenticated_transport_trust_is_incomplete": "92077db838be6c8e94a484ee0c59b9d942cfcbeba9d5d64996eadd8f7c0b690e",
    "P1_validator_semantic_rebinding_protection_is_not_independent": "8bf58dcc820a6a345fa7ca10640b2e61ba4c28047da145d6b805d93162d63201",
    "P2_resource_exhaustion_response_path_is_not_reserved": "976bae81b2b0d15fb95cc4044c95af22d30ec3220f538a6cc30371f58bf1f860",
    "P2_historical_exception_lifecycle_is_incomplete": "fa8324f555cf91f0155d6dfe72d161fb9c71cabe0e9542eb015efcaf25e440d7",
}

EXPECTED_ACCEPTED_COMPONENTS = {
    "architecture_and_deployment_proof_are_explicitly_separated": True,
    "request_schema_includes_distinct_request_nonce_idempotency_key_and_digest_fields": True,
    "response_signature_envelope_omits_the_signature_field_from_its_input": True,
    "response_binds_request_feature_manifest_policy_and_declared_deployment_digests": True,
    "policy_epoch_contract_rejects_revoked_epochs_and_distinguishes_prospective_from_historical_use": True,
    "authorization_tuple_covers_workload_owner_profile_manifest_feature_policy_origin_purpose_and_budget": True,
    "resource_budget_dimensions_are_broad_and_fail_closed_in_intent": True,
    "all_service_data_model_allocation_order_and_trade_authorities_remain_closed": True,
}

REQUIRED_V11_CORRECTIONS = {
    "noncircular_sign_commit_and_receipt_protocol",
    "unambiguous_nonce_idempotency_and_crash_recovery_state_machine",
    "canonical_result_reference_and_cross_envelope_equality_contract",
    "client_enforced_service_identity_deployment_and_key_admissibility",
    "executable_authenticated_transport_and_key_lifecycle",
    "independent_semantic_validator_with_dual_hash_mutation_tests",
    "reserved_bounded_overload_and_rejection_path",
    "historical_exception_authority_revocation_and_supersession_lifecycle",
    "exact_v11_contract_validator_and_tests_bundle_closure",
    "new_independent_architecture_review_and_separate_deployment_attestation",
}

EXPECTED_AUTHORITIES = {
    "v10_mutation_authorized_by_this_review": False,
    "architecture_contract_acceptance_authorized": False,
    "external_service_deployment_authorized": False,
    "production_service_authorized": False,
    "production_data_consumption_authorized": False,
    "source_value_fetch_authorized": False,
    "predictor_value_access_authorized": False,
    "outcome_value_access_authorized": False,
    "feature_or_model_admission_authorized": False,
    "model_specification_authorized": False,
    "calibration_authorized": False,
    "backtest_authorized": False,
    "live_prediction_authorized": False,
    "allocation_authorized": False,
    "capital_deployment_authorized": False,
    "orders_authorized": False,
    "trades_authorized": False,
}

EXPECTED_VERIFICATION = {
    "bound_v10_package_files_verified": 3,
    "focused_v10_v9_and_v9_review_tests_passed": 155,
    "dual_hash_schema_attacks_used_only_in_memory_protocol_metadata": True,
    "v10_contract_validator_and_tests_remain_byte_identical": True,
    "service_credentials_values_databases_or_provider_endpoints_used": False,
}

TOP_LEVEL_FIELDS = set(EXPECTED_IDENTITY) | {
    "bindings",
    "review_boundary",
    "exact_package_closure",
    "verdict",
    "attack_evidence",
    "findings",
    "accepted_components",
    "required_v11_corrections",
    "preserved_authorities",
    "verification",
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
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


def _require_exact(actual: Any, expected: Any, label: str) -> None:
    if not _strict_equal(actual, expected):
        raise ValueError(f"PIT v10 external trust review {label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    _require_exact(bindings, EXPECTED_BINDINGS, "bindings")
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
            raise ValueError("PIT v10 external trust review binding is missing or changed")


def _validate_findings(findings: Any) -> None:
    if not isinstance(findings, Mapping) or set(findings) != set(EXPECTED_FINDING_IDS):
        raise ValueError("PIT v10 external trust review findings differ")
    fields = {"finding_id", "severity", "finding", "evidence", "required_remediation"}
    for severity, expected_ids in EXPECTED_FINDING_IDS.items():
        entries = findings[severity]
        if not isinstance(entries, list) or [item.get("finding_id") for item in entries] != expected_ids:
            raise ValueError(f"PIT v10 external trust review {severity} finding registry differs")
        for item in entries:
            if set(item) != fields or item.get("severity") != severity:
                raise ValueError(f"PIT v10 external trust review {severity} finding semantics differ")
            if canonical_hash(item) != EXPECTED_FINDING_HASHES[item["finding_id"]]:
                raise ValueError(f"PIT v10 external trust review {severity} finding content differs")


def validate_pit_v10_external_trust_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) != TOP_LEVEL_FIELDS:
        raise ValueError("PIT v10 external trust review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v10 external trust review differs from canonical content")
    _require_exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _require_exact(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")
    _require_exact(payload["exact_package_closure"], EXPECTED_CLOSURE, "package closure")
    _require_exact(payload["verdict"], EXPECTED_VERDICT, "rejection verdict")
    _require_exact(payload["attack_evidence"], EXPECTED_ATTACK_EVIDENCE, "attack evidence")
    _validate_findings(payload["findings"])
    _require_exact(payload["accepted_components"], EXPECTED_ACCEPTED_COMPONENTS, "accepted components")
    corrections = payload["required_v11_corrections"]
    if (
        not isinstance(corrections, Mapping)
        or set(corrections) != REQUIRED_V11_CORRECTIONS
        or any(type(value) is not str or value != "required_unmet" for value in corrections.values())
    ):
        raise ValueError("PIT v10 external trust review v11 corrections differ")
    _require_exact(payload["preserved_authorities"], EXPECTED_AUTHORITIES, "authorities")
    _require_exact(payload["verification"], EXPECTED_VERIFICATION, "verification")
    return {
        "valid": True,
        "verdict": "v10_rejected_as_implementable_external_trust_protocol_architecture_contract",
        "protocol_draft_status_preserved": True,
        "P1_findings": 6,
        "P2_findings": 2,
        "v11_corrections_unmet": 10,
        "service_or_deployment_evidence": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v10_external_trust_review(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_pit_v10_external_trust_review(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

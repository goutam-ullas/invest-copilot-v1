"""Strict validator for the additive independent PIT v9 architecture review."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-pit-v9-external-trust-service-independent-review-2026-08-07.json"
)
CANONICAL_SHA256 = "3f78a780037a4b02ef7d30abd2ebdfba1b1f97975ec7a6421426bfb039994b12"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v9_external_trust_service_independent_review",
    "review_version": "stage3-pit-v9-external-trust-service-review:v1",
    "as_of_date": "2026-08-07",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_v9_rejected_as_accepted_external_trust_service_architecture_contract",
    "purpose": "record_an_additive_exact_package_results_blind_adversarial_review_of_PIT_v9_without_mutating_v9_creating_a_service_or_opening_any_data_model_or_investment_authority",
    "additive_review_only": True,
}

EXPECTED_BINDINGS = {
    "pit_v9_contract": {
        "path": "docs/fund/stage3-pit-v9-external-trust-service-contract-2026-08-07.json",
        "sha256": "42d2a09d9bb0e602779b70d518377b67b2033f83726cf150459b0d3c132cc4fa",
        "role": "reviewed_v9_architecture_contract_unchanged",
    },
    "pit_v9_validator": {
        "path": "services/api/app/fund_policy/pit_v9_external_trust_contract.py",
        "sha256": "1d52e3bea6eae4ac4558ddaed86e885ded790b1a4a2ebdcd91a629f7fce63646",
        "role": "reviewed_v9_strict_validator_unchanged",
    },
    "pit_v9_tests": {
        "path": "services/api/tests/test_pit_v9_external_trust_contract.py",
        "sha256": "d74c76581e49cbf81f8ba9a19fdf3b3e80f3089ef3682f1cb10665a186c36bdd",
        "role": "reviewed_v9_attack_model_tests_unchanged",
    },
}

EXPECTED_BOUNDARY = {
    "source_scope": "exact_bound_v9_package_metadata_only_fields_and_in_memory_schema_attacks",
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
    "reviewed_v9_files_edited": False,
    "synthetic_schema_attacks_run": True,
}

EXPECTED_CLOSURE = {
    "v9_contract_validator_and_tests_bound_by_this_review": True,
    "all_bound_file_hashes_verified": True,
    "v9_itself_contains_a_mutual_binding_to_this_review": False,
    "review_closure_is_deployment_evidence": False,
    "review_closure_changes_v9_acceptance": False,
}

EXPECTED_VERDICT = {
    "v9_may_remain_as_a_non_authoritative_results_blind_requirements_draft": True,
    "v9_accepted_as_external_trust_service_architecture_contract": False,
    "v9_accepted_as_deployment_evidence": False,
    "v9_production_service_or_data_use_accepted": False,
    "v9_model_calibration_or_investment_use_accepted": False,
    "required_disposition": "build_a_successor_that_freezes_an_implementable_wire_protocol_canonical_signing_envelope_complete_request_and_result_binding_authenticated_result_delivery_rollback_policy_atomic_audit_commit_executable_authorization_and_resource_controls_then_obtain_new_independent_review_and_separate_deployment_attestation",
}

EXPECTED_ATTACK_EVIDENCE = {
    "focused_v9_and_v8_tests_passed": 129,
    "canonical_rebind_authority_bypass_found": False,
    "request_exact_fields_include_idempotency_key": False,
    "request_exact_fields_include_request_digest": False,
    "request_exact_fields_include_request_freshness_fields": False,
    "response_exact_fields_include_request_digest": False,
    "response_exact_fields_include_feature_contract_digest": False,
    "response_exact_fields_include_service_deployment_digest": False,
    "response_exact_fields_include_authenticated_result_payload_or_reference": False,
    "service_signature_is_itself_inside_the_claimed_complete_signed_response": True,
    "audit_commit_before_signed_response_release_is_required": False,
    "all_v9_operational_authorities_observed_closed": True,
}

EXPECTED_FINDING_IDS = {
    "P1": [
        "P1_request_schema_and_idempotency_contract_conflict",
        "P1_response_signature_envelope_is_self_referential",
        "P1_signed_response_lacks_complete_request_and_deployment_binding",
        "P1_exact_response_cannot_deliver_an_authenticated_feature_result",
        "P1_signed_artifact_rollback_resistance_is_not_executable",
        "P1_audit_commit_is_not_atomic_with_result_release",
        "P1_authorization_policy_is_not_executable",
    ],
    "P2": ["P2_resource_exhaustion_controls_are_incomplete"],
}

EXPECTED_FINDING_HASHES = {
    "P1_request_schema_and_idempotency_contract_conflict": "ec76db2a8a4d75391c83f362cdef74f368360876f7d2d70cbac8d8af8b3cf426",
    "P1_response_signature_envelope_is_self_referential": "5743963c982e38cfeff8be887e17f6a6122b6a0c1d46a9dad6854d06438282f0",
    "P1_signed_response_lacks_complete_request_and_deployment_binding": "e5ac4c5a64ad2ade7a69a3570920faa0fef9e0859fac9bee151ab0400406758a",
    "P1_exact_response_cannot_deliver_an_authenticated_feature_result": "3b4d44da0b0f6039ea87c4a4c40e36d0f35e477f2f23e55eba0192efbc54ab1e",
    "P1_signed_artifact_rollback_resistance_is_not_executable": "40de0a76505caed055b9a06cbeda36dd703be38dbc696f4a5b1fabb0d3ffeb0d",
    "P1_audit_commit_is_not_atomic_with_result_release": "65ed57fa174e8f8286abfae0e8ee0b22c5c342ef531ac8b69e0740c8af6cd0f1",
    "P1_authorization_policy_is_not_executable": "47eb3bae102778c4c6949a5469a40fc948eb4fcf21f8742049996774df4546bf",
    "P2_resource_exhaustion_controls_are_incomplete": "997b65196c4d1e9b1a04dcedc52a4e36478546f26ce40d57bbd66669248d4468",
}

REQUIRED_GATES = {
    "implementable_request_and_idempotency_schema",
    "canonical_non_self_referential_signing_envelope",
    "complete_request_feature_contract_and_deployment_binding",
    "authenticated_usable_result_delivery",
    "executable_rollback_and_historical_admissibility_policy",
    "atomic_audit_idempotency_and_result_commit",
    "authenticated_executable_authorization_registry",
    "bounded_resource_and_overload_policy",
    "new_independent_architecture_review",
    "separate_deployment_attestation_and_penetration_review",
}

EXPECTED_AUTHORITIES = {
    "v9_mutation_authorized_by_this_review": False,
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
    "bound_v9_package_files_verified": 3,
    "focused_v9_and_v8_tests_passed": 129,
    "schema_attacks_used_only_in_memory_metadata": True,
    "v9_contract_validator_and_tests_remain_byte_identical": True,
    "service_credentials_values_databases_or_provider_endpoints_used": False,
}

TOP_LEVEL_FIELDS = set(EXPECTED_IDENTITY) | {
    "bindings",
    "review_boundary",
    "exact_package_closure",
    "verdict",
    "attack_evidence",
    "findings",
    "required_successor_gates",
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
        raise ValueError(f"PIT v9 external trust review {label} differs")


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
            raise ValueError("PIT v9 external trust review binding is missing or changed")


def _validate_findings(findings: Any) -> None:
    if not isinstance(findings, Mapping) or set(findings) != set(EXPECTED_FINDING_IDS):
        raise ValueError("PIT v9 external trust review findings differ")
    fields = {"finding_id", "severity", "finding", "evidence", "required_remediation"}
    for severity, expected_ids in EXPECTED_FINDING_IDS.items():
        entries = findings[severity]
        if not isinstance(entries, list) or [item.get("finding_id") for item in entries] != expected_ids:
            raise ValueError(f"PIT v9 external trust review {severity} finding registry differs")
        for item in entries:
            if set(item) != fields or item.get("severity") != severity:
                raise ValueError(f"PIT v9 external trust review {severity} finding semantics differ")
            if canonical_hash(item) != EXPECTED_FINDING_HASHES[item["finding_id"]]:
                raise ValueError(f"PIT v9 external trust review {severity} finding content differs")


def validate_pit_v9_external_trust_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) != TOP_LEVEL_FIELDS:
        raise ValueError("PIT v9 external trust review top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v9 external trust review differs from canonical content")
    _require_exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    _require_exact(payload["review_boundary"], EXPECTED_BOUNDARY, "review boundary")
    _require_exact(payload["exact_package_closure"], EXPECTED_CLOSURE, "package closure")
    _require_exact(payload["verdict"], EXPECTED_VERDICT, "rejection verdict")
    _require_exact(payload["attack_evidence"], EXPECTED_ATTACK_EVIDENCE, "attack evidence")
    _validate_findings(payload["findings"])
    gates = payload["required_successor_gates"]
    if (
        not isinstance(gates, Mapping)
        or set(gates) != REQUIRED_GATES
        or any(type(value) is not str or value != "required_unmet" for value in gates.values())
    ):
        raise ValueError("PIT v9 external trust review successor gates differ")
    _require_exact(payload["preserved_authorities"], EXPECTED_AUTHORITIES, "authorities")
    _require_exact(payload["verification"], EXPECTED_VERIFICATION, "verification")
    return {
        "valid": True,
        "verdict": "v9_rejected_as_accepted_external_trust_service_architecture_contract",
        "requirements_draft_status_preserved": True,
        "P1_findings": 7,
        "P2_findings": 1,
        "successor_gates_unmet": 10,
        "deployment_evidence": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v9_external_trust_review(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_pit_v9_external_trust_review(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

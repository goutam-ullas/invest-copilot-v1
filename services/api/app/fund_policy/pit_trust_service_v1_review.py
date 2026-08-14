"""Strict validator for the additive PIT trust-service prototype v1 review."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-pit-trust-service-prototype-v1-independent-review-2026-08-08.json"
)
CANONICAL_SHA256 = "752e2bf421a2a72028387c17b426f8820c515a849b0ac4a61fe7caff1d6f9e86"
EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_trust_service_prototype_v1_independent_review",
    "review_version": "stage3-pit-trust-service-prototype-v1-review:v1",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_prototype_v1_rejected_as_reference_prototype",
    "purpose": "record_an_additive_exact_package_results_blind_executable_adversarial_review_without_modifying_deploying_or_accessing_data_through_the_prototype",
    "additive_review_only": True,
}
EXPECTED_BINDINGS = {
    "prototype_contract": {
        "path": "docs/fund/stage3-pit-trust-service-prototype-v1-2026-08-08.json",
        "sha256": "921dd64e60ee10925b0bd7a4a6d4668f77ec89168117f3ecda15e34e941a5aea",
        "role": "reviewed_prototype_declaration_unchanged",
    },
    "prototype_implementation": {
        "path": "services/api/app/fund_policy/pit_trust_service_v1.py",
        "sha256": "35ef1cf138e37de11d829c0fb36ce40039a06812d3679a40c2c570f941f97072",
        "role": "reviewed_in_process_reference_implementation_unchanged",
    },
    "prototype_tests": {
        "path": "services/api/tests/test_pit_trust_service_v1.py",
        "sha256": "49c8d7396891fa9d9c9d858e247a2dd6a8a4c6ce207090599e5d51816f6dbc21",
        "role": "reviewed_prototype_test_suite_unchanged",
    },
}
EXPECTED_FINDING_IDS = {
    "P1": [
        "P1_processing_is_not_durable_and_executor_reexecution_is_possible",
        "P1_audit_chain_allows_truncation_and_does_not_commit_receipts",
        "P1_key_pins_revocation_channel_and_deployment_measurement_are_not_enforced",
        "P1_historical_exception_status_is_self_asserted_not_current",
        "P1_pre_digest_rejection_accepts_unbound_forged_metadata",
        "P1_recursive_wire_and_result_validation_is_not_bounded_or_exact",
        "P1_idempotency_and_nonce_scope_is_not_tenant_safe",
        "P1_prototype_semantics_and_exact_bundle_are_not_self_bound",
    ],
    "P2": [
        "P2_executor_controlled_failure_text_is_returned_and_persisted",
        "P2_test_crypto_and_receipt_interfaces_do_not_fail_closed_on_malformed_provider_outputs",
    ],
}
EXPECTED_FINDING_HASHES = {
    "P1_processing_is_not_durable_and_executor_reexecution_is_possible": "fcf1a3ad2acbc2d5d69decd37fa9a453dfba09585206bb6b62a560f7aeca53ac",
    "P1_audit_chain_allows_truncation_and_does_not_commit_receipts": "aa358f479e224e850e55139415a31913961f1ecc2250c658713974ed77949d52",
    "P1_key_pins_revocation_channel_and_deployment_measurement_are_not_enforced": "61b16fa6e43c9d882237ef515abb386c81a2d4a4877a2db870f755fbfa328aff",
    "P1_historical_exception_status_is_self_asserted_not_current": "d0b213cbf9d3cef667d54115f7a8e48d849f37518a675567b1f867c357cc4655",
    "P1_pre_digest_rejection_accepts_unbound_forged_metadata": "1924cd786ea7b4c64aaed87ea7a8fb7f369e8dfb9caf4b4308667d136feec5ff",
    "P1_recursive_wire_and_result_validation_is_not_bounded_or_exact": "f925b6d2e158555542a6e436f36b98d0aec2248330c6d97f0b105480b206ff20",
    "P1_idempotency_and_nonce_scope_is_not_tenant_safe": "898b441ba3bd9c055809fd2f7f879441574412cce9bea6cf544594e6951cb575",
    "P1_prototype_semantics_and_exact_bundle_are_not_self_bound": "856007862e51464f8a83dcc300ca0bfa640340ba11170f72b0abcfd9aaf15350",
    "P2_executor_controlled_failure_text_is_returned_and_persisted": "b65583e1790607c85834bd100709f8ff76b566c0bd7ed535ada15a58efb141eb",
    "P2_test_crypto_and_receipt_interfaces_do_not_fail_closed_on_malformed_provider_outputs": "68c747cb492891e52f39da5585d900f57b0b841f50f376b4bb5b2b6d19fbf89f",
}
AUTHORITY_KEYS = {
    "prototype_mutation_authorized_by_this_review",
    "reference_prototype_acceptance_authorized",
    "deployed_trust_foundation_authorized",
    "network_deployment_authorized",
    "production_cryptography_authorized",
    "production_data_consumption_authorized",
    "feature_value_access_authorized",
    "outcome_value_access_authorized",
    "model_authorized",
    "calibration_authorized",
    "backtest_authorized",
    "live_prediction_authorized",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}
TOP_LEVEL_FIELDS = set(EXPECTED_IDENTITY) | {
    "bindings",
    "review_boundary",
    "verdict",
    "attack_evidence",
    "findings",
    "accepted_components",
    "preserved_authorities",
    "verification",
}


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"PIT trust-service v1 review {message}")


def _exact(actual: Any, expected: Any, label: str) -> None:
    _require(type(actual) is type(expected) and actual == expected, f"{label} differs")


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    _exact(bindings, EXPECTED_BINDINGS, "bindings")
    root = repo_root.resolve()
    for binding in EXPECTED_BINDINGS.values():
        relative = Path(binding["path"])
        path = repo_root / relative
        _require(
            not relative.is_absolute()
            and ".." not in relative.parts
            and not path.is_symlink()
            and path.is_file()
            and root in path.resolve().parents
            and hashlib.sha256(path.read_bytes()).hexdigest() == binding["sha256"],
            "binding is missing or changed",
        )


def _validate_findings(findings: Any) -> None:
    _require(isinstance(findings, Mapping), "findings are not a mapping")
    _exact(set(findings), set(EXPECTED_FINDING_IDS), "finding severities")
    fields = {"finding_id", "severity", "finding", "evidence", "required_remediation"}
    for severity, ids in EXPECTED_FINDING_IDS.items():
        entries = findings[severity]
        _require(isinstance(entries, list), f"{severity} findings are not a list")
        _exact([entry.get("finding_id") for entry in entries], ids, f"{severity} finding ids")
        for entry in entries:
            _exact(set(entry), fields, f"{severity} finding fields")
            _exact(entry["severity"], severity, f"{severity} finding severity")
            _exact(
                canonical_hash(entry),
                EXPECTED_FINDING_HASHES[entry["finding_id"]],
                f"{severity} finding content",
            )


def validate_pit_trust_service_v1_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "payload is not a mapping")
    _exact(set(payload), TOP_LEVEL_FIELDS, "top-level fields")
    _exact(canonical_hash(payload), CANONICAL_SHA256, "canonical content")
    _exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    verdict = payload["verdict"]
    _exact(verdict["P0_findings"], 0, "P0 count")
    _exact(verdict["P1_findings"], 8, "P1 count")
    _exact(verdict["P2_findings"], 2, "P2 count")
    for key in (
        "prototype_v1_accepted_as_reference_prototype",
        "prototype_v1_accepted_as_deployed_trust_foundation",
        "prototype_v1_accepted_for_network_or_data_use",
        "prototype_v1_accepted_for_model_or_investment_use",
    ):
        _require(verdict[key] is False, f"verdict {key} opened")
    evidence = payload["attack_evidence"]
    for key in (
        "revoked_client_handshake_accepted",
        "mismatched_public_key_digest_pin_accepted",
        "arbitrary_resigned_channel_binding_accepted",
        "forged_pre_digest_oversize_metadata_accepted",
        "fully_truncated_audit_chain_verified_true",
    ):
        _require(evidence[key] is True, f"attack evidence {key} differs")
    _validate_findings(payload["findings"])
    authorities = payload["preserved_authorities"]
    _exact(set(authorities), AUTHORITY_KEYS, "authority fields")
    _require(all(value is False for value in authorities.values()), "an authority was opened")
    boundary = payload["review_boundary"]
    for key in (
        "prototype_files_edited",
        "network_listener_or_transport_created",
        "prototype_deployed",
        "credentials_certificates_or_production_keys_accessed",
        "provider_endpoints_accessed",
        "database_rows_or_private_payloads_accessed",
        "predictor_feature_outcome_or_portfolio_values_accessed",
        "model_calibration_backtest_or_live_prediction_run",
        "allocation_order_or_trade_run",
    ):
        _require(boundary[key] is False, f"review boundary {key} differs")
    return {
        "valid": True,
        "verdict": "prototype_v1_rejected_as_reference_prototype",
        "P0_findings": 0,
        "P1_findings": 8,
        "P2_findings": 2,
        "reference_prototype_accepted": False,
        "deployed_foundation_accepted": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_trust_service_v1_review(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_pit_trust_service_v1_review(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

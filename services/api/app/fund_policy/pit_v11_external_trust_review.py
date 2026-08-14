"""Strict validator for the additive independent PIT v11 protocol review."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-pit-v11-external-trust-protocol-independent-review-2026-08-08.json"
)
CANONICAL_SHA256 = "91e281bedea625432368f726454ccd3d69608b98aa8ae4bf71b3b674d45b3623"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v11_external_trust_protocol_independent_review",
    "review_version": "stage3-pit-v11-external-trust-protocol-review:v1",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_v11_rejected_as_implementable_external_trust_protocol_architecture_contract",
    "purpose": "record_an_additive_exact_package_results_blind_adversarial_review_of_PIT_v11_without_mutating_v11_creating_a_service_or_opening_any_data_model_or_investment_authority",
    "additive_review_only": True,
}
EXPECTED_BINDINGS = {
    "pit_v11_contract": {
        "path": "docs/fund/stage3-pit-v11-external-trust-protocol-contract-2026-08-08.json",
        "sha256": "59d993f45dcace1184ce4aea56a140eb2aba27d2b18e5a9a85a85da5e50f99b9",
        "role": "reviewed_v11_protocol_contract_unchanged",
    },
    "pit_v11_validator": {
        "path": "services/api/app/fund_policy/pit_v11_external_trust_contract.py",
        "sha256": "182547cf651b89a63e193153d7410c97a4b6f3e4d2d74f042bcb3e53cba0bd89",
        "role": "reviewed_v11_strict_validator_unchanged",
    },
    "pit_v11_tests": {
        "path": "services/api/tests/test_pit_v11_external_trust_contract.py",
        "sha256": "3c525357d46677b4d37022e3e0831ebe2ebd16405550288da487fff4244efe3a",
        "role": "reviewed_v11_protocol_mutation_tests_unchanged",
    },
}
EXPECTED_FINDING_IDS = {
    "P1": [
        "P1_semantic_rebinding_remains_materially_incomplete",
        "P1_retry_conflict_and_in_progress_results_lack_an_exact_commit_model",
        "P1_audit_chain_and_cross_store_atomicity_are_not_implementable_as_specified",
        "P1_client_key_trust_does_not_cover_receipt_audit_keys_or_the_service_registry_root",
        "P1_historical_exception_authority_is_not_bound_to_committed_results",
        "P1_unsigned_u64_json_numbers_break_cross_language_canonicalization",
    ],
    "P2": ["P2_invalid_and_pre_digest_failure_delivery_is_underspecified"],
}
EXPECTED_FINDING_HASHES = {
    "P1_semantic_rebinding_remains_materially_incomplete": "5e444f4a34ee7e925bbdd73cd4820430f542220fa38c81ebdb349e900757faa5",
    "P1_retry_conflict_and_in_progress_results_lack_an_exact_commit_model": "c6680493505074ca6921ce11e54e14bdba205ca3ba95dd8640798e4e593a981e",
    "P1_audit_chain_and_cross_store_atomicity_are_not_implementable_as_specified": "cc5e3b47491606d091fc001fd6a904086b1465a5077621ca07ff25e444386110",
    "P1_client_key_trust_does_not_cover_receipt_audit_keys_or_the_service_registry_root": "c1a69cc3815a9b33da52e2f13dca9c1f02000087050e2bb897d8fef203aacb49",
    "P1_historical_exception_authority_is_not_bound_to_committed_results": "a0a1209a3ebee6fcce867f04866942c546e9bf9d3d809f0008d14b66b93b48d1",
    "P1_unsigned_u64_json_numbers_break_cross_language_canonicalization": "8b450b6b7932554938a502712e1f54d8a8c60aa2945fc79de328c3fa1c147768",
    "P2_invalid_and_pre_digest_failure_delivery_is_underspecified": "078e02b746d47fa2ef58d28b2e8fa46a4aaa9f10773232c9f80578779bfff916",
}
AUTHORITY_KEYS = {
    "v11_mutation_authorized_by_this_review",
    "architecture_contract_acceptance_authorized",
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
TOP_LEVEL_FIELDS = set(EXPECTED_IDENTITY) | {
    "bindings",
    "review_boundary",
    "verdict",
    "attack_evidence",
    "findings",
    "v10_finding_reassessment",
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
        raise ValueError(f"PIT v11 external trust review {message}")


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
    for severity, expected_ids in EXPECTED_FINDING_IDS.items():
        entries = findings[severity]
        _require(isinstance(entries, list), f"{severity} findings are not a list")
        _exact([item.get("finding_id") for item in entries], expected_ids, f"{severity} finding ids")
        for item in entries:
            _exact(set(item), fields, f"{severity} finding fields")
            _exact(item["severity"], severity, f"{severity} finding severity")
            _exact(canonical_hash(item), EXPECTED_FINDING_HASHES[item["finding_id"]], f"{severity} finding content")


def validate_pit_v11_external_trust_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "payload is not a mapping")
    _exact(set(payload), TOP_LEVEL_FIELDS, "top-level fields")
    _exact(canonical_hash(payload), CANONICAL_SHA256, "canonical content")
    _exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    verdict = payload["verdict"]
    _require(verdict["v11_material_findings_present"] is True, "material finding verdict differs")
    for key in (
        "v11_accepted_as_implementable_architecture_contract",
        "v11_accepted_as_service_implementation_or_deployment_evidence",
        "v11_production_service_or_data_use_accepted",
        "v11_model_calibration_or_investment_use_accepted",
    ):
        _require(verdict[key] is False, f"verdict {key} opened")
    evidence = payload["attack_evidence"]
    _exact(evidence["semantic_rebinding_attacks_run"], 6, "attack count")
    _exact(evidence["semantic_rebinding_attacks_accepted_by_v11_validator"], 6, "accepted attack count")
    _require(evidence["authority_escalation_observed"] is False, "authority escalation evidence differs")
    _validate_findings(payload["findings"])
    authorities = payload["preserved_authorities"]
    _exact(set(authorities), AUTHORITY_KEYS, "authority fields")
    _require(all(value is False for value in authorities.values()), "an authority was opened")
    boundary = payload["review_boundary"]
    for key in (
        "real_service_created",
        "credentials_certificates_or_keys_accessed",
        "real_predictor_values_accessed",
        "outcome_values_accessed",
        "database_rows_accessed",
        "provider_endpoints_accessed",
        "private_payload_bytes_accessed",
        "calibration_run",
        "backtest_run",
        "allocation_run",
        "reviewed_v11_files_edited",
    ):
        _require(boundary[key] is False, f"review boundary {key} differs")
    return {
        "valid": True,
        "verdict": "v11_rejected_as_implementable_external_trust_protocol_architecture_contract",
        "P1_findings": 6,
        "P2_findings": 1,
        "semantic_rebinding_attacks_accepted": 6,
        "service_or_deployment_evidence": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v11_external_trust_review(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_pit_v11_external_trust_review(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

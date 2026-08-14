"""Strict validator for the additive independent PIT v12 protocol review."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-pit-v12-external-trust-protocol-independent-review-2026-08-08.json"
)
CANONICAL_SHA256 = "ff55ac0071c038e4818f0becb17d2f6c8a1ff4f92bc330a342858039c4488109"
EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v12_external_trust_protocol_independent_review",
    "review_version": "stage3-pit-v12-external-trust-protocol-review:v1",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_v12_rejected_as_implementable_external_trust_protocol_architecture_contract",
    "purpose": "record_an_additive_exact_package_results_blind_adversarial_review_of_PIT_v12_and_every_bound_v11_finding_without_mutating_v12_or_opening_service_data_model_or_investment_authority",
    "additive_review_only": True,
}
EXPECTED_BINDINGS = {
    "pit_v12_contract": {
        "path": "docs/fund/stage3-pit-v12-external-trust-protocol-contract-2026-08-08.json",
        "sha256": "b111d8a692201dbeaa10e5d51e0f49d429210760df955ae63fe4b4f6a3686622",
        "role": "reviewed_v12_protocol_contract_unchanged",
    },
    "pit_v12_validator": {
        "path": "services/api/app/fund_policy/pit_v12_external_trust_contract.py",
        "sha256": "cbf2283c8ef97635d0587f36f5458b660c9a3470f3ac8458992b62b9b8a43764",
        "role": "reviewed_v12_frozen_body_validator_unchanged",
    },
    "pit_v12_tests": {
        "path": "services/api/tests/test_pit_v12_external_trust_contract.py",
        "sha256": "121828f77ea091cb8ead7a392fa36520d5cc545f48e113bd6daf979feaeb3896",
        "role": "reviewed_v12_protocol_tests_unchanged",
    },
}
EXPECTED_FINDING_IDS = {
    "P1": [
        "P1_exact_schemas_depend_on_undefined_recursive_wire_types",
        "P1_admission_order_and_transition_table_are_not_total",
        "P1_audit_schema_cannot_encode_required_no_artifact_transitions",
        "P1_committed_retry_audit_has_no_exact_observation_artifact_or_receipt",
        "P1_client_attempt_and_handshake_key_trust_are_not_implementable",
        "P1_historical_exception_issuer_and_status_registry_trust_are_missing",
    ],
    "P2": ["P2_oversize_pre_digest_rejection_has_no_bounded_exact_byte_digest_rule"],
}
EXPECTED_FINDING_HASHES = {
    "P1_exact_schemas_depend_on_undefined_recursive_wire_types": "01825b4b6793e822396ba26808bcfa3c179818ebd9ca801d62c44cbe9b05a7df",
    "P1_admission_order_and_transition_table_are_not_total": "604379a892a5059a3aa4553ad9bd53930a19d2116ce0d127230be169f90ac0fb",
    "P1_audit_schema_cannot_encode_required_no_artifact_transitions": "65d9bac96969b053d41dcd82a0cca0182de6a0f013951bd770f8a1077b011c84",
    "P1_committed_retry_audit_has_no_exact_observation_artifact_or_receipt": "81e870fa8bed133be63030f187cab7428a54a2fa493bd320e942521abc31d45f",
    "P1_client_attempt_and_handshake_key_trust_are_not_implementable": "fac1fd273f1304193c7e2f34ef5f99b04a701bc396019132bd462bac23036952",
    "P1_historical_exception_issuer_and_status_registry_trust_are_missing": "4f20bf042e81e5975e466ac2d2ac71ed0388770dfe9a344e9b7f1243867f0000",
    "P2_oversize_pre_digest_rejection_has_no_bounded_exact_byte_digest_rule": "2670da2b45d969f1942eabcda5f91da3d7bc413c4d8ef58d04a6643eeadc6361",
}
AUTHORITY_KEYS = {
    "v12_mutation_authorized_by_this_review",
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
    "v11_finding_reassessment",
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
        raise ValueError(f"PIT v12 external trust review {message}")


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
            _exact(
                canonical_hash(item),
                EXPECTED_FINDING_HASHES[item["finding_id"]],
                f"{severity} finding content",
            )


def validate_pit_v12_external_trust_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    _require(isinstance(payload, Mapping), "payload is not a mapping")
    _exact(set(payload), TOP_LEVEL_FIELDS, "top-level fields")
    _exact(canonical_hash(payload), CANONICAL_SHA256, "canonical content")
    _exact({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY, "identity")
    _validate_bindings(payload["bindings"], repo_root)
    verdict = payload["verdict"]
    _require(verdict["v12_material_findings_present"] is True, "material finding verdict differs")
    for key in (
        "v12_accepted_as_implementable_architecture_contract",
        "v12_accepted_as_service_implementation_or_deployment_evidence",
        "v12_production_service_or_data_use_accepted",
        "v12_model_calibration_or_investment_use_accepted",
    ):
        _require(verdict[key] is False, f"verdict {key} opened")
    evidence = payload["attack_evidence"]
    _exact(evidence["integrity_rebinding_attacks_run"], 7, "attack count")
    _exact(evidence["integrity_rebinding_attacks_rejected_by_frozen_body_validator"], 7, "rejected attack count")
    _require(evidence["authority_escalation_observed"] is False, "authority escalation evidence differs")
    reassessment = payload["v11_finding_reassessment"]
    _exact(len(reassessment), 7, "v11 reassessment count")
    _require(sum(value.startswith("closed_") for value in reassessment.values()) == 2, "v11 closed finding count differs")
    _validate_findings(payload["findings"])
    authorities = payload["preserved_authorities"]
    _exact(set(authorities), AUTHORITY_KEYS, "authority fields")
    _require(all(value is False for value in authorities.values()), "an authority was opened")
    boundary = payload["review_boundary"]
    for key in (
        "real_service_client_or_database_schema_created",
        "credentials_certificates_or_keys_accessed",
        "real_predictor_or_outcome_values_accessed",
        "database_rows_or_private_payloads_accessed",
        "provider_endpoints_accessed",
        "calibration_backtest_or_live_prediction_run",
        "allocation_order_or_trade_run",
        "reviewed_v12_files_edited",
    ):
        _require(boundary[key] is False, f"review boundary {key} differs")
    return {
        "valid": True,
        "verdict": "v12_rejected_as_implementable_external_trust_protocol_architecture_contract",
        "v11_findings_closed": 2,
        "v11_findings_not_or_partially_closed": 5,
        "P1_findings": 6,
        "P2_findings": 1,
        "integrity_rebinding_attacks_rejected": 7,
        "service_or_deployment_evidence": False,
        "value_access_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v12_external_trust_review(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_pit_v12_external_trust_review(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

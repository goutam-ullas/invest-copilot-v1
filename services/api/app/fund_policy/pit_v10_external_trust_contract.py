"""Strict validator for the architecture-only PIT v10 protocol contract.

This module creates no service, client, transport, credential, key, parser,
resolver, data-access path, feature value, or model authority.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = (
    REPO_ROOT
    / "docs/fund/stage3-pit-v10-external-trust-protocol-contract-2026-08-08.json"
)
CANONICAL_SHA256 = "949aed1da04512ba1cb45bd029d38f1995dff5313cd52d11d7e21a1f55836f53"

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_pit_v10_external_trust_protocol_contract",
    "contract_version": "stage3-pit-external-trust-protocol:v10-architecture-candidate",
    "as_of_date": "2026-08-08",
    "owner_profile_id": "pilot_project_owner_personal_fund",
    "research_profile_id": "account_independent_v1",
    "status": "results_blind_architecture_only_protocol_contract_withheld_pending_independent_review_deployment_attestation_and_owner_acceptance",
    "purpose": "freeze_an_implementable_external_PIT_trust_service_wire_protocol_without_creating_deploying_or_authorizing_a_service_data_access_model_or_investment_action",
}

SECTION_SHA256 = {
    "bindings": "6439e4107529aa11a0f72a352519738eeecb078b0544fa2790d3d1b6cf340cf8",
    "architecture_boundary": "c7564e1b2611d9833046dfe25a68cdb81f225ed201cd34b4a15a5e843f09769a",
    "wire_encoding_contract": "1fcda6b27416bd869b5c7ab1e7aefc107c76bb32e83d2e6cc117c264bb4aa6d8",
    "request_contract": "faed3a488487cd6fd2b698d23ae0a8fa84ba25edf53aa9b2395b383e95703dbc",
    "result_contract": "f910bba240d090724ed08f26bb532a595619fba30f4cab3978c835df6f08cb6f",
    "response_and_signature_contract": "41e33b4cf05b098f3c73f36554c9135be72395f2d4ec4d7ce92fe7bd95e38d44",
    "policy_epoch_and_rollback_contract": "dde67674babfaaa7b95dd895deb1d20b36db5e8bc63d8ad44c6db8e8c4d22c5b",
    "authorization_contract": "74e5df49a6ca16731e59969f3477d7ae559a68a24783789491baab7326ca9a51",
    "resource_control_contract": "9f8b2c01062d6c0e13e794f7bd1b767398c9eee91398af5634789f9b042fdad9",
    "atomic_commit_contract": "c97afbac12fbf7bd7497be7d8ce3f0e0f6795bc10dc941a1264d9fb032256fdb",
    "deployment_and_review_gates": "4361847e861b717b4521594b7d7fed689ac2bc6fbfc48cd2535234a0eed0f486",
    "results_blind_boundary": "46bf563fcf58e14e6521c54036ffd62c3da587c07c1e15dc9a7cfa2745b52f68",
    "authority": "74c8ff12e4bf7707edbd9938e960119fc4ddcf752dc71e9a63a1f400a9375545",
}

TOP_LEVEL_FIELDS = set(EXPECTED_IDENTITY) | set(SECTION_SHA256)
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
FALSE_DEPLOYMENT_KEYS = {
    "independent_v10_review_passed",
    "bundle_hash_closed",
    "service_implemented",
    "deployment_attested",
    "penetration_test_passed",
    "owner_acceptance_recorded",
}


def canonical_hash(value: Any) -> str:
    encoded = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _validate_binding(payload: Mapping[str, Any], repo_root: Path) -> None:
    expected = {
        "pit_v9_independent_review": {
            "path": "docs/fund/stage3-pit-v9-external-trust-service-independent-review-2026-08-07.json",
            "sha256": "0175afa894a8fbd270165b3ed279f4863286e53f0abae76f63923227698f33f0",
            "role": "binding_rejection_and_complete_required_v10_remediation",
        }
    }
    if payload != expected:
        raise ValueError("PIT v10 binding differs")
    binding = payload["pit_v9_independent_review"]
    relative = Path(binding["path"])
    path = repo_root / relative
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or path.is_symlink()
        or repo_root not in path.resolve().parents
        or not path.is_file()
        or hashlib.sha256(path.read_bytes()).hexdigest() != binding["sha256"]
    ):
        raise ValueError("PIT v10 bound v9 review is missing or changed")


def validate_pit_v10_external_trust_contract(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) != TOP_LEVEL_FIELDS:
        raise ValueError("PIT v10 top-level fields differ")
    if canonical_hash(payload) != CANONICAL_SHA256:
        raise ValueError("PIT v10 differs from canonical content")
    if {key: payload[key] for key in EXPECTED_IDENTITY} != EXPECTED_IDENTITY:
        raise ValueError("PIT v10 identity differs")

    for section, expected_digest in SECTION_SHA256.items():
        if canonical_hash(payload[section]) != expected_digest:
            raise ValueError(f"PIT v10 {section} semantics differ")

    _validate_binding(payload["bindings"], repo_root)

    request_fields = payload["request_contract"]["exact_fields"]
    for required in ("request_id", "idempotency_key", "request_digest"):
        if request_fields.count(required) != 1:
            raise ValueError("PIT v10 request identity fields differ")

    response = payload["response_and_signature_contract"]
    required_response_bindings = {
        "request_digest",
        "feature_contract_digest",
        "service_deployment_digest",
        "signed_at",
        "result_payload",
        "result_reference",
        "service_signature",
    }
    if not required_response_bindings.issubset(response["exact_fields"]):
        raise ValueError("PIT v10 signed response bindings differ")
    if "service_signature_field_omitted" not in response["signature_input"]:
        raise ValueError("PIT v10 signature envelope is self-referential")

    deployment = payload["deployment_and_review_gates"]
    if any(deployment[key] is not False for key in FALSE_DEPLOYMENT_KEYS):
        raise ValueError("PIT v10 deployment state differs")

    blind = payload["results_blind_boundary"]
    if any(value is not False for value in blind.values()):
        raise ValueError("PIT v10 results-blind boundary differs")

    authority = payload["authority"]
    if (
        set(authority) != CLOSED_AUTHORITY_KEYS | {"architecture_contract_complete"}
        or authority["architecture_contract_complete"] is not True
        or any(authority[key] is not False for key in CLOSED_AUTHORITY_KEYS)
    ):
        raise ValueError("PIT v10 authority differs")

    return {
        "valid": True,
        "status": "withheld_results_blind_architecture_only_protocol_contract",
        "v9_review_bound": True,
        "service_implemented": False,
        "deployment_attested": False,
        "production_data_authorized": False,
        "value_access_authorized": False,
        "model_authorized": False,
        "allocation_authorized": False,
        "trades_authorized": False,
    }


def load_and_validate_pit_v10_external_trust_contract(
    path: Path = DEFAULT_PATH, *, repo_root: Path = REPO_ROOT
) -> dict[str, Any]:
    return validate_pit_v10_external_trust_contract(
        json.loads(path.read_text(encoding="utf-8")), repo_root=repo_root
    )

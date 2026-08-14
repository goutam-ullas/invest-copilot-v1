"""Strict validator for the final bounded DEXUSEU snapshot v3 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-dexuseu-current-history-snapshot-v3-independent-review-2026-08-08.json"
)
CANONICAL_FILE_SHA256 = "eb9a873dce931eb42e3bb92cdc8a8e88679d4c66743368450943e0cfaa7de63b"

EXPECTED_BINDINGS = {
    "v3_contract": (
        "docs/fund/stage3-dexuseu-current-history-snapshot-contract-v3-2026-08-08.json",
        "119a33b65344d91393ee738c2b6bceaae49a905223497f449464e30c93cae906",
        "reviewed_v3_contract_exact_bytes",
    ),
    "v3_implementation": (
        "services/api/app/fund_policy/dexuseu_current_history_snapshot_v3.py",
        "b89b8c1514f813a855341c0f9a39c0c47b2035ba536a24b915e86b63f82cfd75",
        "reviewed_v3_implementation_exact_bytes",
    ),
    "v3_tests": (
        "services/api/tests/test_dexuseu_current_history_snapshot_v3.py",
        "26c2c321628e7de3755ecfd3fcf7660450e2e198abfc340b877cd4db89be9276",
        "reviewed_v3_focused_tests_exact_bytes",
    ),
    "v2_independent_review": (
        "docs/fund/stage3-dexuseu-current-history-snapshot-v2-independent-review-2026-08-08.json",
        "6216fa9fc4b811dceb5c41b21c9bb12a27150a9569282a94718137bcf0251683",
        "v3_bound_predecessor_review_exact_bytes",
    ),
    "v2_secure_storage_dependency": (
        "services/api/app/fund_policy/dexuseu_current_history_snapshot_v2.py",
        "61dea1d405c8699f678b49886708fd4f5c5a06bb2dc9fdd2f920c406e76c321c",
        "v3_bound_dirfd_storage_dependency_exact_bytes",
    ),
    "raw_archive_dependency": (
        "services/api/app/fund_policy/raw_source_archive.py",
        "ae5d0fdab8234bf69153cd83d1f411ecdd4e3a887cfd62fd71b47842e8251ae5",
        "v3_bound_archive_dependency_exact_bytes",
    ),
}

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_dexuseu_current_history_snapshot_v3_independent_review",
    "review_version": "dexuseu-current-history-snapshot-v3-review:v1",
    "as_of_date": "2026-08-08",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "final_bounded_independent_review_complete_v3_retrieval_rejected_downstream_closed",
    "purpose": "review_the_exact_v3_owner_gate_live_value_free_identity_transport_stable_retry_attempt_lineage_and_secure_transaction_package_without_modifying_v3",
    "additive_review_only": True,
}

EXPECTED_FINDINGS = [
    ("P1_LIVE_RELEASE_SOURCE_RESPONSE_INCOMPATIBLE", "P1"),
    ("P1_NESTED_CREDENTIAL_ENCODING_BYPASSES_BOUNDED_SCANNER", "P1"),
    ("P1_OWNER_ACCEPTANCE_LIFECYCLE_OMITS_FINAL_REVIEW", "P1"),
    ("P1_STORED_ATTESTATION_CAN_BE_SEMANTICALLY_REBOUND", "P1"),
    ("P2_ATTEMPT_APPEND_ONLY_HISTORY_IS_NOT_FULLY_VERIFIED", "P2"),
    ("P2_ACTUAL_WIRE_REQUEST_RECEIPT_RELATION_REMAINS_UNVERIFIED", "P2"),
    ("P2_OWNER_ACCEPTANCE_IS_MUTABLE_UNSIGNED_REPOSITORY_STATE", "P2"),
    ("P2_STABLE_ARCHIVE_USES_SYNTHETIC_RETRIEVAL_TIMESTAMP", "P2"),
]

EXPECTED_VERDICT = {
    "v3_material_findings_present": True,
    "provider_retrieval_execution_accepted": False,
    "live_metadata_source_release_compatibility_accepted": False,
    "owner_acceptance_gate_and_lifecycle_accepted": False,
    "stable_content_and_attempt_foundation_accepted": False,
    "secure_transaction_primitives_accepted_for_this_exact_platform": True,
    "downstream_date_use_accepted": False,
    "historical_PIT_macro_model_allocation_or_trading_use_accepted": False,
    "required_disposition": "do_not_create_owner_acceptance_or_run_full_provider_retrieval_build_a_narrow_additive_successor_and_review_it",
}

AUTHORITY_FIELDS = {
    "provider_retrieval_authorized",
    "live_observation_value_access_authorized",
    "owner_acceptance_creation_authorized",
    "downstream_date_use_authorized",
    "historical_PIT_authorized",
    "macro_feature_authorized",
    "outcome_translation_authorized",
    "return_computation_authorized",
    "model_or_calibration_authorized",
    "holdout_access_authorized",
    "winner_selection_authorized",
    "allocation_authorized",
    "capital_deployment_authorized",
    "orders_authorized",
    "trades_authorized",
}


def _strict(actual: Any, expected: Any) -> bool:
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(actual) == set(expected) and all(
            _strict(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _strict(left, right) for left, right in zip(actual, expected)
        )
    return actual == expected


def _validate_bindings(bindings: Any, repo_root: Path) -> None:
    if not isinstance(bindings, Mapping) or set(bindings) != set(EXPECTED_BINDINGS):
        raise ValueError("DEXUSEU v3 review binding registry differs")
    root = repo_root.resolve()
    for key, (relative_name, digest, role) in EXPECTED_BINDINGS.items():
        expected = {"path": relative_name, "sha256": digest, "role": role}
        if not _strict(bindings[key], expected):
            raise ValueError("DEXUSEU v3 review binding identity differs")
        relative = Path(relative_name)
        path = repo_root / relative
        resolved = path.resolve()
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.is_symlink()
            or root not in resolved.parents
            or not resolved.is_file()
            or hashlib.sha256(resolved.read_bytes()).hexdigest() != digest
        ):
            raise ValueError("DEXUSEU v3 reviewed package is missing or changed")


def validate_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_fields = {
        *EXPECTED_IDENTITY,
        "bindings",
        "review_boundary",
        "live_value_free_compatibility",
        "attack_evidence",
        "severity_counts",
        "findings",
        "v2_finding_reassessment",
        "positive_controls",
        "verdict",
        "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("DEXUSEU v3 review fields differ")
    if not _strict({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY):
        raise ValueError("DEXUSEU v3 review identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    if not _strict(payload["severity_counts"], {"P0": 0, "P1": 4, "P2": 4, "P3": 0}):
        raise ValueError("DEXUSEU v3 review severity counts differ")
    findings = payload["findings"]
    if (
        not isinstance(findings, list)
        or len(findings) != len(EXPECTED_FINDINGS)
        or [(item.get("id"), item.get("severity")) for item in findings] != EXPECTED_FINDINGS
        or any(set(item) != {"id", "severity", "finding", "required_remediation"} for item in findings)
    ):
        raise ValueError("DEXUSEU v3 review findings differ")
    boundary = payload["review_boundary"]
    if (
        boundary.get("reviewed_v3_files_edited") is not False
        or boundary.get("live_observation_endpoint_accessed") is not False
        or boundary.get("live_observation_or_FX_values_accessed") is not False
        or boundary.get("live_series_metadata_endpoint_accessed") is not True
        or boundary.get("live_series_release_endpoint_accessed") is not True
        or boundary.get("live_release_source_endpoint_accessed") is not True
    ):
        raise ValueError("DEXUSEU v3 review boundary differs")
    live = payload["live_value_free_compatibility"]
    required_live = {
        "series_metadata_HTTP_status": 200,
        "series_release_HTTP_status": 200,
        "release_source_HTTP_status": 200,
        "series_metadata_passes_v3_exact_validator": True,
        "series_release_passes_v3_exact_validator": True,
        "release_source_passes_v3_exact_validator": False,
        "live_release_source_link": "https://www.federalreserve.gov",
        "official_release_sources_API_has_no_pagination_parameters_or_response_fields": True,
        "live_observation_compatibility_tested": False,
    }
    if any(live.get(key) != value for key, value in required_live.items()):
        raise ValueError("DEXUSEU v3 live compatibility evidence differs")
    attacks = payload["attack_evidence"]
    required_true = {
        "four_layer_percent_encoded_credential_echo_accepted_by_scanner",
        "canonical_owner_acceptance_can_validate_without_binding_v3_final_review",
        "stored_attestation_semantics_and_marker_hash_can_be_rebound_without_changing_stable_content_id",
        "tampered_stored_attestation_passes_v3_content_verification",
        "actual_wire_request_hash_is_not_recomputed_from_request_and_credential",
        "deleted_or_unrelated_attempt_lineage_is_not_detected_by_stable_content_verification",
        "live_release_source_response_rejected",
        "same_content_new_receipt_keeps_stable_content_identity",
        "same_batch_different_response_content_rejected",
    }
    if any(attacks.get(key) is not True for key in required_true):
        raise ValueError("DEXUSEU v3 attack evidence differs")
    if attacks.get("v1_symlink_escape_reproduced") is not False or attacks.get(
        "authority_escalation_observed"
    ) is not False:
        raise ValueError("DEXUSEU v3 attack disposition differs")
    if not _strict(payload["verdict"], EXPECTED_VERDICT):
        raise ValueError("DEXUSEU v3 review verdict differs")
    authority = payload["preserved_authority"]
    if not isinstance(authority, Mapping) or set(authority) != AUTHORITY_FIELDS:
        raise ValueError("DEXUSEU v3 review authority fields differ")
    if any(value is not False for value in authority.values()):
        raise ValueError("DEXUSEU v3 review authority differs")
    return {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "downstream_use_accepted": False,
        "secure_transaction_primitives_accepted": True,
        "open_P1_findings": 4,
        "open_P2_findings": 4,
        "trades_authorized": False,
    }


def load_and_validate_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    if path.resolve() != DEFAULT_PATH.resolve():
        raise ValueError("DEXUSEU v3 review must use the canonical path")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CANONICAL_FILE_SHA256:
        raise ValueError("DEXUSEU v3 review exact bytes differ")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("DEXUSEU v3 review is invalid JSON") from exc
    return validate_review(payload)

"""Strict validator for the additive DEXUSEU snapshot package review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-dexuseu-current-history-snapshot-independent-review-2026-08-08.json"
)
CANONICAL_FILE_SHA256 = "44d3b0b738f3cc6c3ad929be70517c71aa43db44ac373b0823c66a8fcf4f9b78"

EXPECTED_BINDINGS = {
    "snapshot_contract": {
        "path": "docs/fund/stage3-dexuseu-current-history-snapshot-contract-2026-08-08.json",
        "sha256": "e5f43727093a622314799b85f63fb37e42d6335a4dcb5a1a1aaf0b2d0e084668",
        "role": "reviewed_provider_snapshot_contract_exact_bytes",
    },
    "snapshot_implementation": {
        "path": "services/api/app/fund_policy/dexuseu_current_history_snapshot.py",
        "sha256": "925a2c29b4a9d4f12c6d588b4ab8e2240dc6accbec1cf74ecf00448f1b8a340e",
        "role": "reviewed_offline_validator_and_sealer_exact_bytes",
    },
    "snapshot_tests": {
        "path": "services/api/tests/test_dexuseu_current_history_snapshot.py",
        "sha256": "008b5d1c40bfda5206894b0de6401d9157744a012ff6e290796f02b4aba9a04a",
        "role": "reviewed_focused_tests_exact_bytes",
    },
}

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_dexuseu_current_history_snapshot_independent_review",
    "review_version": "dexuseu-current-history-snapshot-review:v1",
    "as_of_date": "2026-08-08",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_retrieval_execution_rejected_downstream_use_closed",
    "purpose": "additively_review_the_exact_DEXUSEU_current_history_snapshot_package_without_retrieving_provider_values_or_mutating_reviewed_files",
    "additive_review_only": True,
}

EXPECTED_SEVERITY_COUNTS = {"P0": 0, "P1": 3, "P2": 4, "P3": 0}
EXPECTED_FINDING_IDS = [
    "P1_PREDICTABLE_TEMPORARY_SYMLINK_ESCAPE",
    "P1_TRANSPORT_PROVENANCE_NOT_AUTHENTICATED",
    "P1_SNAPSHOT_TEMPORAL_BOUNDARY_NOT_ENFORCED",
    "P2_RELEASE_AND_SOURCE_IDENTITY_INCOMPLETE",
    "P2_REQUEST_SEMANTICS_RELY_ON_DEFAULTS",
    "P2_EXACT_METADATA_SCHEMA_REJECTS_DOCUMENTED_OPTIONAL_FIELD_OMISSION",
    "P2_ARCHIVE_PUBLICATION_AND_ATTESTATION_NOT_TRANSACTIONAL",
]
EXPECTED_VERDICT = {
    "reviewed_package_may_remain_as_non_authoritative_draft": True,
    "provider_retrieval_execution_accepted": False,
    "offline_sealing_security_accepted": False,
    "date_only_attestation_accepted_for_downstream_use": False,
    "historical_PIT_or_macro_feature_use_accepted": False,
    "model_calibration_allocation_or_trading_use_accepted": False,
    "required_disposition": "build_an_additive_v2_successor_and_obtain_independent_review_before_retrieval",
}
AUTHORITY_FIELDS = {
    "provider_retrieval_authorized",
    "source_value_access_authorized",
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


def canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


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
    if not _strict(bindings, EXPECTED_BINDINGS):
        raise ValueError("DEXUSEU snapshot review bindings differ")
    root = repo_root.resolve()
    for binding in EXPECTED_BINDINGS.values():
        relative = Path(binding["path"])
        path = repo_root / relative
        resolved = path.resolve()
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or path.is_symlink()
            or root not in resolved.parents
            or not resolved.is_file()
            or hashlib.sha256(resolved.read_bytes()).hexdigest() != binding["sha256"]
        ):
            raise ValueError("DEXUSEU snapshot reviewed package is missing or changed")


def validate_review(
    payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT, verify_file_hash: bool = False
) -> dict[str, Any]:
    expected_fields = {
        *EXPECTED_IDENTITY,
        "bindings",
        "review_boundary",
        "provider_compatibility_evidence",
        "attack_evidence",
        "severity_counts",
        "findings",
        "positive_controls",
        "verdict",
        "required_successor_controls",
        "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("DEXUSEU snapshot review fields differ")
    if verify_file_hash:
        raw = DEFAULT_PATH.read_bytes()
        if hashlib.sha256(raw).hexdigest() != CANONICAL_FILE_SHA256:
            raise ValueError("DEXUSEU snapshot review exact bytes differ")
    if not _strict({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY):
        raise ValueError("DEXUSEU snapshot review identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    if not _strict(payload["severity_counts"], EXPECTED_SEVERITY_COUNTS):
        raise ValueError("DEXUSEU snapshot review severity counts differ")
    findings = payload["findings"]
    if (
        not isinstance(findings, list)
        or [item.get("id") for item in findings if isinstance(item, Mapping)]
        != EXPECTED_FINDING_IDS
        or [item.get("severity") for item in findings]
        != ["P1", "P1", "P1", "P2", "P2", "P2", "P2"]
        or any(set(item) != {"id", "severity", "finding", "required_remediation"} for item in findings)
    ):
        raise ValueError("DEXUSEU snapshot review findings differ")
    attacks = payload["attack_evidence"]
    required_attacks = {
        "future_observation_after_snapshot_accepted",
        "future_observation_end_after_snapshot_accepted",
        "predictable_temporary_symlink_can_redirect_raw_archive_bytes_outside_owner_root",
        "result_can_name_a_raw_archive_path_that_is_a_symlink_outside_owner_root",
        "caller_supplied_retrieval_time_content_type_and_response_bytes_have_no_authenticated_transport_receipt",
        "valid_documented_metadata_without_optional_notes_rejected",
    }
    if not isinstance(attacks, Mapping) or any(attacks.get(key) is not True for key in required_attacks):
        raise ValueError("DEXUSEU snapshot review attack evidence differs")
    if attacks.get("authority_escalation_observed") is not False:
        raise ValueError("DEXUSEU snapshot review attack authority differs")
    if not _strict(payload["verdict"], EXPECTED_VERDICT):
        raise ValueError("DEXUSEU snapshot review verdict differs")
    controls = payload["required_successor_controls"]
    if not isinstance(controls, Mapping) or set(controls) != {
        "transport_receipt", "snapshot_boundary", "request_completeness",
        "filesystem_security", "metadata_identity", "response_compatibility",
        "transactionality", "resource_bounds", "new_independent_review_required",
    } or controls["new_independent_review_required"] is not True:
        raise ValueError("DEXUSEU snapshot successor controls differ")
    authority = payload["preserved_authority"]
    if not isinstance(authority, Mapping) or set(authority) != AUTHORITY_FIELDS:
        raise ValueError("DEXUSEU snapshot review authority fields differ")
    if any(value is not False for value in authority.values()):
        raise ValueError("DEXUSEU snapshot review authority differs")
    return {
        "valid": True,
        "retrieval_execution_accepted": False,
        "downstream_use_accepted": False,
        "open_P1_findings": 3,
        "open_P2_findings": 4,
        "trades_authorized": False,
    }


def load_and_validate_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    raw = path.read_bytes()
    if path.resolve() != DEFAULT_PATH.resolve():
        raise ValueError("DEXUSEU snapshot review must use the canonical path")
    if hashlib.sha256(raw).hexdigest() != CANONICAL_FILE_SHA256:
        raise ValueError("DEXUSEU snapshot review exact bytes differ")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("DEXUSEU snapshot review is invalid JSON") from exc
    return validate_review(payload, verify_file_hash=False)

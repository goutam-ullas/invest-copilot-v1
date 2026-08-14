"""Strict validator for the additive DEXUSEU current-history v2 review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_PATH = REPO_ROOT / (
    "docs/fund/stage3-dexuseu-current-history-snapshot-v2-independent-review-2026-08-08.json"
)
CANONICAL_FILE_SHA256 = "6216fa9fc4b811dceb5c41b21c9bb12a27150a9569282a94718137bcf0251683"

EXPECTED_BINDINGS = {
    "v2_contract": (
        "docs/fund/stage3-dexuseu-current-history-snapshot-contract-v2-2026-08-08.json",
        "4ee0f20174a756696f16dc00cd12afa016676186ad82feeb09f1e8161db09904",
        "reviewed_v2_contract_exact_bytes",
    ),
    "v2_implementation": (
        "services/api/app/fund_policy/dexuseu_current_history_snapshot_v2.py",
        "61dea1d405c8699f678b49886708fd4f5c5a06bb2dc9fdd2f920c406e76c321c",
        "reviewed_v2_transport_validator_and_transaction_implementation_exact_bytes",
    ),
    "v2_tests": (
        "services/api/tests/test_dexuseu_current_history_snapshot_v2.py",
        "790c28b863fae9ead7146c7a7773a3727a3182376d475d13f6251ede0492698e",
        "reviewed_v2_focused_tests_exact_bytes",
    ),
    "v1_independent_review": (
        "docs/fund/stage3-dexuseu-current-history-snapshot-independent-review-2026-08-08.json",
        "44d3b0b738f3cc6c3ad929be70517c71aa43db44ac373b0823c66a8fcf4f9b78",
        "bound_v1_findings_for_reassessment",
    ),
    "raw_archive_runtime_dependency": (
        "services/api/app/fund_policy/raw_source_archive.py",
        "ae5d0fdab8234bf69153cd83d1f411ecdd4e3a887cfd62fd71b47842e8251ae5",
        "independently_identified_transitive_runtime_dependency_not_hash_bound_by_v2_contract",
    ),
}

EXPECTED_IDENTITY = {
    "schema_version": "1.0",
    "artifact": "stage3_dexuseu_current_history_snapshot_v2_independent_review",
    "review_version": "dexuseu-current-history-snapshot-v2-review:v1",
    "as_of_date": "2026-08-08",
    "reviewer": "independent_codex_adversarial_reviewer",
    "status": "independent_review_complete_v2_retrieval_execution_rejected_downstream_use_closed",
    "purpose": "review_the_exact_DEXUSEU_v2_transport_validation_and_transaction_package_without_accessing_live_observation_values_or_editing_v2",
    "additive_review_only": True,
}

EXPECTED_FINDINGS = [
    ("P1_LIVE_FRED_RELEASE_SCHEMA_VALUE_INCOMPATIBLE", "P1"),
    ("P1_INDEPENDENT_REVIEW_AUTHORIZATION_IS_FORGEABLE", "P1"),
    ("P1_LIVE_RETRY_IS_NOT_IDEMPOTENT", "P1"),
    ("P1_SECRET_REDACTION_DOES_NOT_COVER_WIRE_ENCODING", "P1"),
    ("P2_PROVIDER_CLOCK_PREFLIGHT_ABSENT", "P2"),
    ("P2_ORIGINATING_SOURCE_ATTESTATION_NOT_VALIDATED", "P2"),
    ("P2_TLS_RECEIPT_SEMANTICS_ARE_SELF_ASSERTED_AND_UNPINNED", "P2"),
    ("P2_TRANSITIVE_ARCHIVE_DEPENDENCY_NOT_HASH_BOUND", "P2"),
]

EXPECTED_VERDICT = {
    "v2_material_findings_present": True,
    "v2_may_remain_as_non_authoritative_results_blind_draft": True,
    "provider_retrieval_execution_accepted": False,
    "live_FRED_compatibility_accepted": False,
    "offline_transaction_foundation_accepted": False,
    "downstream_date_use_accepted": False,
    "historical_PIT_macro_model_allocation_or_trading_use_accepted": False,
    "required_disposition": "build_an_additive_v3_successor_and_obtain_new_independent_review_before_any_full_provider_retrieval",
}

AUTHORITY_FIELDS = {
    "provider_retrieval_authorized",
    "live_observation_value_access_authorized",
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
        raise ValueError("DEXUSEU v2 review binding registry differs")
    root = repo_root.resolve()
    for key, (relative_name, digest, role) in EXPECTED_BINDINGS.items():
        expected = {"path": relative_name, "sha256": digest, "role": role}
        if not _strict(bindings[key], expected):
            raise ValueError("DEXUSEU v2 review binding identity differs")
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
            raise ValueError("DEXUSEU v2 reviewed package is missing or changed")


def validate_review(payload: Mapping[str, Any], *, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    expected_fields = {
        *EXPECTED_IDENTITY,
        "bindings",
        "review_boundary",
        "live_FRED_compatibility",
        "attack_evidence",
        "severity_counts",
        "findings",
        "v1_finding_reassessment",
        "positive_controls",
        "verdict",
        "required_successor_controls",
        "preserved_authority",
    }
    if not isinstance(payload, Mapping) or set(payload) != expected_fields:
        raise ValueError("DEXUSEU v2 review fields differ")
    if not _strict({key: payload[key] for key in EXPECTED_IDENTITY}, EXPECTED_IDENTITY):
        raise ValueError("DEXUSEU v2 review identity differs")
    _validate_bindings(payload["bindings"], repo_root)
    if not _strict(payload["severity_counts"], {"P0": 0, "P1": 4, "P2": 4, "P3": 0}):
        raise ValueError("DEXUSEU v2 review severity counts differ")
    findings = payload["findings"]
    if (
        not isinstance(findings, list)
        or len(findings) != len(EXPECTED_FINDINGS)
        or [(item.get("id"), item.get("severity")) for item in findings] != EXPECTED_FINDINGS
        or any(set(item) != {"id", "severity", "finding", "required_remediation"} for item in findings)
    ):
        raise ValueError("DEXUSEU v2 review findings differ")
    boundary = payload["review_boundary"]
    if (
        boundary.get("live_observation_endpoint_accessed") is not False
        or boundary.get("live_observation_or_FX_values_accessed") is not False
        or boundary.get("live_series_metadata_endpoint_accessed") is not True
        or boundary.get("live_series_release_endpoint_accessed") is not True
        or boundary.get("reviewed_v2_files_edited") is not False
    ):
        raise ValueError("DEXUSEU v2 review boundary differs")
    live = payload["live_FRED_compatibility"]
    required_live = {
        "frozen_2026_08_08_metadata_request_HTTP_status": 400,
        "provider_reported_current_date_in_safe_error": "2026-08-07",
        "accepted_date_series_metadata_HTTP_status": 200,
        "accepted_date_series_release_HTTP_status": 200,
        "live_release_link": "http://www.federalreserve.gov/releases/h10/",
        "v2_required_release_link": "https://www.federalreserve.gov/releases/h10/",
        "live_release_response_passes_v2_validator": False,
        "live_observation_compatibility_tested": False,
    }
    if any(live.get(key) != value for key, value in required_live.items()):
        raise ValueError("DEXUSEU v2 live compatibility evidence differs")
    attacks = payload["attack_evidence"]
    required_true = {
        "forged_caller_selected_review_can_pass_RetrievalAuthorization_validate",
        "forged_review_need_not_bind_v2_implementation_or_tests",
        "same_batch_same_bodies_with_new_valid_receipt_timestamps_fails_idempotent_retry",
        "encoded_credential_echo_can_evade_exact_secret_scan_and_enter_private_archive",
        "receipt_validator_accepts_unapproved_TLS_version_and_cipher_strings_in_test_exchange",
        "live_documented_release_record_rejected",
        "future_metadata_end_observation_end_and_observation_dates_rejected",
    }
    if any(attacks.get(key) is not True for key in required_true):
        raise ValueError("DEXUSEU v2 attack evidence differs")
    if (
        attacks.get("v1_predictable_temporary_symlink_escape_reproduced_against_v2") is not False
        or attacks.get("authority_escalation_observed") is not False
    ):
        raise ValueError("DEXUSEU v2 attack disposition differs")
    if not _strict(payload["verdict"], EXPECTED_VERDICT):
        raise ValueError("DEXUSEU v2 review verdict differs")
    controls = payload["required_successor_controls"]
    if not isinstance(controls, Mapping) or set(controls) != {
        "canonical_review_gate", "live_schema_compatibility", "provider_clock",
        "idempotency", "secret_handling", "source_identity", "TLS_policy",
        "dependency_closure", "new_independent_review_required",
    } or controls["new_independent_review_required"] is not True:
        raise ValueError("DEXUSEU v2 successor controls differ")
    authority = payload["preserved_authority"]
    if not isinstance(authority, Mapping) or set(authority) != AUTHORITY_FIELDS:
        raise ValueError("DEXUSEU v2 review authority fields differ")
    if any(value is not False for value in authority.values()):
        raise ValueError("DEXUSEU v2 review authority differs")
    return {
        "valid": True,
        "provider_retrieval_execution_accepted": False,
        "live_FRED_compatibility_accepted": False,
        "downstream_use_accepted": False,
        "open_P1_findings": 4,
        "open_P2_findings": 4,
        "trades_authorized": False,
    }


def load_and_validate_review(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    if path.resolve() != DEFAULT_PATH.resolve():
        raise ValueError("DEXUSEU v2 review must use the canonical path")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CANONICAL_FILE_SHA256:
        raise ValueError("DEXUSEU v2 review exact bytes differ")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("DEXUSEU v2 review is invalid JSON") from exc
    return validate_review(payload)

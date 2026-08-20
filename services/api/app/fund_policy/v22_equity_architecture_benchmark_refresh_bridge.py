"""Validation for the V22 SPYI benchmark-refresh bridge status."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-equity-architecture-benchmark-refresh-bridge-status-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_equity_architecture_benchmark_refresh_bridge_status"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "blocked_pending_v22_benchmark_refresh_authorization_registry"

AUTHORITY = {
    "diagnose_registry_state": True,
    "prepare_owner_authorization_requirements": True,
    "broker_market_data_fetch": False,
    "raw_ibkr_rows_publication": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

BENCHMARK_INSTRUMENT = {
    "instrument_id": "global-equity-spdr-acwi-imi-acc",
    "sleeve": "global_equity",
    "isin": "IE00B3YLTY66",
    "con_id": 89384965,
    "symbol": "SPYI",
    "local_symbol": "SPYI",
    "security_type": "STK",
    "exchange": "SMART",
    "primary_exchange": "IBIS2",
    "trading_class": "ETF",
    "currency": "EUR",
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "generated_at",
    "owner_profile_id",
    "status",
    "trigger",
    "authority",
    "input_references",
    "benchmark_instrument",
    "observed_state",
    "decision",
    "bridge_requirements",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_REFERENCES = {
    "exact_overlap_portfolio_utility_v1",
    "accepted_stage2_market_data_registry",
    "current_private_contract_discovery_payload",
    "stage2_contract_discovery_summary",
    "stage2_listing_proposal",
    "stage2_owner_listing_acceptance",
}
OBSERVED_STATE_KEYS = {
    "stored_runtime_attestation_stale",
    "fresh_runtime_attestation_from_owner_confirmation_prepared_for_attempt",
    "accepted_registry_expected_private_payload_sha256",
    "current_private_payload_sha256",
    "stage2_summary_private_payload_sha256",
    "accepted_registry_and_current_private_payload_match",
    "current_private_payload_scope",
    "current_private_payload_contains_spyi_benchmark",
    "referenced_v22_authorization_documents_present",
    "missing_v22_authorization_documents",
    "fetch_script_stopped_before_broker_request",
    "broker_data_request_reached",
    "private_market_data_mutated",
}
DECISION_KEYS = {
    "spyi_refresh_performed",
    "spyi_refresh_blocked",
    "overlap_receipt_remains_valid_through_existing_benchmark_last_date",
    "current_window_claim_blocked",
    "candidate_admission_granted",
    "learning_pilot_authorized",
    "capital_authority_present",
    "orders_authorized",
    "trades_authorized",
}
QUALITY_CONTROL_KEYS = {
    "blocker_recorded_before_private_history_mutation",
    "raw_ibkr_rows_remain_private",
    "no_broker_data_request_reached",
    "no_private_market_data_write_performed",
    "stage2_registry_not_silently_rebound",
    "missing_v22_authorization_docs_recorded",
    "benchmark_identity_preserved",
    "capital_authority_absent",
    "orders_and_trades_forbidden",
}
CAPITAL_AUTHORITY_KEYS = {
    "broker_market_data_fetch",
    "raw_ibkr_rows_publication",
    "candidate_admission",
    "learning_pilot_authorization",
    "production_admission",
    "risk_point_selection",
    "allocation",
    "deployment",
    "orders",
    "trades",
}
MISSING_V22_AUTH_DOCS = [
    "docs/fund/v22-equity-architecture-ibkr-read-only-contract-discovery-owner-authorization-v1-2026-08-20.json",
    "docs/fund/v22-equity-architecture-ibkr-gateway-read-only-owner-attestation-v1-2026-08-20.json",
]

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _schema_issues(
    issues: list[str],
    *,
    label: str,
    actual: set[str],
    required: set[str],
) -> None:
    missing = sorted(required - actual)
    extra = sorted(actual - required)
    if missing:
        issues.append(f"{label}_missing_keys:{','.join(missing)}")
    if extra:
        issues.append(f"{label}_unexpected_keys:{','.join(extra)}")


def _safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _validate_reference(issues: list[str], name: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"input_reference_{name}_object_required")
        return
    _schema_issues(
        issues,
        label=f"input_reference_{name}",
        actual=set(value),
        required=REFERENCE_KEYS,
    )
    if not _safe_relative_path(value.get("path")):
        issues.append(f"input_reference_{name}_path_invalid")
    if not isinstance(value.get("sha256"), str) or not SHA256_RE.fullmatch(value.get("sha256")):
        issues.append(f"input_reference_{name}_sha256_invalid")
    if not isinstance(value.get("role"), str) or not value.get("role", "").strip():
        issues.append(f"input_reference_{name}_role_required")


def _validate_authority(issues: list[str], payload: Mapping[str, Any]) -> None:
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_widened_or_changed")
    authority = payload.get("authority") or {}
    if any(authority.get(key) is not False for key in CAPITAL_AUTHORITY_KEYS):
        issues.append("capital_or_external_authority_present")


def _validate_references(issues: list[str], payload: Mapping[str, Any]) -> None:
    refs = payload.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_object_required")
        return
    if set(refs) != REQUIRED_REFERENCES:
        issues.append("input_references_set_mismatch")
    for name, value in refs.items():
        _validate_reference(issues, str(name), value)


def _validate_observed_state(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("observed_state_object_required")
        return
    _schema_issues(
        issues,
        label="observed_state",
        actual=set(value),
        required=OBSERVED_STATE_KEYS,
    )
    if value.get("accepted_registry_expected_private_payload_sha256") == value.get("current_private_payload_sha256"):
        issues.append("observed_state_registry_payload_mismatch_not_recorded")
    if value.get("accepted_registry_and_current_private_payload_match") is not False:
        issues.append("observed_state_match_flag_must_be_false")
    if value.get("current_private_payload_contains_spyi_benchmark") is not False:
        issues.append("observed_state_spyi_presence_must_be_false")
    if value.get("referenced_v22_authorization_documents_present") is not False:
        issues.append("observed_state_missing_v22_docs_must_be_false")
    if value.get("missing_v22_authorization_documents") != MISSING_V22_AUTH_DOCS:
        issues.append("observed_state_missing_v22_docs_changed")
    for key in (
        "stored_runtime_attestation_stale",
        "fresh_runtime_attestation_from_owner_confirmation_prepared_for_attempt",
        "fetch_script_stopped_before_broker_request",
    ):
        if value.get(key) is not True:
            issues.append(f"observed_state_{key}_must_be_true")
    for key in ("broker_data_request_reached", "private_market_data_mutated"):
        if value.get(key) is not False:
            issues.append(f"observed_state_{key}_must_be_false")


def _validate_decision(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("decision_object_required")
        return
    _schema_issues(issues, label="decision", actual=set(value), required=DECISION_KEYS)
    if value.get("spyi_refresh_performed") is not False:
        issues.append("decision_spyi_refresh_performed_must_be_false")
    if value.get("spyi_refresh_blocked") is not True:
        issues.append("decision_spyi_refresh_blocked_must_be_true")
    if value.get("current_window_claim_blocked") is not True:
        issues.append("decision_current_window_claim_blocked_must_be_true")
    if value.get("overlap_receipt_remains_valid_through_existing_benchmark_last_date") != "2026-08-05":
        issues.append("decision_existing_benchmark_last_date_changed")
    for key in (
        "candidate_admission_granted",
        "learning_pilot_authorized",
        "capital_authority_present",
        "orders_authorized",
        "trades_authorized",
    ):
        if value.get(key) is not False:
            issues.append(f"decision_{key}_must_be_false")


def _validate_quality_controls(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(
        issues,
        label="quality_controls",
        actual=set(value),
        required=QUALITY_CONTROL_KEYS,
    )
    for key in QUALITY_CONTROL_KEYS:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_must_be_true")


def validate_benchmark_refresh_bridge(payload: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    _schema_issues(issues, label="top_level", actual=set(payload), required=TOP_LEVEL_KEYS)
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("schema_version_mismatch")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_mismatch")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_mismatch")
    if payload.get("status") != STATUS:
        issues.append("status_mismatch")
    trigger = payload.get("trigger")
    if not isinstance(trigger, Mapping) or trigger.get("attempted") is not True:
        issues.append("trigger_attempt_required")
    _validate_authority(issues, payload)
    _validate_references(issues, payload)
    if payload.get("benchmark_instrument") != BENCHMARK_INSTRUMENT:
        issues.append("benchmark_instrument_changed")
    _validate_observed_state(issues, payload.get("observed_state"))
    _validate_decision(issues, payload.get("decision"))
    requirements = payload.get("bridge_requirements")
    if not isinstance(requirements, list) or len(requirements) < 4:
        issues.append("bridge_requirements_insufficient")
    elif {item.get("id") for item in requirements if isinstance(item, Mapping)} != {
        "V22-BR-1", "V22-BR-2", "V22-BR-3", "V22-BR-4",
    }:
        issues.append("bridge_requirement_ids_changed")
    _validate_quality_controls(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or len(payload.get("next_actions")) < 4:
        issues.append("next_actions_insufficient")
    return tuple(sorted(set(issues)))


def load_benchmark_refresh_bridge(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 benchmark-refresh bridge receipt must be a JSON object")
    return payload


def summarize_benchmark_refresh_bridge(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_benchmark_refresh_bridge(path)
    issues = validate_benchmark_refresh_bridge(payload)
    if issues:
        raise ValueError("; ".join(issues))
    observed = payload["observed_state"]
    decision = payload["decision"]
    return {
        "status": payload["status"],
        "spyi_refresh_blocked": decision["spyi_refresh_blocked"],
        "spyi_refresh_performed": decision["spyi_refresh_performed"],
        "existing_benchmark_valid_through": decision[
            "overlap_receipt_remains_valid_through_existing_benchmark_last_date"
        ],
        "current_private_payload_scope": observed["current_private_payload_scope"],
        "private_market_data_mutated": observed["private_market_data_mutated"],
        "capital_authority_present": decision["capital_authority_present"],
    }

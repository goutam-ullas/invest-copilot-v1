"""Validation for the V22 Rank 3 MFEH schedule activation authorization.

This receipt records the owner's plain-English approval to add MFEH to the
read-only execution-evidence schedule. It also records whether the schedule can
validate against the hash-bound Stage2 market-data registry before any live
collection is attempted.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-mfeh-schedule-activation-owner-authorization-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_mfeh_schedule_activation_owner_authorization"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "mfeh_schedule_activation_approved_preflight_passed_no_selection"

AUTHORITY = {
    "owner_authorization_recording": True,
    "read_only_schedule_config_preparation": True,
    "read_only_schedule_activation_after_registry_preflight": True,
    "registry_preflight_diagnosis": True,
    "live_market_data_collection_now": False,
    "historical_performance_claim": False,
    "return_ranking": False,
    "after_tax_candidate_ranking": False,
    "tax_advice_claim": False,
    "exact_product_selection": False,
    "product_admission": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

POLICY = {
    "owner_approved_mfeh_read_only_schedule_addition": True,
    "live_collection_requires_registry_preflight_pass": True,
    "future_collection_only_inside_preregistered_due_windows": True,
    "missed_windows_must_not_be_backfilled": True,
    "private_raw_observations_not_published": True,
    "quote_depth_evidence_is_not_fill_evidence": True,
    "capital_authority_forbidden": True,
}

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "generated_at",
    "owner_profile_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "owner_authorization",
    "schedule_config_state",
    "registry_preflight_state",
    "decision_effects",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "mfeh_execution_nav_deviation_plan",
    "execution_evidence_schedule_config",
    "fund_market_data_registry",
    "market_data_rebind_authorization",
    "execution_evidence_schedule_policy",
    "execution_evidence_runner",
}
OWNER_AUTHORIZATION_KEYS = {
    "recorded_from_plain_english_chat",
    "owner_response",
    "authorized_effect",
    "forbidden_effects",
}
SCHEDULE_STATE_KEYS = {
    "schedule_config_contains_mfeh",
    "mfeh_enabled",
    "mfeh_venue_scope",
    "mfeh_exchange",
    "mfeh_primary_exchange",
    "dbmfe_remains_enabled",
    "controls_forbid_account_order_trade",
}
PREFLIGHT_STATE_KEYS = {
    "status",
    "accepted_registry_sha256",
    "expected_private_payload_path",
    "expected_private_payload_sha256",
    "current_private_payload_present",
    "current_private_payload_sha256",
    "stage2_summary_private_payload_sha256",
    "runtime_scheduler_validation_passed",
    "blocker",
}
DECISION_EFFECT_KEYS = {
    "schedule_config_prepared",
    "mfeh_added_to_read_only_schedule",
    "live_collection_now_blocked",
    "future_collection_authorized_after_preflight_and_due_window_only",
    "candidate_admission_granted",
    "orders_authorized",
    "trades_authorized",
}
INTERPRETATION_KEYS = {
    "result_label",
    "exact_product_selected",
    "candidate_admission_granted",
    "learning_pilot_authorized",
    "capital_authority_present",
    "primary_takeaways",
    "remaining_blockers",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "owner_authorization_recorded",
    "mfeh_primary_venue_bound_to_ibis2",
    "stage2_registry_rebound_to_versioned_recovery_payload",
    "registry_preflight_passed",
    "ibkr_invoked",
    "private_raw_observations_published",
    "candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "live_market_data_collection_now",
    "historical_performance_claim",
    "return_ranking",
    "after_tax_candidate_ranking",
    "tax_advice_claim",
    "exact_product_selection",
    "product_admission",
    "candidate_admission",
    "learning_pilot_authorization",
    "allocation",
    "deployment",
    "orders",
    "trades",
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _schema_issues(issues: list[str], *, label: str, actual: set[str], required: set[str]) -> None:
    missing = sorted(required - actual)
    extra = sorted(actual - required)
    if missing:
        issues.append(f"{label}_missing_keys:{','.join(missing)}")
    if extra:
        issues.append(f"{label}_unexpected_keys:{','.join(extra)}")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def _sha(value: Any) -> bool:
    return isinstance(value, str) and bool(SHA256_RE.fullmatch(value))


def _validate_reference(issues: list[str], name: str, value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append(f"input_reference_{name}_object_required")
        return
    _schema_issues(issues, label=f"input_reference_{name}", actual=set(value), required=REFERENCE_KEYS)
    if not _safe_relative_path(value.get("path")):
        issues.append(f"input_reference_{name}_path_invalid")
    if not _sha(value.get("sha256")):
        issues.append(f"input_reference_{name}_sha256_invalid")
    if not _text(value.get("role")):
        issues.append(f"input_reference_{name}_role_required")


def _validate_authority(issues: list[str], payload: Mapping[str, Any]) -> None:
    if payload.get("authority") != AUTHORITY:
        issues.append("authority_widened_or_changed")
    authority = payload.get("authority") or {}
    if any(authority.get(key) is not False for key in CAPITAL_AUTHORITY_KEYS):
        issues.append("capital_or_selection_authority_present")


def _validate_owner_authorization(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("owner_authorization_object_required")
        return
    _schema_issues(issues, label="owner_authorization", actual=set(value), required=OWNER_AUTHORIZATION_KEYS)
    if value.get("recorded_from_plain_english_chat") is not True:
        issues.append("owner_authorization_plain_english_chat_invalid")
    if value.get("owner_response") != "YES_ACTIVATE_MFEH_READ_ONLY_SCHEDULE_COLLECTION_ALONGSIDE_DBMFE":
        issues.append("owner_authorization_response_invalid")
    if value.get("authorized_effect") != "ADD_MFEH_TO_READ_ONLY_EXECUTION_EVIDENCE_SCHEDULE":
        issues.append("owner_authorization_effect_invalid")
    forbidden = value.get("forbidden_effects")
    required_forbidden = {
        "account_or_portfolio_sync",
        "candidate_admission",
        "product_selection",
        "allocation",
        "orders",
        "trades",
    }
    if not isinstance(forbidden, list) or not required_forbidden.issubset(set(forbidden)):
        issues.append("owner_authorization_forbidden_effects_invalid")


def _validate_schedule_state(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("schedule_config_state_object_required")
        return
    _schema_issues(issues, label="schedule_config_state", actual=set(value), required=SCHEDULE_STATE_KEYS)
    expected = {
        "schedule_config_contains_mfeh": True,
        "mfeh_enabled": True,
        "mfeh_venue_scope": "PRIMARY",
        "mfeh_exchange": "IBIS2",
        "mfeh_primary_exchange": "IBIS2",
        "dbmfe_remains_enabled": True,
        "controls_forbid_account_order_trade": True,
    }
    for key, expected_value in expected.items():
        if value.get(key) != expected_value:
            issues.append(f"schedule_config_state_{key}_invalid")


def _validate_preflight(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("registry_preflight_state_object_required")
        return
    _schema_issues(issues, label="registry_preflight_state", actual=set(value), required=PREFLIGHT_STATE_KEYS)
    if value.get("status") != "PREFLIGHT_PASS":
        issues.append("registry_preflight_status_invalid")
    for key in (
        "accepted_registry_sha256",
        "expected_private_payload_sha256",
        "stage2_summary_private_payload_sha256",
    ):
        if not _sha(value.get(key)):
            issues.append(f"registry_preflight_{key}_invalid")
    current_hash = value.get("current_private_payload_sha256")
    if not _sha(current_hash):
        issues.append("registry_preflight_current_private_payload_sha256_invalid")
    if value.get("current_private_payload_present") is not True:
        issues.append("registry_preflight_current_private_payload_present_invalid")
    if (
        current_hash != value.get("expected_private_payload_sha256")
        or current_hash != value.get("stage2_summary_private_payload_sha256")
    ):
        issues.append("registry_preflight_private_hashes_must_match")
    if value.get("runtime_scheduler_validation_passed") is not True:
        issues.append("registry_preflight_runtime_validation_must_be_true")
    if not _safe_relative_path(value.get("expected_private_payload_path")):
        issues.append("registry_preflight_expected_private_payload_path_invalid")
    if value.get("blocker") != "none":
        issues.append("registry_preflight_blocker_must_be_none")


def _validate_decision_effects(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("decision_effects_object_required")
        return
    _schema_issues(issues, label="decision_effects", actual=set(value), required=DECISION_EFFECT_KEYS)
    expected = {
        "schedule_config_prepared": True,
        "mfeh_added_to_read_only_schedule": True,
        "live_collection_now_blocked": False,
        "future_collection_authorized_after_preflight_and_due_window_only": True,
        "candidate_admission_granted": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }
    for key, expected_value in expected.items():
        if value.get(key) != expected_value:
            issues.append(f"decision_effect_{key}_invalid")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "OWNER_APPROVED_READ_ONLY_SCHEDULE_ACTIVATION_PREFLIGHT_PASSED_NO_SELECTION":
        issues.append("interpretation_result_label_invalid")
    for key in ("exact_product_selected", "candidate_admission_granted", "learning_pilot_authorized", "capital_authority_present"):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    for key in ("primary_takeaways", "remaining_blockers"):
        if not isinstance(value.get(key), list) or not value[key] or any(not _text(item) for item in value[key]):
            issues.append(f"interpretation_{key}_invalid")


def _validate_quality(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(issues, label="quality_controls", actual=set(value), required=QUALITY_CONTROL_KEYS)
    expected_true = {
        "input_hashes_recorded",
        "owner_authorization_recorded",
        "mfeh_primary_venue_bound_to_ibis2",
        "stage2_registry_rebound_to_versioned_recovery_payload",
        "registry_preflight_passed",
        "capital_authority_absent",
    }
    expected_false = {
        "ibkr_invoked",
        "private_raw_observations_published",
        "candidate_admission_or_allocation",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"quality_control_{key}_should_be_false")


def validate_schedule_activation_authorization(payload: Mapping[str, Any]) -> tuple[str, ...]:
    issues: list[str] = []
    _schema_issues(issues, label="top_level", actual=set(payload), required=TOP_LEVEL_KEYS)
    if payload.get("schema_version") != SCHEMA_VERSION:
        issues.append("schema_version_invalid")
    if payload.get("artifact") != ARTIFACT:
        issues.append("artifact_invalid")
    if payload.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_invalid")
    if payload.get("status") != STATUS:
        issues.append("status_invalid")
    _validate_authority(issues, payload)
    if payload.get("policy") != POLICY:
        issues.append("policy_changed")
    refs = payload.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_object_required")
    else:
        if set(refs) != REQUIRED_INPUT_REFERENCES:
            _schema_issues(issues, label="input_references", actual=set(refs), required=REQUIRED_INPUT_REFERENCES)
        for name, ref in refs.items():
            _validate_reference(issues, str(name), ref)
    _validate_owner_authorization(issues, payload.get("owner_authorization"))
    _validate_schedule_state(issues, payload.get("schedule_config_state"))
    _validate_preflight(issues, payload.get("registry_preflight_state"))
    _validate_decision_effects(issues, payload.get("decision_effects"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_schedule_activation_authorization(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_schedule_activation_authorization(payload)
    if issues:
        raise ValueError(f"invalid MFEH schedule activation authorization: {issues}")
    return payload


def summarize_schedule_activation_authorization(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_schedule_activation_authorization(path)
    preflight = payload["registry_preflight_state"]
    effects = payload["decision_effects"]
    return {
        "status": payload["status"],
        "owner_response": payload["owner_authorization"]["owner_response"],
        "mfeh_added_to_read_only_schedule": effects["mfeh_added_to_read_only_schedule"],
        "runtime_scheduler_validation_passed": preflight["runtime_scheduler_validation_passed"],
        "preflight_status": preflight["status"],
        "live_collection_now_blocked": effects["live_collection_now_blocked"],
        "exact_product_selected": payload["interpretation"]["exact_product_selected"],
        "candidate_admission_granted": payload["interpretation"]["candidate_admission_granted"],
        "capital_authority_present": payload["interpretation"]["capital_authority_present"],
    }

"""Validation for the V22 Rank 3 DBMFE execution/NAV-deviation plan.

The artifact binds DBMFE to the existing read-only execution-evidence harness
and the current official NAV snapshot. It can summarize read-only evidence
status and reduce blocker ambiguity, but it cannot select a product, admit a
candidate, allocate capital, place orders, or authorize trades.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-dbmfe-execution-nav-deviation-plan-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_dbmfe_execution_nav_deviation_plan"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "dbmfe_execution_nav_deviation_plan_ready_nav_snapshot_bound_no_selection"

AUTHORITY = {
    "execution_nav_deviation_plan": True,
    "schedule_status_summary": True,
    "nav_source_availability_probe": True,
    "next_gate_blocker_reduction": True,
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
    "read_only_ibkr_quote_depth_collection_only": True,
    "official_nav_snapshot_required_before_nav_deviation_gate": True,
    "issuer_nav_probe_is_availability_only_not_gate_evidence": True,
    "no_backfill_after_sampling_window": True,
    "raw_private_observations_not_published": True,
    "quote_depth_evidence_is_not_fill_evidence": True,
    "currency_policy_decision_still_required": True,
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
    "dbmfe_roster_binding",
    "current_evidence_status",
    "nav_source_probe",
    "measurement_protocol",
    "guardrails",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "currency_policy_decision_memo",
    "dbmfe_identity_reconciliation",
    "official_document_binding",
    "execution_evidence_schedule",
    "fund_market_data_registry",
    "execution_evidence_builder",
    "execution_evidence_scheduler",
    "execution_evidence_collector",
    "dbmfe_nav_snapshot",
    "guarded_scheduler_run_receipt",
}
ROSTER_KEYS = {
    "instrument_id",
    "isin",
    "con_id",
    "symbol",
    "venue_scope",
    "exchange",
    "primary_exchange",
    "depth_rows",
    "enabled",
    "venue_caveat",
}
CURRENT_STATUS_KEYS = {
    "execution_gate_status",
    "eligible_observations",
    "invalid_observations",
    "all_enabled_slots_provisional_research_sufficiency_satisfied",
    "all_enabled_slots_gate_satisfied",
    "slot_statuses",
    "invalid_reason_counts_public",
}
SLOT_STATUS_KEYS = {
    "slot_id",
    "eligible_observations",
    "complete_regular_sessions",
    "calendar_day_span",
    "remaining_provisional_research_regular_sessions",
    "remaining_provisional_research_calendar_days",
    "remaining_regular_sessions",
    "remaining_calendar_days",
    "provisional_research_sufficiency_satisfied",
    "gate_satisfied",
}
NAV_PROBE_KEYS = {
    "source_status",
    "source_document_id",
    "source_archive_sha256",
    "nav_currency",
    "nav_value",
    "nav_as_of_date",
    "sealed_daily_nav_collector_exists",
    "use_status",
}
PROTOCOL_KEYS = {
    "quote_depth_evidence",
    "nav_deviation_formula",
    "minimum_evidence_window",
    "review_bands",
    "hard_fail_conditions",
}
QUOTE_DEPTH_KEYS = {
    "collector",
    "venue_scope",
    "sample_labels",
    "maximum_target_deviation_seconds",
    "depth_rows",
    "private_storage_only",
    "no_backfill",
}
NAV_FORMULA_KEYS = {
    "official_nav_requirement",
    "mid_price_formula",
    "half_spread_bps_formula",
    "nav_deviation_bps_formula",
    "nav_staleness_rule",
    "currency_rule",
}
WINDOW_KEYS = {
    "provisional_regular_sessions",
    "provisional_calendar_days",
    "full_regular_sessions",
    "full_calendar_days",
}
REVIEW_BANDS_KEYS = {
    "median_half_spread_bps_review_limit",
    "p95_half_spread_bps_review_limit",
    "median_abs_nav_deviation_bps_review_limit",
    "p95_abs_nav_deviation_bps_review_limit",
    "review_band_status",
}
GUARDRAIL_KEYS = {
    "allowed_requests",
    "forbidden_requests",
    "runtime_attestation",
    "publication_boundary",
    "selection_boundary",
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
    "schedule_controls_bound",
    "dbmfe_primary_roster_bound",
    "official_nav_field_probed",
    "daily_nav_collector_sealed",
    "private_raw_observations_published",
    "performance_or_return_inputs_used",
    "candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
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


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _sha(value: Any) -> bool:
    return isinstance(value, str) and bool(SHA256_RE.fullmatch(value))


def _finite_number(value: Any, *, minimum: float | None = None) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    number = float(value)
    if not (number == number and abs(number) != float("inf")):
        return False
    return minimum is None or number >= minimum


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


def _validate_roster(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("dbmfe_roster_binding_object_required")
        return
    _schema_issues(issues, label="dbmfe_roster_binding", actual=set(value), required=ROSTER_KEYS)
    expected = {
        "instrument_id": "managed-futures-imgp-r-eur",
        "isin": "LU2951555403",
        "con_id": 772758995,
        "symbol": "DBMFE",
        "venue_scope": "PRIMARY",
        "exchange": "SBF",
        "primary_exchange": "SBF",
        "depth_rows": 5,
        "enabled": True,
    }
    for key, expected_value in expected.items():
        if value.get(key) != expected_value:
            issues.append(f"dbmfe_roster_{key}_invalid")
    if not _text(value.get("venue_caveat")):
        issues.append("dbmfe_roster_venue_caveat_required")


def _validate_current_status(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("current_evidence_status_object_required")
        return
    _schema_issues(issues, label="current_evidence_status", actual=set(value), required=CURRENT_STATUS_KEYS)
    if value.get("execution_gate_status") not in {
        "NOT_SATISFIED",
        "PROVISIONAL_RESEARCH_SUFFICIENCY_SATISFIED_ONLY",
        "FULL_GATE_SATISFIED",
    }:
        issues.append("current_evidence_gate_status_invalid")
    for key in ("eligible_observations", "invalid_observations"):
        if not isinstance(value.get(key), int) or isinstance(value.get(key), bool) or value[key] < 0:
            issues.append(f"current_evidence_{key}_invalid")
    if type(value.get("all_enabled_slots_provisional_research_sufficiency_satisfied")) is not bool:
        issues.append("current_evidence_provisional_flag_invalid")
    if type(value.get("all_enabled_slots_gate_satisfied")) is not bool:
        issues.append("current_evidence_full_gate_flag_invalid")
    slots = value.get("slot_statuses")
    if not isinstance(slots, list) or len(slots) != 1:
        issues.append("current_evidence_slot_count_invalid")
    else:
        slot = slots[0]
        if not isinstance(slot, Mapping):
            issues.append("current_evidence_slot_object_required")
        else:
            _schema_issues(issues, label="current_evidence_slot", actual=set(slot), required=SLOT_STATUS_KEYS)
            if slot.get("slot_id") != "managed-futures-imgp-r-eur|PRIMARY":
                issues.append("current_evidence_slot_id_invalid")
            for key in SLOT_STATUS_KEYS - {"slot_id", "provisional_research_sufficiency_satisfied", "gate_satisfied"}:
                if not isinstance(slot.get(key), int) or isinstance(slot.get(key), bool) or slot[key] < 0:
                    issues.append(f"current_evidence_slot_{key}_invalid")
            for key in ("provisional_research_sufficiency_satisfied", "gate_satisfied"):
                if type(slot.get(key)) is not bool:
                    issues.append(f"current_evidence_slot_{key}_invalid")
    reason_counts = value.get("invalid_reason_counts_public")
    if not isinstance(reason_counts, Mapping):
        issues.append("invalid_reason_counts_public_object_required")
    elif any(not _text(key) or not isinstance(count, int) or count < 0 for key, count in reason_counts.items()):
        issues.append("invalid_reason_counts_public_invalid")


def _validate_nav_probe(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("nav_source_probe_object_required")
        return
    _schema_issues(issues, label="nav_source_probe", actual=set(value), required=NAV_PROBE_KEYS)
    if value.get("source_status") != "ISSUER_SNAPSHOT_CONTAINS_NAV_FIELD":
        issues.append("nav_source_status_invalid")
    if value.get("source_document_id") != "dbmfe_product_page_issuer_html":
        issues.append("nav_source_document_invalid")
    if not _sha(value.get("source_archive_sha256")):
        issues.append("nav_source_archive_sha256_invalid")
    if value.get("nav_currency") != "EUR":
        issues.append("nav_currency_invalid")
    if not _finite_number(value.get("nav_value"), minimum=0):
        issues.append("nav_value_invalid")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value.get("nav_as_of_date") or "")):
        issues.append("nav_as_of_date_invalid")
    if value.get("sealed_daily_nav_collector_exists") is not True:
        issues.append("sealed_daily_nav_collector_should_be_true")
    if value.get("use_status") != "HASH_BOUND_NAV_FACT_AVAILABLE_NOT_NAV_DEVIATION_GATE_EVIDENCE":
        issues.append("nav_probe_use_status_invalid")


def _validate_protocol(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("measurement_protocol_object_required")
        return
    _schema_issues(issues, label="measurement_protocol", actual=set(value), required=PROTOCOL_KEYS)
    quote = value.get("quote_depth_evidence")
    if not isinstance(quote, Mapping):
        issues.append("quote_depth_evidence_object_required")
    else:
        _schema_issues(issues, label="quote_depth_evidence", actual=set(quote), required=QUOTE_DEPTH_KEYS)
        if quote.get("collector") != "run_scheduled_ibkr_execution_evidence.py":
            issues.append("quote_depth_collector_invalid")
        if quote.get("venue_scope") != "PRIMARY":
            issues.append("quote_depth_venue_invalid")
        if quote.get("sample_labels") != ["session_25", "session_50", "session_75"]:
            issues.append("quote_depth_sample_labels_invalid")
        if quote.get("maximum_target_deviation_seconds") != 300:
            issues.append("quote_depth_tolerance_invalid")
        if quote.get("depth_rows") != 5:
            issues.append("quote_depth_rows_invalid")
        if quote.get("private_storage_only") is not True or quote.get("no_backfill") is not True:
            issues.append("quote_depth_guardrails_invalid")

    formula = value.get("nav_deviation_formula")
    if not isinstance(formula, Mapping):
        issues.append("nav_deviation_formula_object_required")
    else:
        _schema_issues(issues, label="nav_deviation_formula", actual=set(formula), required=NAV_FORMULA_KEYS)
        for key in NAV_FORMULA_KEYS:
            if not _text(formula.get(key)):
                issues.append(f"nav_deviation_formula_{key}_required")

    window = value.get("minimum_evidence_window")
    if not isinstance(window, Mapping):
        issues.append("minimum_evidence_window_object_required")
    else:
        _schema_issues(issues, label="minimum_evidence_window", actual=set(window), required=WINDOW_KEYS)
        expected = {
            "provisional_regular_sessions": 5,
            "provisional_calendar_days": 7,
            "full_regular_sessions": 20,
            "full_calendar_days": 30,
        }
        for key, expected_value in expected.items():
            if window.get(key) != expected_value:
                issues.append(f"minimum_evidence_window_{key}_invalid")

    bands = value.get("review_bands")
    if not isinstance(bands, Mapping):
        issues.append("review_bands_object_required")
    else:
        _schema_issues(issues, label="review_bands", actual=set(bands), required=REVIEW_BANDS_KEYS)
        for key in REVIEW_BANDS_KEYS - {"review_band_status"}:
            if not _finite_number(bands.get(key), minimum=0):
                issues.append(f"review_bands_{key}_invalid")
        if bands.get("review_band_status") != "PRE_REGISTERED_REVIEW_BANDS_NOT_SELECTION_THRESHOLDS":
            issues.append("review_band_status_invalid")

    hard_fails = value.get("hard_fail_conditions")
    if not isinstance(hard_fails, list) or not hard_fails or any(not _text(item) for item in hard_fails):
        issues.append("hard_fail_conditions_invalid")


def _validate_guardrails(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("guardrails_object_required")
        return
    _schema_issues(issues, label="guardrails", actual=set(value), required=GUARDRAIL_KEYS)
    allowed = value.get("allowed_requests")
    forbidden = value.get("forbidden_requests")
    if not isinstance(allowed, list) or "contract_details" not in allowed or "quote_depth_market_data" not in allowed:
        issues.append("guardrails_allowed_requests_invalid")
    if not isinstance(forbidden, list) or "orders" not in forbidden or "trades" not in forbidden or "account_portfolio" not in forbidden:
        issues.append("guardrails_forbidden_requests_invalid")
    for key in ("runtime_attestation", "publication_boundary", "selection_boundary"):
        if not _text(value.get(key)):
            issues.append(f"guardrails_{key}_required")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "EXECUTION_NAV_DEVIATION_PLAN_ONLY_NOT_PRODUCT_SELECTION":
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
        "schedule_controls_bound",
        "dbmfe_primary_roster_bound",
        "official_nav_field_probed",
        "daily_nav_collector_sealed",
        "capital_authority_absent",
    }
    expected_false = {
        "private_raw_observations_published",
        "performance_or_return_inputs_used",
        "candidate_admission_or_allocation",
    }
    for key in expected_true:
        if value.get(key) is not True:
            issues.append(f"quality_control_{key}_should_be_true")
    for key in expected_false:
        if value.get(key) is not False:
            issues.append(f"quality_control_{key}_should_be_false")


def validate_execution_nav_deviation_plan(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
            _schema_issues(
                issues,
                label="input_references",
                actual=set(refs),
                required=REQUIRED_INPUT_REFERENCES,
            )
        for name, ref in refs.items():
            _validate_reference(issues, str(name), ref)
    _validate_roster(issues, payload.get("dbmfe_roster_binding"))
    _validate_current_status(issues, payload.get("current_evidence_status"))
    _validate_nav_probe(issues, payload.get("nav_source_probe"))
    _validate_protocol(issues, payload.get("measurement_protocol"))
    _validate_guardrails(issues, payload.get("guardrails"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    next_actions = payload.get("next_actions")
    if not isinstance(next_actions, list) or len(next_actions) < 3 or any(not _text(item) for item in next_actions):
        issues.append("next_actions_invalid")
    return tuple(issues)


def load_execution_nav_deviation_plan(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    issues = validate_execution_nav_deviation_plan(payload)
    if issues:
        raise ValueError(f"invalid execution/NAV-deviation plan: {issues}")
    return payload


def summarize_execution_nav_deviation_plan(
    path: Path = DEFAULT_RECEIPT_PATH,
) -> dict[str, Any]:
    payload = load_execution_nav_deviation_plan(path)
    status = payload["current_evidence_status"]
    nav = payload["nav_source_probe"]
    interpretation = payload["interpretation"]
    return {
        "status": payload["status"],
        "execution_gate_status": status["execution_gate_status"],
        "eligible_observations": status["eligible_observations"],
        "invalid_observations": status["invalid_observations"],
        "nav_probe_as_of_date": nav["nav_as_of_date"],
        "daily_nav_collector_sealed": nav["sealed_daily_nav_collector_exists"],
        "exact_product_selected": interpretation["exact_product_selected"],
        "candidate_admission_granted": interpretation["candidate_admission_granted"],
        "capital_authority_present": interpretation["capital_authority_present"],
    }

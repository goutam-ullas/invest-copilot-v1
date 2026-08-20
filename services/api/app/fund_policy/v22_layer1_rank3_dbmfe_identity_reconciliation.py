"""Validation for V22 Rank 3 DBMFE identity reconciliation.

This artifact reconciles DBMFE across issuer, Euronext, IBKR and local V22
registries. It can close core identity uncertainty with caveats, but it cannot
select a product, admit a candidate, allocate capital, or authorize orders.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-layer1-rank3-dbmfe-identity-reconciliation-v1-2026-08-20.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_layer1_rank3_dbmfe_identity_reconciliation"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "dbmfe_core_identity_reconciled_with_venue_alias_caveats_no_product_selection"

AUTHORITY = {
    "issuer_exchange_ibkr_identity_reconciliation": True,
    "venue_alias_caveat_recording": True,
    "next_gate_blocker_reduction": True,
    "historical_performance_claim": False,
    "return_ranking": False,
    "after_tax_candidate_ranking": False,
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
    "identity_reconciliation_uses_static_non_return_fields_only": True,
    "broker_security_type_stk_can_represent_exchange_traded_fund_contract_but_is_recorded_as_caveat": True,
    "ibkr_primary_exchange_sbf_and_euronext_xpar_alias_requires_caveat": True,
    "identity_reconciliation_does_not_resolve_currency_policy_tax_or_execution_gates": True,
    "raw_private_ibkr_payload_not_published": True,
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
    "source_identity_fields",
    "reconciliation_checks",
    "identity_gate_result",
    "interpretation",
    "quality_controls",
    "next_actions",
}
REFERENCE_KEYS = {"path", "sha256", "role"}
REQUIRED_INPUT_REFERENCES = {
    "rank3_intake",
    "official_document_binding",
    "semantic_review",
    "exact_selection_rubric",
    "dbmfe_private_market_data_lineage",
    "fund_market_data_registry",
    "execution_evidence_schedule",
}
SOURCE_FIELDS_KEYS = {"issuer", "euronext", "ibkr_lineage", "registry"}
ISSUER_KEYS = {
    "source",
    "issuer_product_name",
    "share_class_name",
    "isin",
    "share_currency",
    "currency_hedged",
    "bloomberg_code",
    "wkn_code",
    "legal_structure",
}
EURONEXT_KEYS = {
    "source",
    "isin",
    "symbol",
    "mic",
    "product_data",
    "instrument_name",
}
IBKR_KEYS = {
    "source",
    "instrument_id",
    "sleeve",
    "con_id",
    "isin",
    "symbol",
    "local_symbol",
    "trading_class",
    "currency",
    "exchange",
    "primary_exchange",
    "security_type",
}
REGISTRY_KEYS = IBKR_KEYS
CHECK_KEYS = {"check_id", "status", "fields_compared", "result", "selection_caveat"}
GATE_RESULT_KEYS = {
    "identity_gate_status",
    "core_identity_matched",
    "venue_alias_caveat_present",
    "broker_security_type_caveat_present",
    "exact_product_selected",
    "remaining_non_identity_blocks",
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
    "private_ibkr_lineage_hash_verified",
    "official_document_hashes_inherited_from_binding",
    "performance_or_return_inputs_used",
    "raw_private_ibkr_payload_published",
    "dbmfe_prioritized_but_not_selected",
    "no_candidate_admission_or_allocation",
    "capital_authority_absent",
}
CAPITAL_AUTHORITY_KEYS = {
    "historical_performance_claim",
    "return_ranking",
    "after_tax_candidate_ranking",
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
CHECK_STATUSES = {"PASS", "PASS_WITH_CAVEAT"}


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


def _validate_source_fields(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("source_identity_fields_object_required")
        return
    _schema_issues(issues, label="source_identity_fields", actual=set(value), required=SOURCE_FIELDS_KEYS)
    for name, keys in (
        ("issuer", ISSUER_KEYS),
        ("euronext", EURONEXT_KEYS),
        ("ibkr_lineage", IBKR_KEYS),
        ("registry", REGISTRY_KEYS),
    ):
        block = value.get(name)
        if not isinstance(block, Mapping):
            issues.append(f"source_identity_{name}_object_required")
            continue
        _schema_issues(issues, label=f"source_identity_{name}", actual=set(block), required=keys)
    issuer = value.get("issuer") or {}
    euronext = value.get("euronext") or {}
    ibkr = value.get("ibkr_lineage") or {}
    registry = value.get("registry") or {}
    if issuer.get("isin") != "LU2951555403" or euronext.get("isin") != "LU2951555403" or ibkr.get("isin") != "LU2951555403":
        issues.append("source_identity_isin_mismatch")
    if euronext.get("symbol") != "DBMFE" or ibkr.get("symbol") != "DBMFE" or registry.get("symbol") != "DBMFE":
        issues.append("source_identity_symbol_mismatch")
    if ibkr.get("con_id") != 772758995 or registry.get("con_id") != 772758995:
        issues.append("source_identity_con_id_mismatch")
    if issuer.get("currency_hedged") is not False:
        issues.append("source_identity_issuer_hedge_flag_invalid")


def _validate_checks(issues: list[str], value: Any) -> None:
    if not isinstance(value, list) or len(value) < 7:
        issues.append("reconciliation_checks_insufficient")
        return
    ids = set()
    caveats = set()
    for index, check in enumerate(value):
        if not isinstance(check, Mapping):
            issues.append(f"reconciliation_check_{index}_object_required")
            continue
        _schema_issues(issues, label=f"reconciliation_check_{index}", actual=set(check), required=CHECK_KEYS)
        ids.add(check.get("check_id"))
        if check.get("status") not in CHECK_STATUSES:
            issues.append(f"reconciliation_check_{index}_status_invalid")
        if not isinstance(check.get("fields_compared"), list) or not check["fields_compared"]:
            issues.append(f"reconciliation_check_{index}_fields_required")
        for key in ("check_id", "result", "selection_caveat"):
            if not _text(check.get(key)):
                issues.append(f"reconciliation_check_{index}_{key}_required")
        if check.get("status") == "PASS_WITH_CAVEAT":
            caveats.add(check.get("check_id"))
    required = {
        "isin",
        "symbol",
        "currency",
        "share_class",
        "broker_contract",
        "venue_alias",
        "broker_security_type",
    }
    if not required <= ids:
        issues.append("reconciliation_required_checks_missing")
    if not {"venue_alias", "broker_security_type"} <= caveats:
        issues.append("reconciliation_expected_caveats_missing")


def _validate_gate_result(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("identity_gate_result_object_required")
        return
    _schema_issues(issues, label="identity_gate_result", actual=set(value), required=GATE_RESULT_KEYS)
    if value.get("identity_gate_status") != "CORE_IDENTITY_MATCH_WITH_VENUE_AND_BROKER_CLASSIFICATION_CAVEATS":
        issues.append("identity_gate_status_invalid")
    for key in ("core_identity_matched", "venue_alias_caveat_present", "broker_security_type_caveat_present"):
        if value.get(key) is not True:
            issues.append(f"identity_gate_{key}_invalid")
    if value.get("exact_product_selected") is not False:
        issues.append("identity_gate_exact_product_selected_forbidden")
    if not isinstance(value.get("remaining_non_identity_blocks"), list) or len(value["remaining_non_identity_blocks"]) < 4:
        issues.append("identity_gate_remaining_blocks_insufficient")


def _validate_interpretation(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("interpretation_object_required")
        return
    _schema_issues(issues, label="interpretation", actual=set(value), required=INTERPRETATION_KEYS)
    if value.get("result_label") != "DBMFE_IDENTITY_RECONCILIATION_ONLY_NOT_PRODUCT_SELECTION":
        issues.append("interpretation_result_label_invalid")
    for key in ("exact_product_selected", "candidate_admission_granted", "learning_pilot_authorized", "capital_authority_present"):
        if value.get(key) is not False:
            issues.append(f"interpretation_{key}_must_be_false")
    if not isinstance(value.get("primary_takeaways"), list) or len(value["primary_takeaways"]) < 3:
        issues.append("interpretation_primary_takeaways_insufficient")
    if not isinstance(value.get("remaining_blockers"), list) or len(value["remaining_blockers"]) < 4:
        issues.append("interpretation_remaining_blockers_insufficient")


def _validate_quality(issues: list[str], value: Any) -> None:
    if not isinstance(value, Mapping):
        issues.append("quality_controls_object_required")
        return
    _schema_issues(issues, label="quality_controls", actual=set(value), required=QUALITY_CONTROL_KEYS)
    for key in QUALITY_CONTROL_KEYS:
        expected = False if key in {"performance_or_return_inputs_used", "raw_private_ibkr_payload_published"} else True
        if value.get(key) is not expected:
            issues.append(f"quality_control_{key}_invalid")


def validate_identity_reconciliation(payload: Mapping[str, Any]) -> tuple[str, ...]:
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
    if payload.get("policy") != POLICY:
        issues.append("policy_changed")
    _validate_authority(issues, payload)
    refs = payload.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_object_required")
    else:
        if set(refs) != REQUIRED_INPUT_REFERENCES:
            issues.append("input_references_set_mismatch")
        for name, value in refs.items():
            _validate_reference(issues, str(name), value)
    _validate_source_fields(issues, payload.get("source_identity_fields"))
    _validate_checks(issues, payload.get("reconciliation_checks"))
    _validate_gate_result(issues, payload.get("identity_gate_result"))
    _validate_interpretation(issues, payload.get("interpretation"))
    _validate_quality(issues, payload.get("quality_controls"))
    if not isinstance(payload.get("next_actions"), list) or not payload.get("next_actions"):
        issues.append("next_actions_required")
    return tuple(sorted(set(issues)))


def load_identity_reconciliation(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("V22 DBMFE identity reconciliation receipt must be a JSON object")
    return payload


def summarize_identity_reconciliation(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    payload = load_identity_reconciliation(path)
    issues = validate_identity_reconciliation(payload)
    if issues:
        raise ValueError("; ".join(issues))
    return {
        "status": payload["status"],
        "identity_gate_status": payload["identity_gate_result"]["identity_gate_status"],
        "core_identity_matched": payload["identity_gate_result"]["core_identity_matched"],
        "venue_alias_caveat_present": payload["identity_gate_result"]["venue_alias_caveat_present"],
        "exact_product_selected": payload["interpretation"]["exact_product_selected"],
        "candidate_admission_granted": payload["interpretation"]["candidate_admission_granted"],
        "capital_authority_present": payload["interpretation"]["capital_authority_present"],
    }

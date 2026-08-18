"""Outcome-blind F1 validation for exact factor-satellite expressions."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from app.fund_policy.d5_factor_satellite_dose import FACTOR_CLASSES


CONFIG_PATH = "services/api/config/fund_research/d5_factor_satellite_f1_v1.json"
SELECTED_STATUS = "SELECTED_FOR_F2_SOURCE_BINDING_ONLY"
HELD_STATUS = "HELD_FACTOR_FIDELITY_MISMATCH"
EXPECTED_SELECTED = {
    "qv_long_only": ("IE000RJECXS5", "AVWC"),
    "global_momentum": ("IE00BP3QZ825", "IS3R"),
}
EXPECTED_IBKR_STATUS = {
    "qv_long_only": "QUALIFIED_READ_ONLY_XETRA_CONID_732963360",
    "global_momentum": "QUALIFIED_READ_ONLY_XETRA_CONID_183908189",
}
ELIGIBLE_INPUTS = (
    "legal_and_retail_access",
    "fund_structure",
    "factor_methodology",
    "universe_and_diversification",
    "fees",
    "income_treatment",
    "eur_listing",
    "operational_fit",
)
FORBIDDEN_INPUTS = (
    "fund_return",
    "benchmark_return",
    "tracking_record_rank",
    "realized_alpha",
    "realized_drawdown",
    "realized_sharpe",
)
DECISION_RULE = (
    "Select one exact expression only when its documented construction matches the frozen class "
    "without an additional material factor; otherwise hold the class before outcomes."
)
AUTHORITY_KEYS = (
    "allocation",
    "automatic_portfolio_use",
    "candidate_admission",
    "deployment",
    "historical_outcome_access",
    "orders",
    "risk_point_selection",
    "trades",
)
ROOT_KEYS = (
    "authority",
    "candidate_order",
    "decision_rule",
    "program_id",
    "records",
    "schema_version",
)
EXPECTED_RECORD_SHA256 = {
    "global_momentum": "6cb2ed31fb0cd100a9e7d0342bf14a573b9ecd46fab9b047ee97fbf636dce8c1",
    "global_multifactor": "e4a75bc87322a0698c6e6c8992d55008104f73ce0ffc6771089765986cb44db4",
    "global_small_value": "67f4cff64d66357907c05281d34f5aecda5926444b32a47a650b0f0f473f3dc8",
    "qv_long_only": "64f3ccd392f1cfb4d2744b5fdd2030181f266c139b9118518f1ec48b118ffaf5",
}


def _canonical_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    ).hexdigest()


def _load_json(path: Path) -> Mapping[str, Any]:
    value = json.loads(path.read_text(encoding="ascii"))
    if not isinstance(value, Mapping):
        raise ValueError("F1 config must be a JSON object")
    return value


def validate_f1_config(value: Mapping[str, Any]) -> dict[str, Any]:
    if tuple(value) != ROOT_KEYS:
        raise ValueError("F1 root schema differs")
    if value.get("schema_version") != "1.0" or value.get("program_id") != "d5_factor_satellite_dose:f1:v1":
        raise ValueError("F1 identity differs")
    if tuple(value.get("candidate_order", ())) != FACTOR_CLASSES:
        raise ValueError("F1 candidate order differs from F0")
    authority = value.get("authority")
    if (
        not isinstance(authority, Mapping)
        or tuple(authority) != AUTHORITY_KEYS
        or any(value is not False for value in authority.values())
    ):
        raise ValueError("F1 authority must remain entirely false")
    rule = value.get("decision_rule")
    if (
        not isinstance(rule, Mapping)
        or tuple(rule) != ("eligible_inputs", "forbidden_inputs", "rule")
        or tuple(rule.get("eligible_inputs", ())) != ELIGIBLE_INPUTS
        or tuple(rule.get("forbidden_inputs", ())) != FORBIDDEN_INPUTS
        or rule.get("rule") != DECISION_RULE
    ):
        raise ValueError("F1 must prohibit outcome-based product selection")
    records = value.get("records")
    if not isinstance(records, Mapping) or tuple(records) != tuple(sorted(FACTOR_CLASSES)):
        raise ValueError("F1 records must contain the exact canonical class set")
    for factor in FACTOR_CLASSES:
        record = records[factor]
        sanity = record.get("content_sanity")
        if not isinstance(sanity, Mapping) or not sanity.get("reviewed_fields"):
            raise ValueError(f"{factor} lacks content-sanity countersign data")
        if sanity.get("first_last_observations") != "NOT_APPLICABLE_NO_TIME_SERIES_ADMITTED":
            raise ValueError(f"{factor} improperly implies time-series admission")
        if not record.get("official_sources"):
            raise ValueError(f"{factor} lacks official sources")
        if factor in EXPECTED_SELECTED:
            if record.get("status") != SELECTED_STATUS:
                raise ValueError(f"{factor} exact expression must be research-selected")
            expression = record.get("expression", {})
            if (expression.get("isin"), expression.get("ticker")) != EXPECTED_SELECTED[factor]:
                raise ValueError(f"{factor} exact expression identity differs")
            if expression.get("venue") != "XETRA" or expression.get("listing_currency") != "EUR":
                raise ValueError(f"{factor} must use the exact EUR Xetra line")
            operations = record.get("operational_status", {})
            if operations.get("ibkr_contract") != EXPECTED_IBKR_STATUS[factor]:
                raise ValueError(f"{factor} must bind the exact qualified IBKR contract")
        else:
            if record.get("status") != HELD_STATUS or "expression" in record:
                raise ValueError("multifactor must remain held without an exact expression")
            expected_count = 2 if factor == "global_multifactor" else 1
            if len(record.get("alternatives", ())) != expected_count:
                raise ValueError(f"{factor} hold must preserve assessed alternatives")
        if _canonical_sha256(record) != EXPECTED_RECORD_SHA256[factor]:
            raise ValueError(f"{factor} product metadata or source registry differs")
    return json.loads(json.dumps(value))


def build_f1_receipt(repo_root: Path) -> dict[str, Any]:
    path = repo_root / CONFIG_PATH
    raw = path.read_bytes()
    config = validate_f1_config(_load_json(path))
    selected = [factor for factor in FACTOR_CLASSES if config["records"][factor]["status"] == SELECTED_STATUS]
    held = [factor for factor in FACTOR_CLASSES if config["records"][factor]["status"] == HELD_STATUS]
    payload = {
        "schema_version": "1.0",
        "artifact": "d5_factor_satellite_f1_outcome_blind_disposition",
        "program_id": config["program_id"],
        "config_binding": {"path": CONFIG_PATH, "sha256": hashlib.sha256(raw).hexdigest()},
        "selected_for_f2_source_binding_only": selected,
        "held_before_outcomes": held,
        "records": config["records"],
        "authority": config["authority"],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    payload["content_sha256"] = hashlib.sha256(encoded).hexdigest()
    return payload

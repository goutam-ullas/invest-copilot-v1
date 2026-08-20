"""Validation for V22 UCITS contract and return-source binding.

This receipt prepares the exact-product binding work for the 60/25/10/5
UCITS equity architecture. It may define read-only contract requests and
source candidates. It cannot connect accounts, download new histories, run a
return test, admit a candidate, authorize a pilot, allocate, place orders, or
trade.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any, Mapping


REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_RECEIPT_PATH = (
    REPO_ROOT
    / "docs/fund/v22-equity-architecture-ibkr-contract-and-return-source-binding-v1-2026-08-19.json"
)

SCHEMA_VERSION = "1.0"
ARTIFACT = "v22_equity_architecture_ibkr_contract_and_return_source_binding"
OWNER_PROFILE_ID = "pilot_project_owner_personal_fund"
STATUS = "binding_request_prepared_return_test_blocked_no_capital_authority"

AUTHORITY = {
    "contract_resolution_design": True,
    "return_source_binding_design": True,
    "liquidity_observation_design": True,
    "source_candidate_recording": True,
    "read_only_account_request_preparation": True,
    "network_acquisition_authorized": False,
    "account_connection_authorized": False,
    "account_mutation_authorized": False,
    "market_data_subscription_purchase_authorized": False,
    "issuer_history_download_authorized": False,
    "historical_return_analysis": False,
    "candidate_admission": False,
    "learning_pilot_authorization": False,
    "production_admission": False,
    "risk_point_selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}

POLICY = {
    "account_steps_must_be_read_only": True,
    "no_broker_connection_performed": True,
    "no_issuer_history_download_performed": True,
    "no_network_acquisition_performed_by_receipt": True,
    "contract_conid_required_before_market_or_liquidity_collection": True,
    "daily_history_must_be_hash_bound_before_return_test": True,
    "short_ex_us_history_requires_explicit_route_decision": True,
    "no_candidate_backtest_or_allocation_computed": True,
    "capital_authority_forbidden": True,
}

FROZEN_WEIGHTS = {
    "us_large_cap": 60.0,
    "developed_ex_us": 25.0,
    "emerging_markets": 10.0,
    "us_small_cap": 5.0,
}

EXPECTED_PRODUCTS = {
    "us_large_cap": {
        "isin": "IE00B5BMR087",
        "ticker": "SXR8",
        "issuer": "BlackRock iShares",
        "trading_currency": "EUR",
    },
    "developed_ex_us": {
        "isin": "IE0006WW1TQ4",
        "ticker": "EXUS",
        "issuer": "DWS Xtrackers",
        "trading_currency": "EUR",
    },
    "emerging_markets": {
        "isin": "IE00BKM4GZ66",
        "ticker": "IS3N",
        "issuer": "BlackRock iShares",
        "trading_currency": "EUR",
    },
    "us_small_cap": {
        "isin": "IE00BJ38QD84",
        "ticker": "ZPRR",
        "issuer": "State Street Global Advisors",
        "trading_currency": "EUR",
    },
}

REQUIRED_IBKR_FIELDS = [
    "conId",
    "symbol",
    "localSymbol",
    "secType",
    "exchange",
    "primaryExchange",
    "currency",
    "tradingClass",
    "longName",
    "validExchanges",
    "marketRuleIds",
    "minTick",
]

REQUIRED_RETURN_HISTORY_FIELDS = [
    "date",
    "official_nav",
    "nav_currency",
    "market_close_or_reference_price_eur",
    "distribution_or_accumulation_treatment",
    "split_or_corporate_action_adjustment",
    "source_timestamp_or_publication_date",
]

TOP_LEVEL_KEYS = {
    "schema_version",
    "artifact",
    "as_of_date",
    "owner_profile_id",
    "candidate_id",
    "registry_idea_id",
    "l1d7_gap_id",
    "status",
    "authority",
    "policy",
    "input_references",
    "source_role_boundary",
    "contract_resolution_method",
    "product_binding_records",
    "aggregate_results",
    "quality_controls",
    "blocking_items",
    "next_actions",
}

REFERENCE_KEYS = {"path", "sha256", "role"}
PRODUCT_RECORD_KEYS = {
    "sleeve_id",
    "frozen_weight_percent",
    "product_identity",
    "census_binding",
    "ibkr_contract_request",
    "return_source_binding",
    "liquidity_observation_plan",
    "sleeve_binding_status",
    "blockers",
}
PRODUCT_IDENTITY_KEYS = {
    "name",
    "issuer",
    "isin",
    "ticker",
    "primary_listing",
    "trading_currency",
    "launch_date",
}
CENSUS_BINDING_KEYS = {"census_status", "source_evidence_ids"}
IBKR_REQUEST_KEYS = {
    "request_status",
    "read_only_only",
    "sec_type",
    "symbol",
    "currency",
    "listing_venue_from_census",
    "exchange_candidates",
    "primary_exchange_candidates",
    "required_response_fields",
    "prohibited_actions",
}
RETURN_BINDING_KEYS = {
    "binding_status",
    "candidate_sources",
    "required_history_fields",
    "currency_rule",
    "admitted_use_if_completed",
}
SOURCE_CANDIDATE_KEYS = {
    "source_id",
    "provider",
    "source_url",
    "access_class",
    "expected_grain",
    "role",
    "current_status",
}
LIQUIDITY_PLAN_KEYS = {
    "plan_status",
    "sampling_requirement",
    "required_observations",
    "start_condition",
    "prohibited_use_before_completion",
}
AGGREGATE_KEYS = {
    "selected_product_count",
    "contract_resolution_prepared_count",
    "contracts_resolved_count",
    "return_source_candidate_identified_count",
    "return_sources_hash_bound_count",
    "liquidity_plans_prepared_count",
    "prospective_liquidity_evidence_count",
    "ready_for_return_test_count",
    "account_connection_authorized",
    "capital_authority_present",
    "overall_status",
}
QUALITY_CONTROL_KEYS = {
    "input_hashes_recorded",
    "all_products_from_ucits_census",
    "all_ibkr_requests_read_only",
    "all_required_contract_fields_named",
    "all_return_sources_candidate_only",
    "no_network_or_account_access_performed",
    "no_return_analysis_performed",
    "capital_authority_absent",
}

REQUIRED_INPUT_REFERENCES = {
    "candidate_origination_slate_v1",
    "source_expansion_register_v1",
    "selected_research_artifacts_v1",
    "ucits_census_result_v1",
}

CONTRACT_STATUSES = {"PENDING_READ_ONLY_IBKR_RESPONSE"}
RETURN_SOURCE_STATUSES = {"CANDIDATE_SOURCES_IDENTIFIED_HISTORY_NOT_HASH_BOUND"}
LIQUIDITY_STATUSES = {"PLANNED_AFTER_CONTRACT_RESOLUTION_NO_PROSPECTIVE_EVIDENCE"}
SLEEVE_STATUSES = {"BLOCKED_PENDING_IBKR_CONTRACT_AND_RETURN_SOURCE"}
SOURCE_ACCESS_CLASSES = {
    "broker_read_only_account",
    "issuer_public_web_page",
    "exchange_listing_page",
    "issuer_or_download_route_review",
}

CAPITAL_AUTHORITY_KEYS = {
    "network_acquisition_authorized",
    "account_connection_authorized",
    "account_mutation_authorized",
    "market_data_subscription_purchase_authorized",
    "issuer_history_download_authorized",
    "historical_return_analysis",
    "candidate_admission",
    "learning_pilot_authorization",
    "production_admission",
    "risk_point_selection",
    "allocation",
    "deployment",
    "orders",
    "trades",
}


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_relative(value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"unsafe repo-relative path: {value}")
    return REPO_ROOT / path


def _is_nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_text_list(value: Any, *, allow_empty: bool = False) -> bool:
    return (
        isinstance(value, list)
        and (allow_empty or bool(value))
        and all(_is_nonempty_text(item) for item in value)
    )


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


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


def _validate_reference(issues: list[str], name: str, ref: Any) -> None:
    if not isinstance(ref, Mapping):
        issues.append(f"input_reference_{name}_must_be_mapping")
        return
    _schema_issues(
        issues,
        label=f"input_reference_{name}",
        actual=set(ref),
        required=REFERENCE_KEYS,
    )
    if not _is_nonempty_text(ref.get("role")):
        issues.append(f"input_reference_{name}_role_required")
    path_value = ref.get("path")
    digest = ref.get("sha256")
    if not isinstance(path_value, str) or not path_value:
        issues.append(f"input_reference_{name}_path_required")
        return
    if not isinstance(digest, str) or len(digest) != 64:
        issues.append(f"input_reference_{name}_sha256_required")
        return
    try:
        path = _repo_relative(path_value)
    except ValueError:
        issues.append(f"input_reference_{name}_unsafe_path")
        return
    if not path.exists():
        issues.append(f"input_reference_{name}_path_missing")
        return
    if _sha256(path) != digest:
        issues.append(f"input_reference_{name}_sha256_mismatch")


def _validate_source_candidate(
    issues: list[str],
    source: Any,
    *,
    prefix: str,
) -> None:
    if not isinstance(source, Mapping):
        issues.append(f"{prefix}_must_be_mapping")
        return
    _schema_issues(
        issues,
        label=prefix,
        actual=set(source),
        required=SOURCE_CANDIDATE_KEYS,
    )
    for key in ("source_id", "provider", "expected_grain", "role", "current_status"):
        if not _is_nonempty_text(source.get(key)):
            issues.append(f"{prefix}_{key}_required")
    if not isinstance(source.get("source_url"), str) or not str(source["source_url"]).startswith("https://"):
        issues.append(f"{prefix}_source_url_must_be_https")
    if source.get("access_class") not in SOURCE_ACCESS_CLASSES:
        issues.append(f"{prefix}_invalid_access_class")


def _validate_product_record(
    issues: list[str],
    record: Any,
    *,
    index: int,
) -> None:
    prefix = f"product_binding_record_{index}"
    if not isinstance(record, Mapping):
        issues.append(f"{prefix}_must_be_mapping")
        return

    _schema_issues(
        issues,
        label=prefix,
        actual=set(record),
        required=PRODUCT_RECORD_KEYS,
    )

    sleeve_id = record.get("sleeve_id")
    if sleeve_id not in EXPECTED_PRODUCTS:
        issues.append(f"{prefix}_invalid_sleeve_id")
        return
    expected = EXPECTED_PRODUCTS[str(sleeve_id)]
    if record.get("frozen_weight_percent") != FROZEN_WEIGHTS[str(sleeve_id)]:
        issues.append(f"{sleeve_id}_frozen_weight_percent_differs")

    identity = record.get("product_identity")
    if not isinstance(identity, Mapping):
        issues.append(f"{sleeve_id}_product_identity_must_be_mapping")
    else:
        _schema_issues(
            issues,
            label=f"{sleeve_id}_product_identity",
            actual=set(identity),
            required=PRODUCT_IDENTITY_KEYS,
        )
        for key in PRODUCT_IDENTITY_KEYS:
            if not _is_nonempty_text(identity.get(key)):
                issues.append(f"{sleeve_id}_product_identity_{key}_required")
        for key in ("isin", "ticker", "issuer", "trading_currency"):
            if identity.get(key) != expected[key]:
                issues.append(f"{sleeve_id}_product_identity_{key}_differs")

    census = record.get("census_binding")
    if not isinstance(census, Mapping):
        issues.append(f"{sleeve_id}_census_binding_must_be_mapping")
    else:
        _schema_issues(
            issues,
            label=f"{sleeve_id}_census_binding",
            actual=set(census),
            required=CENSUS_BINDING_KEYS,
        )
        if not _is_nonempty_text(census.get("census_status")):
            issues.append(f"{sleeve_id}_census_status_required")
        if not _is_text_list(census.get("source_evidence_ids")):
            issues.append(f"{sleeve_id}_source_evidence_ids_required")

    request = record.get("ibkr_contract_request")
    if not isinstance(request, Mapping):
        issues.append(f"{sleeve_id}_ibkr_contract_request_must_be_mapping")
    else:
        _schema_issues(
            issues,
            label=f"{sleeve_id}_ibkr_contract_request",
            actual=set(request),
            required=IBKR_REQUEST_KEYS,
        )
        if request.get("request_status") not in CONTRACT_STATUSES:
            issues.append(f"{sleeve_id}_invalid_contract_request_status")
        if request.get("read_only_only") is not True:
            issues.append(f"{sleeve_id}_ibkr_request_must_be_read_only")
        if request.get("sec_type") != "STK":
            issues.append(f"{sleeve_id}_sec_type_must_be_STK")
        if request.get("symbol") != expected["ticker"]:
            issues.append(f"{sleeve_id}_ibkr_symbol_differs")
        if request.get("currency") != expected["trading_currency"]:
            issues.append(f"{sleeve_id}_ibkr_currency_differs")
        if not _is_text_list(request.get("exchange_candidates")):
            issues.append(f"{sleeve_id}_exchange_candidates_required")
        if not _is_text_list(request.get("primary_exchange_candidates")):
            issues.append(f"{sleeve_id}_primary_exchange_candidates_required")
        if request.get("required_response_fields") != REQUIRED_IBKR_FIELDS:
            issues.append(f"{sleeve_id}_required_response_fields_differ")
        prohibited = request.get("prohibited_actions")
        if not _is_text_list(prohibited):
            issues.append(f"{sleeve_id}_prohibited_actions_required")
        elif not any("order" in action.lower() for action in prohibited):
            issues.append(f"{sleeve_id}_prohibited_actions_must_name_orders")

    source_binding = record.get("return_source_binding")
    if not isinstance(source_binding, Mapping):
        issues.append(f"{sleeve_id}_return_source_binding_must_be_mapping")
    else:
        _schema_issues(
            issues,
            label=f"{sleeve_id}_return_source_binding",
            actual=set(source_binding),
            required=RETURN_BINDING_KEYS,
        )
        if source_binding.get("binding_status") not in RETURN_SOURCE_STATUSES:
            issues.append(f"{sleeve_id}_invalid_return_source_status")
        if source_binding.get("required_history_fields") != REQUIRED_RETURN_HISTORY_FIELDS:
            issues.append(f"{sleeve_id}_required_history_fields_differ")
        if not _is_nonempty_text(source_binding.get("currency_rule")):
            issues.append(f"{sleeve_id}_currency_rule_required")
        if not _is_nonempty_text(source_binding.get("admitted_use_if_completed")):
            issues.append(f"{sleeve_id}_admitted_use_if_completed_required")
        candidates = source_binding.get("candidate_sources")
        if not isinstance(candidates, list) or not candidates:
            issues.append(f"{sleeve_id}_candidate_sources_required")
        else:
            for source_index, source in enumerate(candidates):
                _validate_source_candidate(
                    issues,
                    source,
                    prefix=f"{sleeve_id}_source_candidate_{source_index}",
                )

    liquidity = record.get("liquidity_observation_plan")
    if not isinstance(liquidity, Mapping):
        issues.append(f"{sleeve_id}_liquidity_observation_plan_must_be_mapping")
    else:
        _schema_issues(
            issues,
            label=f"{sleeve_id}_liquidity_observation_plan",
            actual=set(liquidity),
            required=LIQUIDITY_PLAN_KEYS,
        )
        if liquidity.get("plan_status") not in LIQUIDITY_STATUSES:
            issues.append(f"{sleeve_id}_invalid_liquidity_plan_status")
        if not _is_nonempty_text(liquidity.get("sampling_requirement")):
            issues.append(f"{sleeve_id}_sampling_requirement_required")
        if not _is_finite_number(liquidity.get("required_observations")) or liquidity["required_observations"] < 5:
            issues.append(f"{sleeve_id}_required_observations_must_be_at_least_5")
        if not _is_nonempty_text(liquidity.get("start_condition")):
            issues.append(f"{sleeve_id}_start_condition_required")
        if not _is_nonempty_text(liquidity.get("prohibited_use_before_completion")):
            issues.append(f"{sleeve_id}_prohibited_use_before_completion_required")

    if record.get("sleeve_binding_status") not in SLEEVE_STATUSES:
        issues.append(f"{sleeve_id}_invalid_sleeve_binding_status")
    if not _is_text_list(record.get("blockers")):
        issues.append(f"{sleeve_id}_blockers_required")


def _has_capital_authority(authority: Mapping[str, Any]) -> bool:
    return any(authority.get(key) is True for key in CAPITAL_AUTHORITY_KEYS)


def validate_ucits_binding(payload_or_path: Any = DEFAULT_RECEIPT_PATH) -> tuple[str, ...]:
    issues: list[str] = []
    data = (
        _load_json(payload_or_path)
        if isinstance(payload_or_path, Path)
        else payload_or_path
    )
    if not isinstance(data, Mapping):
        return ("receipt_must_be_mapping",)

    _schema_issues(
        issues,
        label="top_level",
        actual=set(data),
        required=TOP_LEVEL_KEYS,
    )
    if data.get("schema_version") != SCHEMA_VERSION:
        issues.append("schema_version_differs")
    if data.get("artifact") != ARTIFACT:
        issues.append("artifact_differs")
    if data.get("owner_profile_id") != OWNER_PROFILE_ID:
        issues.append("owner_profile_id_differs")
    if data.get("candidate_id") != "slate-v1-equity-architecture-exact-ucits":
        issues.append("candidate_id_differs")
    if data.get("registry_idea_id") != "v22-equity-architecture-60-25-10-5":
        issues.append("registry_idea_id_differs")
    if data.get("l1d7_gap_id") != "l1d7_ucits_contract_nav_liquidity_binding":
        issues.append("l1d7_gap_id_differs")
    if data.get("status") != STATUS:
        issues.append("status_differs")
    authority = data.get("authority")
    if authority != AUTHORITY:
        issues.append("authority_widened_or_changed")
    if isinstance(authority, Mapping) and _has_capital_authority(authority):
        issues.append("capital_or_external_authority_present")
    if data.get("policy") != POLICY:
        issues.append("policy_differs")
    if not _is_nonempty_text(data.get("source_role_boundary")):
        issues.append("source_role_boundary_required")
    if not _is_nonempty_text(data.get("contract_resolution_method")):
        issues.append("contract_resolution_method_required")

    refs = data.get("input_references")
    if not isinstance(refs, Mapping):
        issues.append("input_references_must_be_mapping")
    else:
        missing_refs = sorted(REQUIRED_INPUT_REFERENCES - set(refs))
        extra_refs = sorted(set(refs) - REQUIRED_INPUT_REFERENCES)
        if missing_refs:
            issues.append(f"input_references_missing:{','.join(missing_refs)}")
        if extra_refs:
            issues.append(f"input_references_unexpected:{','.join(extra_refs)}")
        for name, ref in refs.items():
            _validate_reference(issues, str(name), ref)

    records = data.get("product_binding_records")
    if not isinstance(records, list) or len(records) != 4:
        issues.append("product_binding_records_must_have_four_items")
        records = []
    seen_sleeves: set[str] = set()
    for index, record in enumerate(records):
        if isinstance(record, Mapping) and isinstance(record.get("sleeve_id"), str):
            seen_sleeves.add(record["sleeve_id"])
        _validate_product_record(issues, record, index=index)
    if seen_sleeves != set(FROZEN_WEIGHTS):
        issues.append("product_binding_sleeve_set_differs")

    aggregate = data.get("aggregate_results")
    if not isinstance(aggregate, Mapping):
        issues.append("aggregate_results_must_be_mapping")
    else:
        _schema_issues(
            issues,
            label="aggregate_results",
            actual=set(aggregate),
            required=AGGREGATE_KEYS,
        )
        counter = Counter()
        for record in records:
            if not isinstance(record, Mapping):
                continue
            counter["selected_product_count"] += 1
            request = record.get("ibkr_contract_request") or {}
            if isinstance(request, Mapping) and request.get("request_status") in CONTRACT_STATUSES:
                counter["contract_resolution_prepared_count"] += 1
            source_binding = record.get("return_source_binding") or {}
            if isinstance(source_binding, Mapping) and source_binding.get("candidate_sources"):
                counter["return_source_candidate_identified_count"] += 1
            liquidity = record.get("liquidity_observation_plan") or {}
            if isinstance(liquidity, Mapping) and liquidity.get("plan_status") in LIQUIDITY_STATUSES:
                counter["liquidity_plans_prepared_count"] += 1

        expected_counts = {
            "selected_product_count": counter["selected_product_count"],
            "contract_resolution_prepared_count": counter["contract_resolution_prepared_count"],
            "contracts_resolved_count": 0,
            "return_source_candidate_identified_count": counter["return_source_candidate_identified_count"],
            "return_sources_hash_bound_count": 0,
            "liquidity_plans_prepared_count": counter["liquidity_plans_prepared_count"],
            "prospective_liquidity_evidence_count": 0,
            "ready_for_return_test_count": 0,
        }
        for key, expected_value in expected_counts.items():
            if aggregate.get(key) != expected_value:
                issues.append(f"aggregate_results_{key}_differs")
        if aggregate.get("account_connection_authorized") is not False:
            issues.append("aggregate_results_account_connection_authorized_must_be_false")
        if aggregate.get("capital_authority_present") is not False:
            issues.append("aggregate_results_capital_authority_present_must_be_false")
        if aggregate.get("overall_status") != STATUS:
            issues.append("aggregate_results_overall_status_differs")

    quality = data.get("quality_controls")
    if not isinstance(quality, Mapping):
        issues.append("quality_controls_must_be_mapping")
    else:
        _schema_issues(
            issues,
            label="quality_controls",
            actual=set(quality),
            required=QUALITY_CONTROL_KEYS,
        )
        false_controls = [key for key in QUALITY_CONTROL_KEYS if quality.get(key) is not True]
        if false_controls:
            issues.append(f"quality_controls_false:{','.join(sorted(false_controls))}")

    if not _is_text_list(data.get("blocking_items")):
        issues.append("blocking_items_required")
    if not _is_text_list(data.get("next_actions")):
        issues.append("next_actions_required")

    return tuple(issues)


def validate_ucits_binding_file(path: Path = DEFAULT_RECEIPT_PATH) -> tuple[str, ...]:
    return validate_ucits_binding(path)


def load_ucits_binding(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    return _load_json(path)


def summarize_ucits_binding(path: Path = DEFAULT_RECEIPT_PATH) -> dict[str, Any]:
    data = _load_json(path)
    aggregate = data.get("aggregate_results") or {}
    return {
        "status": data.get("status"),
        "selected_product_count": aggregate.get("selected_product_count"),
        "contracts_resolved_count": aggregate.get("contracts_resolved_count"),
        "return_sources_hash_bound_count": aggregate.get("return_sources_hash_bound_count"),
        "ready_for_return_test_count": aggregate.get("ready_for_return_test_count"),
        "account_connection_authorized": aggregate.get("account_connection_authorized"),
        "capital_authority_present": aggregate.get("capital_authority_present"),
        "blocking_items": data.get("blocking_items"),
    }

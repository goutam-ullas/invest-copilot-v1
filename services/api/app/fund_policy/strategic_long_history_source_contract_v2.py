from __future__ import annotations

from collections.abc import Mapping
from typing import Any


SLEEVE_ORDER = (
    "cash_EUR_overnight",
    "global_equity",
    "nominal_EUR_government_bonds",
    "EUR_inflation_linked_bonds",
    "physical_gold",
    "broad_commodities",
)
STATE_ORDER = (
    "ABSENT",
    "DOCUMENTED_UNVERIFIED",
    "SOURCE_BOUND",
    "INDEPENDENTLY_REVIEWED",
)
IDENTITIES = {
    "cash_EUR_overnight": "Xtrackers_exact_benchmark_version_chain_ending_in_Solactive_ESTR_plus_8_5_Daily_Total_Return",
    "global_equity": "MSCI_ACWI_IMI_Index",
    "nominal_EUR_government_bonds": "Bloomberg_Euro_Treasury_Bond_Index",
    "EUR_inflation_linked_bonds": "BBG_Euro_Government_Inflation_Linked_Bond_Index_EUR",
    "physical_gold": "LBMA_Gold_Price",
    "broad_commodities": "Bloomberg_Commodity_Euro_Total_Return_Index",
}
FALSE_AUTHORITY_FIELDS = {
    "provider_contact",
    "series_download_or_API_call",
    "sample_trial_or_economic_value_access",
    "new_data_purchase_or_subscription",
    "proxy_or_splice_admission",
    "SP2b_empirical_transferability_testing",
    "historical_PIT_admission",
    "candidate_ranking_or_selection",
    "owner_option_generation",
    "policy_or_mandate_conclusion",
    "allocation_deployment_orders_or_trades",
}


def validate_contract(payload: Mapping[str, Any], required_fields: tuple[str, ...]) -> None:
    if payload.get("artifact") != "strategic_policy_long_history_source_contract_v2":
        raise ValueError("unexpected artifact")
    if tuple(payload["field_state_machine"]["states"]) != STATE_ORDER:
        raise ValueError("state sequence changed")
    identities = payload["supported_identity_granularity"]
    if tuple(identities) != SLEEVE_ORDER:
        raise ValueError("sleeve sequence changed")
    if {key: value["primary_family"] for key, value in identities.items()} != IDENTITIES:
        raise ValueError("source family identity changed")

    field_states = payload["per_sleeve_field_states"]
    if tuple(field_states) != SLEEVE_ORDER:
        raise ValueError("field-state sleeve sequence changed")
    allowed_fields = set(required_fields)
    for sleeve_id, state_payload in field_states.items():
        if state_payload["default_state"] not in STATE_ORDER:
            raise ValueError(f"invalid default state for {sleeve_id}")
        if set(state_payload["overrides"]) - allowed_fields:
            raise ValueError(f"unknown metadata field for {sleeve_id}")
        effective = {
            field: state_payload["overrides"].get(field, state_payload["default_state"])
            for field in required_fields
        }
        if set(effective) != allowed_fields or any(state not in STATE_ORDER for state in effective.values()):
            raise ValueError(f"invalid effective state map for {sleeve_id}")
        if state_payload["overall_admissibility_state"] != "UNRESOLVED_METADATA":
            raise ValueError(f"premature metadata admission for {sleeve_id}")

    gate = payload["SP2b_transferability_gate"]
    if gate["status"] != "DORMANT_UNSPECIFIED":
        raise ValueError("SP2b gate opened")
    if gate["v1_numeric_bounds_accepted"] or gate["v1_minimum_overlap_accepted"]:
        raise ValueError("rejected v1 transferability rule reused")
    if gate["economic_values_permitted"]:
        raise ValueError("economic values opened")

    authority = payload["authority"]
    if authority.get("public_metadata_reconciliation") is not True:
        raise ValueError("metadata reconciliation unexpectedly closed")
    if set(authority) != FALSE_AUTHORITY_FIELDS | {"public_metadata_reconciliation"}:
        raise ValueError("authority schema changed")
    if any(authority[field] is not False for field in FALSE_AUTHORITY_FIELDS):
        raise ValueError("downstream authority opened")

"""Validate and expand owner-scoped research cost assumptions."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


REQUIRED_INSTRUMENTS = {
    "global_equity", "cash", "nominal_government_bonds",
    "inflation_linked_bonds", "gold", "broad_commodities", "managed_futures",
}
REQUIRED_COMPONENTS = {
    "fund_expense_ratio", "bid_ask_spread", "commissions_and_fees",
    "market_impact", "fx_conversion", "withholding_tax", "financing_and_collateral",
}
ALLOWED_UNITS = {"basis_points"}
ALLOWED_EVIDENCE_STATUSES = {
    "current_issuer_document",
    "official_broker_schedule_research_assumption",
    "official_broker_schedule_conservative_auto_fx_assumption",
    "execution_observation_required",
    "funded_vehicle_assumption_requires_structure_review",
    "pending_dutch_tax_specialist",
    "unresolved_vehicle",
}
APPLICATION_RULE_BY_COMPONENT = {
    "fund_expense_ratio": "reported_embedded_in_issuer_net_return_do_not_deduct_again",
    "commissions_and_fees": "deduct_on_each_purchase_and_sale",
    "fx_conversion": "deduct_only_when_currency_conversion_is_executed",
    "bid_ask_spread": "deduct_half_spread_on_each_purchase_and_sale",
    "market_impact": "deduct_on_each_purchase_and_sale_after_observation_calibration",
    "financing_and_collateral": "deduct_annually_only_if_not_embedded_in_funded_vehicle_return",
    "withholding_tax": "do_not_apply_until_dutch_specialist_confirms_cash_flow_treatment",
}
CANONICAL_EVIDENCE_BY_COMPONENT = {
    "fund_expense_ratio": {"current_issuer_document", "validated"},
    "bid_ask_spread": {"validated_observed", "validated"},
    "commissions_and_fees": {"official_broker_schedule_reconciled", "validated"},
    "market_impact": {"validated_observed", "validated"},
    "fx_conversion": {"official_broker_schedule_reconciled", "validated"},
    "financing_and_collateral": {"validated_observed", "validated"},
    "withholding_tax": {"specialist_confirmed", "validated"},
}


def load_and_expand_cost_model(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "1.0":
        raise ValueError("unsupported cost-model schema")
    components = payload.get("components") or {}
    if set(components) != REQUIRED_COMPONENTS:
        raise ValueError("cost-model components do not match the required set")
    rows: list[dict[str, Any]] = []
    for component, spec in components.items():
        if spec.get("unit") not in ALLOWED_UNITS:
            raise ValueError(f"unsupported cost unit for {component}")
        if spec.get("evidence_status") not in ALLOWED_EVIDENCE_STATUSES:
            raise ValueError(f"unsupported evidence status for {component}")
        if spec.get("application_rule") != APPLICATION_RULE_BY_COMPONENT[component]:
            raise ValueError(f"invalid application rule for {component}")
        status_overrides = spec.get("evidence_status_by_instrument") or {}
        if not set(status_overrides).issubset(REQUIRED_INSTRUMENTS):
            raise ValueError(f"unknown evidence-status instrument for {component}")
        if any(status not in ALLOWED_EVIDENCE_STATUSES for status in status_overrides.values()):
            raise ValueError(f"unsupported evidence-status override for {component}")
        values = spec.get("values")
        if values is None:
            values = {instrument: spec.get("default_value") for instrument in REQUIRED_INSTRUMENTS}
        if set(values) != REQUIRED_INSTRUMENTS:
            raise ValueError(f"cost instruments incomplete for {component}")
        for instrument, raw_value in sorted(values.items()):
            value = float(raw_value)
            if value < 0 or not value < float("inf"):
                raise ValueError("cost values must be finite and non-negative")
            evidence = {
                "owner_profile_id": payload["owner_profile_id"],
                "instrument_id": instrument,
                "component": component,
                "asof_date": payload["asof_date"],
                "value": value,
                "unit": spec["unit"],
                "application_rule": spec["application_rule"],
                "evidence_status": status_overrides.get(instrument, spec["evidence_status"]),
                "model_version": payload["model_version"],
                "source": _component_source(component, payload["sources"]),
            }
            evidence["evidence_hash"] = hashlib.sha256(
                json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            rows.append(evidence)
    if len(rows) != len(REQUIRED_INSTRUMENTS) * len(REQUIRED_COMPONENTS):
        raise ValueError("cost-model expansion is incomplete")
    return payload, rows


def _component_source(component: str, sources: Mapping[str, str]) -> str:
    if component == "fund_expense_ratio":
        return str(sources["issuer_fees"])
    if component == "commissions_and_fees":
        return str(sources["ibkr_equity_commissions"])
    if component == "fx_conversion":
        return str(sources["ibkr_fx_commissions"])
    return f"research_assumption:{component}"


def summarize_cost_model(payload: Mapping[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = sorted({row["evidence_status"] for row in rows})
    canonical_eligible = bool((payload.get("controls") or {}).get("canonical_publication_eligible"))
    return {
        "schema_version": "1.0",
        "artifact": "fund_research_cost_model_candidate",
        "owner_profile_id": payload["owner_profile_id"],
        "model_version": payload["model_version"],
        "asof_date": payload["asof_date"],
        "instrument_count": len({row["instrument_id"] for row in rows}),
        "component_count": len({row["component"] for row in rows}),
        "expanded_pair_count": len(rows),
        "evidence_statuses": statuses,
        "canonical_publication_eligible": canonical_eligible,
        "remaining_blockers": [
            "live_listing_spread_depth_and_market_impact_observations",
            "exact_IBKR_contract_and_commission_reconciliation",
            "dutch_tax_specialist_confirmation",
            "managed_futures_vehicle_admission",
        ],
        "controls": {
            "research_use_only": True,
            "database_mutation_performed": False,
            "capital_deployment_authorized": False,
        },
    }

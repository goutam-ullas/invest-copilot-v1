from __future__ import annotations

import json

import pytest

from app.fund_policy.cost_assumptions import (
    APPLICATION_RULE_BY_COMPONENT,
    load_and_expand_cost_model,
    summarize_cost_model,
)


def _payload():
    instruments = [
        "global_equity", "cash", "nominal_government_bonds",
        "inflation_linked_bonds", "gold", "broad_commodities", "managed_futures",
    ]
    components = {}
    for component in [
        "fund_expense_ratio", "bid_ask_spread", "commissions_and_fees",
        "market_impact", "fx_conversion", "withholding_tax", "financing_and_collateral",
    ]:
        components[component] = {
            "unit": "basis_points",
            "application_rule": APPLICATION_RULE_BY_COMPONENT[component],
            "evidence_status": "official_broker_schedule_research_assumption",
            "values": {instrument: 1 for instrument in instruments},
        }
    return {
        "schema_version": "1.0", "owner_profile_id": "owner",
        "model_version": "v1", "asof_date": "2026-08-04",
        "sources": {
            "issuer_fees": "issuer", "ibkr_equity_commissions": "broker",
            "ibkr_fx_commissions": "fx",
        },
        "components": components,
        "controls": {"canonical_publication_eligible": False},
    }


def test_cost_model_expands_every_instrument_component_pair(tmp_path):
    path = tmp_path / "costs.json"
    path.write_text(json.dumps(_payload()))
    payload, rows = load_and_expand_cost_model(path)
    summary = summarize_cost_model(payload, rows)
    assert len(rows) == 49
    assert len({row["evidence_hash"] for row in rows}) == 49
    assert summary["canonical_publication_eligible"] is False
    expense = next(row for row in rows if row["component"] == "fund_expense_ratio")
    assert expense["application_rule"] == "reported_embedded_in_issuer_net_return_do_not_deduct_again"


def test_cost_model_rejects_missing_instrument(tmp_path):
    payload = _payload()
    del payload["components"]["market_impact"]["values"]["gold"]
    path = tmp_path / "costs.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="instruments incomplete"):
        load_and_expand_cost_model(path)


def test_cost_model_rejects_obsolete_units(tmp_path):
    payload = _payload()
    payload["components"]["market_impact"]["unit"] = "basis_points_one_way"
    path = tmp_path / "costs.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="unsupported cost unit"):
        load_and_expand_cost_model(path)


def test_cost_model_rejects_ter_double_deduction_rule(tmp_path):
    payload = _payload()
    payload["components"]["fund_expense_ratio"]["application_rule"] = (
        "deduct_on_each_purchase_and_sale"
    )
    path = tmp_path / "costs.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="invalid application rule"):
        load_and_expand_cost_model(path)

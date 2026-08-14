from __future__ import annotations

import pytest

from app.fund_policy.strategic_d3_transition import calculate_transition_research


def _cost_model():
    return {
        "evidence_complete": True,
        "commission_rate_bps": 10,
        "commission_minimum_eur": 4,
        "commission_maximum_eur": None,
        "buy_slippage_bps": 8,
        "sell_slippage_bps": 9,
    }


def _inputs():
    return {
        "mandate_nav_eur": 100_000,
        "deployable_capital_eur": 99_000,
        "tax_reserve_eur": 1_000,
        "target_weights": {"equity": 0.6, "bonds": 0.3, "cash": 0.1},
        "current_positions": [
            {"position_id": "legacy-equity", "sleeve": "equity", "market_value_eur": 70_000,
             "retention_eligible": False, "unrealized_gain_eur": 12_000,
             "sale_cost_model": _cost_model()},
            {"position_id": "target-bonds", "sleeve": "bonds", "market_value_eur": 20_000,
             "retention_eligible": True, "unrealized_gain_eur": -1_000},
            {"position_id": "cash", "sleeve": "cash", "market_value_eur": 10_000,
             "retention_eligible": True, "unrealized_gain_eur": 0},
        ],
        "admitted_instruments": {"equity": True, "bonds": True, "cash": True},
        "execution_cost_models": {
            "equity": _cost_model(), "bonds": _cost_model(), "cash": _cost_model(),
        },
        "account_truth_current": True,
    }


def test_transition_reports_retain_sell_buy_cost_and_tax_sensitivity_without_orders():
    result = calculate_transition_research(**_inputs())
    rows = {row["sleeve"]: row for row in result["sleeves"]}
    assert rows["equity"]["target_value_eur"] == pytest.approx(59_400)
    assert rows["equity"]["legacy_sale_value_eur"] == 70_000
    assert rows["equity"]["purchase_value_eur"] == pytest.approx(59_400)
    assert rows["bonds"]["retained_value_eur"] == 20_000
    assert rows["bonds"]["purchase_value_eur"] == pytest.approx(9_700)
    assert rows["cash"]["target_value_eur"] == pytest.approx(10_900)
    assert rows["cash"]["purchase_value_eur"] == pytest.approx(900)
    assert result["total_sales_eur"] == 70_000
    assert result["total_purchases_eur"] == pytest.approx(70_000)
    assert result["realized_gain_sensitivity_eur"] == 12_000
    assert result["post_cost_target_funding_shortfall_eur"] == pytest.approx(
        result["estimated_execution_cost_eur"]
    )
    assert result["tax_amount_estimated"] is False
    assert result["quantities_or_orders_produced"] is False
    assert result["trades_authorized"] is False


@pytest.mark.parametrize(("mutation", "message"), (
    (lambda body: body.update(account_truth_current=False), "account truth"),
    (lambda body: body["admitted_instruments"].update(equity=False), "must be admitted"),
    (lambda body: body["execution_cost_models"]["equity"].update(evidence_complete=False), "execution-cost"),
    (lambda body: body["target_weights"].update(equity=0.5), "sum to one"),
    (lambda body: body["current_positions"][0].update(market_value_eur=60_000), "reconcile"),
    (lambda body: body["current_positions"][0].pop("unrealized_gain_eur"), "must be explicit"),
    (lambda body: body["current_positions"][0].pop("retention_eligible"), "must be explicit"),
    (lambda body: body["current_positions"][0].pop("sale_cost_model"), "sale-cost evidence"),
))
def test_transition_fails_closed_when_required_evidence_is_absent(mutation, message):
    values = _inputs()
    mutation(values)
    with pytest.raises(ValueError, match=message):
        calculate_transition_research(**values)


def test_commission_minimum_applies_per_legacy_position_not_once_per_sleeve():
    values = _inputs()
    values["current_positions"] = [
        {"position_id": "legacy-a", "sleeve": "equity", "market_value_eur": 100,
         "retention_eligible": False, "unrealized_gain_eur": 0,
         "sale_cost_model": _cost_model()},
        {"position_id": "legacy-b", "sleeve": "equity", "market_value_eur": 100,
         "retention_eligible": False, "unrealized_gain_eur": 0,
         "sale_cost_model": _cost_model()},
        {"position_id": "target-equity", "sleeve": "equity", "market_value_eur": 69_800,
         "retention_eligible": True, "unrealized_gain_eur": 0},
        {"position_id": "target-bonds", "sleeve": "bonds", "market_value_eur": 20_000,
         "retention_eligible": True, "unrealized_gain_eur": 0},
        {"position_id": "cash", "sleeve": "cash", "market_value_eur": 10_000,
         "retention_eligible": True, "unrealized_gain_eur": 0},
    ]
    result = calculate_transition_research(**values)
    equity = next(row for row in result["sleeves"] if row["sleeve"] == "equity")
    assert equity["estimated_execution_cost_eur"] > 8


def test_reserve_requires_cash_sleeve_and_cash_admission_even_at_zero_weight():
    values = _inputs()
    values["target_weights"] = {"equity": 0.7, "bonds": 0.3, "cash": 0.0}
    values["admitted_instruments"]["cash"] = False
    with pytest.raises(ValueError, match="must be admitted"):
        calculate_transition_research(**values)

    values = _inputs()
    values["target_weights"] = {"equity": 0.7, "bonds": 0.3}
    values["admitted_instruments"].pop("cash")
    values["execution_cost_models"].pop("cash")
    for position in values["current_positions"]:
        if position["sleeve"] == "cash":
            position["sleeve"] = "equity"
    with pytest.raises(ValueError, match="target weights"):
        calculate_transition_research(**values)


def test_target_instrument_surplus_uses_pro_rata_gain_sensitivity():
    values = _inputs()
    values["current_positions"] = [
        {"position_id": "target-equity", "sleeve": "equity", "market_value_eur": 70_000,
         "retention_eligible": True, "unrealized_gain_eur": 14_000},
        {"position_id": "target-bonds", "sleeve": "bonds", "market_value_eur": 20_000,
         "retention_eligible": True, "unrealized_gain_eur": 0},
        {"position_id": "cash", "sleeve": "cash", "market_value_eur": 10_000,
         "retention_eligible": True, "unrealized_gain_eur": 0},
    ]
    result = calculate_transition_research(**values)
    expected = 14_000 * (10_600 / 70_000)
    assert result["realized_gain_sensitivity_eur"] == pytest.approx(expected)

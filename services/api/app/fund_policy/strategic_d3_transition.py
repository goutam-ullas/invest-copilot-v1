"""Pure, non-executable D3C transition research calculations."""

from __future__ import annotations

import math
from typing import Any, Iterable, Mapping

from app.fund_policy.strategic_d3_execution import commission_eur


def _finite_nonnegative(value: Any, label: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{label} must be finite and nonnegative")
    return number


def _transaction_cost(notional: float, model: Mapping[str, Any], side: str) -> float:
    if notional <= 0:
        return 0.0
    slippage = _finite_nonnegative(model[f"{side}_slippage_bps"], f"{side} slippage")
    commission = commission_eur(
        notional,
        rate_bps=_finite_nonnegative(model["commission_rate_bps"], "commission rate"),
        minimum_eur=_finite_nonnegative(model["commission_minimum_eur"], "commission minimum"),
        maximum_eur=(
            None if model.get("commission_maximum_eur") is None
            else _finite_nonnegative(model["commission_maximum_eur"], "commission maximum")
        ),
    )
    return commission + notional * slippage / 10_000


def calculate_transition_research(
    *,
    mandate_nav_eur: float,
    deployable_capital_eur: float,
    tax_reserve_eur: float,
    target_weights: Mapping[str, float],
    current_positions: Iterable[Mapping[str, Any]],
    admitted_instruments: Mapping[str, bool],
    execution_cost_models: Mapping[str, Mapping[str, Any]],
    account_truth_current: bool,
) -> dict[str, Any]:
    """Calculate a gated research transition without quantities or order instructions."""
    nav = _finite_nonnegative(mandate_nav_eur, "mandate NAV")
    deployable = _finite_nonnegative(deployable_capital_eur, "deployable capital")
    reserve = _finite_nonnegative(tax_reserve_eur, "tax reserve")
    if nav <= 0 or not math.isclose(deployable + reserve, nav, abs_tol=0.01):
        raise ValueError("deployable capital and reserve must reconcile to mandate NAV")
    if account_truth_current is not True:
        raise ValueError("current authenticated account truth is required")

    weights = {str(sleeve): float(weight) for sleeve, weight in target_weights.items()}
    if (
        not weights
        or "cash" not in weights
        or any(not sleeve or not math.isfinite(weight) or weight < 0 for sleeve, weight in weights.items())
        or not math.isclose(sum(weights.values()), 1.0, abs_tol=1e-12)
    ):
        raise ValueError("target weights must be finite, nonnegative, and sum to one")
    if set(admitted_instruments) != set(weights) or set(execution_cost_models) != set(weights):
        raise ValueError("admission and execution evidence must cover every target sleeve")
    if any(
        (deployable * weight + (reserve if sleeve == "cash" else 0.0)) > 0
        and admitted_instruments[sleeve] is not True
        for sleeve, weight in weights.items()
    ):
        raise ValueError("every positive-weight target instrument must be admitted")

    positions = []
    seen_ids: set[str] = set()
    for raw in current_positions:
        position_id = str(raw.get("position_id", ""))
        sleeve = str(raw.get("sleeve", ""))
        if not position_id or position_id in seen_ids or sleeve not in weights:
            raise ValueError("current position identity or sleeve is invalid")
        if not isinstance(raw.get("retention_eligible"), bool) or "unrealized_gain_eur" not in raw:
            raise ValueError("retention eligibility and unrealized gain must be explicit")
        legacy_sale_model = raw.get("sale_cost_model")
        if raw["retention_eligible"] is False and (
            not isinstance(legacy_sale_model, Mapping)
            or legacy_sale_model.get("evidence_complete") is not True
        ):
            raise ValueError("each legacy position requires completed sale-cost evidence")
        seen_ids.add(position_id)
        positions.append({
            "position_id": position_id,
            "sleeve": sleeve,
            "market_value_eur": _finite_nonnegative(raw.get("market_value_eur"), "position value"),
            "retention_eligible": raw["retention_eligible"],
            "unrealized_gain_eur": float(raw["unrealized_gain_eur"]),
            "sale_cost_model": legacy_sale_model,
        })
        if not math.isfinite(positions[-1]["unrealized_gain_eur"]):
            raise ValueError("unrealized gain must be finite")
    if not math.isclose(sum(item["market_value_eur"] for item in positions), nav, abs_tol=0.01):
        raise ValueError("current positions must reconcile to mandate NAV")

    rows = []
    total_sales = total_purchases = total_cost = 0.0
    realized_gain_sensitivity = realized_loss_sensitivity = 0.0
    for sleeve, weight in weights.items():
        model = execution_cost_models[sleeve]
        if model.get("evidence_complete") is not True:
            raise ValueError("completed execution-cost evidence is required")
        sleeve_positions = [item for item in positions if item["sleeve"] == sleeve]
        retained = sum(item["market_value_eur"] for item in sleeve_positions if item["retention_eligible"])
        legacy = [item for item in sleeve_positions if not item["retention_eligible"]]
        target = deployable * weight + (reserve if sleeve == "cash" else 0.0)
        target_sale = max(0.0, retained - target)
        purchase = max(0.0, target - retained)
        legacy_sale = sum(item["market_value_eur"] for item in legacy)
        sale_cost = sum(
            _transaction_cost(item["market_value_eur"], item["sale_cost_model"], "sell")
            for item in legacy
        ) + _transaction_cost(target_sale, model, "sell")
        purchase_cost = _transaction_cost(purchase, model, "buy")
        sleeve_sales = legacy_sale + target_sale
        sleeve_cost = sale_cost + purchase_cost
        total_sales += sleeve_sales
        total_purchases += purchase
        total_cost += sleeve_cost
        realized_gain_sensitivity += sum(max(0.0, item["unrealized_gain_eur"]) for item in legacy)
        realized_loss_sensitivity += sum(max(0.0, -item["unrealized_gain_eur"]) for item in legacy)
        retained_sale_fraction = target_sale / retained if retained else 0.0
        realized_gain_sensitivity += retained_sale_fraction * sum(
            max(0.0, item["unrealized_gain_eur"])
            for item in sleeve_positions if item["retention_eligible"]
        )
        realized_loss_sensitivity += retained_sale_fraction * sum(
            max(0.0, -item["unrealized_gain_eur"])
            for item in sleeve_positions if item["retention_eligible"]
        )
        rows.append({
            "sleeve": sleeve,
            "target_weight": weight,
            "target_value_eur": target,
            "retained_value_eur": min(retained, target),
            "legacy_sale_value_eur": legacy_sale,
            "target_instrument_sale_value_eur": target_sale,
            "purchase_value_eur": purchase,
            "estimated_execution_cost_eur": sleeve_cost,
        })

    return {
        "status": "research_only_no_orders",
        "sleeves": rows,
        "total_sales_eur": total_sales,
        "total_purchases_eur": total_purchases,
        "gross_traded_notional_eur": total_sales + total_purchases,
        "gross_traded_notional_fraction_of_nav": (total_sales + total_purchases) / nav,
        "one_way_turnover_fraction_of_nav": max(total_sales, total_purchases) / nav,
        "estimated_execution_cost_eur": total_cost,
        "post_cost_target_funding_shortfall_eur": total_purchases + total_cost - total_sales,
        "realized_gain_sensitivity_eur": realized_gain_sensitivity,
        "realized_loss_sensitivity_eur": realized_loss_sensitivity,
        "gain_realization_method": "full_legacy_exit_plus_pro_rata_retained_surplus_sensitivity",
        "tax_amount_estimated": False,
        "quantities_or_orders_produced": False,
        "allocation_authorized": False,
        "capital_deployment_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
    }

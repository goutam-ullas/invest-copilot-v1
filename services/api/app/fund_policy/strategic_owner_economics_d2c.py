"""Provisional Dutch owner-tax and retained-reserve sensitivity for strategic candidates."""

from __future__ import annotations

from decimal import Decimal
import math
from typing import Any, Mapping, Sequence

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import canonical_strategic_static_optimizer_executor_v2 as ledger_api
from app.fund_policy import strategic_owner_economics_d2a as d2a
from app.fund_policy import strategic_owner_economics_d2b as d2b


TAX_NAV = Decimal("259270.17")
MANDATE_NAV = Decimal("307432.30")
DEPLOYABLE_CAPITAL = Decimal("304396.29")
RESERVE = Decimal("3036.01")


class StrategicOwnerEconomicsD2CError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategicOwnerEconomicsD2CError(message)


def _decimal(value: Any) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except Exception as exc:
        raise StrategicOwnerEconomicsD2CError("owner economics amount differs") from exc
    _require(parsed.is_finite(), "owner economics amount differs")
    return parsed


def validate_context(tax: Mapping[str, Any], deployable: Mapping[str, Any], signed: Mapping[str, Any], acceptance: Mapping[str, Any]) -> dict[str, float]:
    _require(tax.get("artifact") == "provisional_nl_box3_tax_reserve" and tax.get("assessment_year") == 2026 and tax.get("valuation_date") == "2026-01-01", "tax artifact identity differs")
    calculation = tax.get("calculation")
    _require(isinstance(calculation, Mapping) and _decimal(calculation.get("mandate_nav_eur")) == TAX_NAV and _decimal(calculation.get("provisional_reserve_eur")) == RESERVE, "tax artifact amount differs")
    _require(tax.get("controls", {}).get("tax_payment_source") == "outside_mandate" and tax.get("controls", {}).get("reserve_retained_within_mandate") is True, "tax treatment differs")
    deploy_calc = deployable.get("calculation")
    _require(deployable.get("artifact") == "stage_1_deployable_capital_calculation" and isinstance(deploy_calc, Mapping), "deployable artifact identity differs")
    _require(_decimal(deploy_calc.get("reconciled_net_broker_nav_eur")) == MANDATE_NAV and _decimal(deploy_calc.get("deployable_capital_eur")) == DEPLOYABLE_CAPITAL and _decimal(deploy_calc.get("less_tax_reserve_eur")) == RESERVE, "deployable capital amount differs")
    _require(signed.get("artifact") == "stage_1_signed_completion_envelope" and signed.get("status") == "passed_owner_signed" and _decimal(signed.get("deployable_capital", {}).get("amount")) == DEPLOYABLE_CAPITAL, "signed capital identity differs")
    _require(acceptance.get("decision") == "accepted_for_stage2_provisional_research_measurement" and acceptance.get("accepted_scope", {}).get("after_tax_candidate_ranking") is False and _decimal(acceptance.get("accepted_measurement_evidence", {}).get("provisional_reserve_eur")) == RESERVE, "tax acceptance differs")
    _require(DEPLOYABLE_CAPITAL + RESERVE == MANDATE_NAV, "capital identity differs")
    return {
        "deployable_fraction": float(DEPLOYABLE_CAPITAL / MANDATE_NAV),
        "reserve_fraction": float(RESERVE / MANDATE_NAV),
        "tax_fraction_of_tax_valuation_nav": float(RESERVE / TAX_NAV),
        "tax_fraction_of_signed_mandate_nav": float(RESERVE / MANDATE_NAV),
    }


def _interval(values: Sequence[float]) -> dict[str, float]:
    return {"lower": min(values), "upper": max(values)}


def analyze_candidate(candidate_id: str, paths: Sequence[Mapping[str, Any]], candidate_months: Sequence[str], cash_returns: Sequence[float], deployable_fraction: float, reserve_fraction: float) -> dict[str, Any]:
    _require(len(paths) == runtime.CANONICAL_VARIANT_COUNT and len(candidate_months) == len(cash_returns) == d2a.RETURN_COUNT, "candidate comparison set differs")
    unreserved_full, constrained_full, full_cost, rolling_cost = [], [], [], []
    for path in paths:
        _require(path.get("completed_origin_count") == d2a.RETURN_COUNT, "candidate path is incomplete")
        candidate = d2a._ledger_returns(path.get("fund_returns", []))
        constrained = [deployable_fraction * value + reserve_fraction * cash for value, cash in zip(candidate, cash_returns, strict=True)]
        unreserved_annual = d2a.annualized_geometric_return(candidate)
        constrained_annual = d2a.annualized_geometric_return(constrained)
        unreserved_full.append(unreserved_annual)
        constrained_full.append(constrained_annual)
        full_cost.append(unreserved_annual - constrained_annual)
        for start in range(d2a.ROLLING_WINDOW_COUNT):
            end = start + d2a.ROLLING_MONTHS
            rolling_cost.append(d2a.annualized_geometric_return(candidate[start:end]) - d2a.annualized_geometric_return(constrained[start:end]))
    return {
        "candidate_id": candidate_id,
        "variant_count": len(paths),
        "unreserved_full_period_annualized_return": _interval(unreserved_full),
        "reserve_constrained_full_period_annualized_return": _interval(constrained_full),
        "reserve_opportunity_cost_full_period": _interval(full_cost),
        "reserve_opportunity_cost_rolling_84m": _interval(rolling_cost),
        "reserve_binds_every_variant": True,
    }


def build_owner_economics(ledger: ledger_api.StaticOptimizerLedgerV2, eonia_raw: bytes, estr_raw: bytes, tax: Mapping[str, Any], deployable: Mapping[str, Any], signed: Mapping[str, Any], acceptance: Mapping[str, Any]) -> dict[str, Any]:
    ledger_api.validate_ledger(ledger)
    context = validate_context(tax, deployable, signed, acceptance)
    months, cash_returns = d2b.build_monthly_cash_returns(eonia_raw, estr_raw)
    origins = [origin for origin in ledger_api.ORIGINS if d2a.FIRST_RETURN_MONTH <= origin[:7] <= d2a.LAST_MONTH]
    _require([origin[:7] for origin in origins] == months, "ledger and reserve period differs")
    first = list(ledger_api.ORIGINS).index(origins[0])
    candidates, ineligible = [], []
    for candidate_index, candidate_id in enumerate(ledger_api.CANDIDATE_IDS):
        start = candidate_index * runtime.CANONICAL_VARIANT_COUNT
        source = ledger.path_records[start:start + runtime.CANONICAL_VARIANT_COUNT]
        if any(path["completed_origin_count"] != len(ledger_api.ORIGINS) for path in source):
            ineligible.append({"candidate_id": candidate_id, "reason": "incomplete_variant_paths"})
            continue
        paths = [{"completed_origin_count": d2a.RETURN_COUNT, "fund_returns": path["fund_returns"][first:first + d2a.RETURN_COUNT]} for path in source]
        candidates.append(analyze_candidate(candidate_id, paths, months, cash_returns, context["deployable_fraction"], context["reserve_fraction"]))
    _require(len(candidates) == 9 and len(ineligible) == 1, "eligible candidate universe differs")
    return {
        "schema_version": "1.0", "status": "research_only_d2c_provisional_tax_reserve_sensitivity",
        "owner_tax_context": {
            "assessment_year": 2026, "valuation_date": "2026-01-01", "provisional_owner_tax_eur": float(RESERVE),
            "tax_valuation_nav_eur": float(TAX_NAV), "signed_mandate_nav_eur": float(MANDATE_NAV), "signed_deployable_capital_eur": float(DEPLOYABLE_CAPITAL),
            **context, "tax_payment_source": "outside_mandate", "tax_deducted_from_candidate_returns": False,
        },
        "period": {"first_return_month": months[0], "last_return_month": months[-1], "month_count": len(months)},
        "rolling_window_count_per_variant": d2a.ROLLING_WINDOW_COUNT,
        "variant_window_count_per_candidate": runtime.CANONICAL_VARIANT_COUNT * d2a.ROLLING_WINDOW_COUNT,
        "reserve_return_reference": "D2B_gross_policy_cash_challenger_not_investable_instrument_return",
        "candidate_results": candidates, "ineligible_candidates": ineligible,
        "limitations": ["provisional_tax_sensitivity_not_tax_advice", "tax_not_deducted_from_returns_or_wealth", "no_actual_return_relief_analysis", "no_vehicle_specific_tax_classification", "fixed_2026_reserve_not_projected_annually", "gross_cash_reference_not_instrument_equivalence", "no_reserve_transition_or_rebalancing_cost", "no_after_tax_candidate_return_ranking_selection_or_frontier_recomputation"],
        "portfolio_authority": "none",
    }


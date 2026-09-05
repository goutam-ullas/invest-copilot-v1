"""Bounded current-state interpretation for the US fiscal-rate-currency complex."""

from __future__ import annotations

import math
from typing import Any, Mapping


AUTHORITY = {key: False for key in ("selection", "allocation", "deployment", "orders", "trades")}
FOCUS_POINTS = ("R08", "R10", "R12", "R14")
SCENARIO_BRIDGE = (
    "productivity_upside",
    "deflationary_credit_contraction",
    "stagflation_positive_stock_bond_correlation",
    "fiscal_dominance_currency_debasement",
    "liquidity_crisis",
)


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _validate_authority(value: Any) -> None:
    if value != AUTHORITY:
        raise ValueError("authority must remain research-only and closed")


def _snapshot(snapshot: Mapping[str, Any], label: str) -> dict[str, Any]:
    required = {"date", "nominal_2y_pct", "nominal_10y_pct", "nominal_30y_pct", "real_10y_pct"}
    if not isinstance(snapshot, Mapping) or set(snapshot) != required:
        raise ValueError(f"{label} snapshot schema differs")
    values = {key: _finite(snapshot[key], f"{label}.{key}") for key in required - {"date"}}
    if not isinstance(snapshot["date"], str) or len(snapshot["date"]) != 10:
        raise ValueError(f"{label}.date differs")
    if not (values["nominal_2y_pct"] < 20 and values["nominal_10y_pct"] < 20 and values["nominal_30y_pct"] < 20):
        raise ValueError(f"{label} nominal yield out of bounds")
    return {"date": snapshot["date"], **values}


def _scenario_rows(d6: Mapping[str, Any]) -> list[dict[str, Any]]:
    authority = d6.get("authority")
    closed_authority = (
        isinstance(authority, Mapping)
        and set(AUTHORITY).issubset(authority)
        and all(value is False for value in authority.values())
    )
    if d6.get("artifact") != "d6_base_scenario_robustness_result" or not closed_authority:
        raise ValueError("D6 source identity or authority differs")
    points = {item.get("point_id"): item for item in d6.get("points", [])}
    if not set(FOCUS_POINTS).issubset(points):
        raise ValueError("D6 focus points missing")
    rows = []
    for point_id in FOCUS_POINTS:
        scenarios = {item.get("scenario_id"): item for item in points[point_id]["scenario_results"]}
        if not set(SCENARIO_BRIDGE).issubset(scenarios):
            raise ValueError("D6 fiscal bridge scenarios missing")
        for scenario_id in SCENARIO_BRIDGE:
            cases = scenarios[scenario_id]["cases"]
            by_case = {item.get("case_id"): item for item in cases}
            if set(by_case) != {"lower", "point", "upper"}:
                raise ValueError("D6 scenario cases differ")
            rows.append({
                "point_id": point_id,
                "scenario_id": scenario_id,
                "lower_return": _finite(by_case["lower"]["portfolio_return"], "lower return"),
                "point_return": _finite(by_case["point"]["portfolio_return"], "point return"),
                "upper_return": _finite(by_case["upper"]["portfolio_return"], "upper return"),
                "interpretation": "EXISTING_ASSUMPTION_CONDITIONED_D6_RESULT_NOT_PROBABILITY_OR_FORECAST",
            })
    return rows


def _term_premium_snapshot(snapshot: Mapping[str, Any], label: str) -> dict[str, Any]:
    required = {"date", "acm_10y_fitted_yield_pct", "acm_10y_term_premium_pct"}
    if not isinstance(snapshot, Mapping) or set(snapshot) != required:
        raise ValueError(f"{label} term-premium snapshot schema differs")
    return {
        "date": snapshot["date"],
        "acm_10y_fitted_yield_pct": _finite(snapshot["acm_10y_fitted_yield_pct"], f"{label}.fitted"),
        "acm_10y_term_premium_pct": _finite(snapshot["acm_10y_term_premium_pct"], f"{label}.term_premium"),
    }


def build_result(inputs: Mapping[str, Any], d6: Mapping[str, Any]) -> dict[str, Any]:
    required = {
        "schema_version", "artifact", "as_of_date", "owner_currency", "treasury_snapshots", "term_premium_snapshots",
        "fiscal_outlook", "policy_intervention_thesis", "interpretation_boundary", "sources", "authority",
    }
    if not isinstance(inputs, Mapping) or set(inputs) != required:
        raise ValueError("input schema differs")
    if inputs["schema_version"] != "1.0" or inputs["artifact"] != "us_fiscal_rate_complex_input_v1":
        raise ValueError("input identity differs")
    if inputs["owner_currency"] != "EUR":
        raise ValueError("owner currency differs")
    _validate_authority(inputs["authority"])
    boundary = inputs["interpretation_boundary"]
    expected_boundary = {
        "acute_crisis_claimed": False,
        "fiscal_sustainability_problem_claimed": True,
        "nominal_minus_real_is_exact_breakeven_claimed": False,
        "term_premium_observed_claimed": False,
    }
    if boundary != expected_boundary:
        raise ValueError("interpretation boundary differs")

    snapshots = inputs["treasury_snapshots"]
    if not isinstance(snapshots, Mapping) or set(snapshots) != {"current", "prior_year"}:
        raise ValueError("snapshot set differs")
    current = _snapshot(snapshots["current"], "current")
    prior = _snapshot(snapshots["prior_year"], "prior_year")
    current_inflation_component = current["nominal_10y_pct"] - current["real_10y_pct"]
    prior_inflation_component = prior["nominal_10y_pct"] - prior["real_10y_pct"]
    changes = {
        "nominal_2y_bps": round((current["nominal_2y_pct"] - prior["nominal_2y_pct"]) * 100, 8),
        "nominal_10y_bps": round((current["nominal_10y_pct"] - prior["nominal_10y_pct"]) * 100, 8),
        "nominal_30y_bps": round((current["nominal_30y_pct"] - prior["nominal_30y_pct"]) * 100, 8),
        "real_10y_bps": round((current["real_10y_pct"] - prior["real_10y_pct"]) * 100, 8),
        "nominal_minus_real_10y_bps": round((current_inflation_component - prior_inflation_component) * 100, 8),
    }
    if abs(changes["real_10y_bps"]) >= abs(changes["nominal_10y_bps"]):
        driver = "RISE_PREDOMINANTLY_IN_REAL_YIELD_COMPONENT_NOT_IN_NOMINAL_MINUS_REAL_COMPONENT"
    else:
        driver = "MIXED_REAL_AND_NOMINAL_MINUS_REAL_COMPONENTS"

    term_premium_snapshots = inputs["term_premium_snapshots"]
    if not isinstance(term_premium_snapshots, Mapping) or set(term_premium_snapshots) != {"current", "prior_year"}:
        raise ValueError("term-premium snapshot set differs")
    current_tp = _term_premium_snapshot(term_premium_snapshots["current"], "current")
    prior_tp = _term_premium_snapshot(term_premium_snapshots["prior_year"], "prior_year")
    fitted_change = (current_tp["acm_10y_fitted_yield_pct"] - prior_tp["acm_10y_fitted_yield_pct"]) * 100
    term_premium_change = (current_tp["acm_10y_term_premium_pct"] - prior_tp["acm_10y_term_premium_pct"]) * 100
    expected_short_rate_change = fitted_change - term_premium_change
    acm_decomposition = {
        "current": current_tp,
        "prior_year": prior_tp,
        "fitted_yield_change_bps": round(fitted_change, 8),
        "term_premium_change_bps": round(term_premium_change, 8),
        "expected_average_short_rate_change_bps": round(expected_short_rate_change, 8),
        "term_premium_share_of_fitted_yield_rise": round(term_premium_change / fitted_change, 8),
        "boundary": "MONTH_END_MODEL_ESTIMATE_THROUGH_2026_07_31_PRE_DATING_AUGUST_BUYBACK_EVENT",
    }

    fiscal = inputs["fiscal_outlook"]
    fiscal_required = {
        "deficit_gdp_2026_pct", "debt_held_by_public_gdp_2026_pct",
        "debt_held_by_public_gdp_2036_pct", "net_interest_2026_usd_trillion",
        "net_interest_2036_usd_trillion",
    }
    if not isinstance(fiscal, Mapping) or set(fiscal) != fiscal_required:
        raise ValueError("fiscal outlook schema differs")
    fiscal_values = {key: _finite(value, key) for key, value in fiscal.items()}
    structural_pressure = (
        fiscal_values["debt_held_by_public_gdp_2036_pct"] > fiscal_values["debt_held_by_public_gdp_2026_pct"]
        and fiscal_values["net_interest_2036_usd_trillion"] > fiscal_values["net_interest_2026_usd_trillion"]
    )
    if not structural_pressure:
        raise ValueError("fiscal structural-pressure claim not supported by supplied values")

    scenario_rows = _scenario_rows(d6)
    point_ranges = {}
    for point_id in FOCUS_POINTS:
        rows = [row for row in scenario_rows if row["point_id"] == point_id]
        point_ranges[point_id] = {
            "minimum_lower_return": min(row["lower_return"] for row in rows),
            "maximum_upper_return": max(row["upper_return"] for row in rows),
            "fiscal_dominance_point_return": next(
                row["point_return"] for row in rows
                if row["scenario_id"] == "fiscal_dominance_currency_debasement"
            ),
            "liquidity_crisis_point_return": next(
                row["point_return"] for row in rows if row["scenario_id"] == "liquidity_crisis"
            ),
        }

    result = {
        "schema_version": "1.0",
        "artifact": "us_fiscal_rate_complex_result_v1",
        "as_of_date": inputs["as_of_date"],
        "status": "STRUCTURAL_FISCAL_PRESSURE_CONFIRMED_ACUTE_TREASURY_CRISIS_NOT_ESTABLISHED",
        "yield_decomposition": {
            "current": {
                **current,
                "nominal_minus_real_10y_pct": round(current_inflation_component, 8),
                "curve_2s10s_bps": round((current["nominal_10y_pct"] - current["nominal_2y_pct"]) * 100, 8),
                "curve_10s30s_bps": round((current["nominal_30y_pct"] - current["nominal_10y_pct"]) * 100, 8),
            },
            "prior_year": {
                **prior,
                "nominal_minus_real_10y_pct": round(prior_inflation_component, 8),
                "curve_2s10s_bps": round((prior["nominal_10y_pct"] - prior["nominal_2y_pct"]) * 100, 8),
                "curve_10s30s_bps": round((prior["nominal_30y_pct"] - prior["nominal_10y_pct"]) * 100, 8),
            },
            "year_over_year_changes": changes,
            "observed_driver": driver,
            "boundary": "REAL_YIELD_INCLUDES_EXPECTED_REAL_SHORT_RATES_AND_REAL_TERM_PREMIUM; THIS PACKAGE_DOES_NOT_SEPARATE_THEM",
        },
        "acm_term_premium_decomposition": acm_decomposition,
        "fiscal_outlook": fiscal_values,
        "druckenmiller_thesis_disposition": {
            "status": "PLAUSIBLE_TESTABLE_MECHANISM_NOT_PORTFOLIO_EVIDENCE",
            "useful_addition": "SEPARATE_LIQUIDITY_SUPPORT_FROM_PRICE_SUPPRESSION_AND_MODEL_POLICY_REACTION_FUNCTION",
            "agreement_with_current_result": "HIGHER_CLEARING_YIELDS_ARE_NOT_BY_THEMSELVES_AN_ACUTE_CRISIS",
            "unresolved_tests": [
                "on_the_run_and_off_the_run_liquidity_before_and_after_buybacks",
                "auction_tails_bid_to_cover_and_investor_allotments",
                "August_post_buyback_term_premium_update",
                "buyback_schedule_size_maturity_and_announcement_response",
            ],
            "automatic_portfolio_action": None,
        },
        "scenario_bridge": scenario_rows,
        "focus_point_summary": point_ranges,
        "research_changes": [
            "add a continuous fiscal-pressure state rather than a binary debt-crisis label",
            "decompose nominal yields into real-yield, inflation-compensation and model-estimated term-premium evidence",
            "add Treasury auction, liquidity and policy-intervention diagnostics before calling an acute crisis",
            "apply the existing D6 fiscal, stagflation, liquidity, deflation and productivity cases to R08-R14",
            "measure US equity concentration and USD exposure at total-portfolio level",
            "test nominal-bond roles by duration and currency hedge rather than deleting the bond sleeve",
        ],
        "current_implication": "WIDEN_FORWARD_RANGES_AND_RAISE_DURATION_CURRENCY_AND_STOCK_BOND_DEPENDENCE_SCRUTINY; DO_NOT_SELECT_OR_REALLOCATE",
        "open_data": [
            "August_post_buyback_model_estimated_term_premium",
            "Treasury_auction_and_secondary_market_liquidity_panel",
            "EURUSD_hedge_cost_and_USD_exposure_by_sleeve",
            "exact_short_intermediate_long_EUR_and_EUR_hedged_sovereign_instrument_set",
        ],
        "content_sanity": {
            "current_yield_min_pct": min(current[key] for key in current if key.endswith("_pct")),
            "current_yield_max_pct": max(current[key] for key in current if key.endswith("_pct")),
            "year_over_year_change_min_bps": min(changes.values()),
            "year_over_year_change_max_bps": max(changes.values()),
            "scenario_rows": len(scenario_rows),
        },
        "sources": dict(inputs["sources"]),
        "authority": dict(AUTHORITY),
    }
    return result

"""Integrate completed base-D6 robustness into the seven-point convergence kit."""

from __future__ import annotations

import copy
from typing import Any, Mapping


POINT_IDS = ("R04", "R06", "R08", "R10", "R12", "R14", "R16")
SCENARIO_IDS = (
    "disinflationary_growth",
    "inflationary_growth",
    "stagflation_positive_stock_bond_correlation",
    "deflationary_credit_contraction",
    "fiscal_dominance_currency_debasement",
    "liquidity_crisis",
    "productivity_upside",
    "prolonged_real_stagnation",
)
CASE_IDS = ("lower", "point", "upper")
AUTHORITY = {
    "selection": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}
V7_KEYS = {
    "adjacent_regret", "artifact", "authority", "composition", "evidence_boundaries",
    "global_adjacent_regret_10y", "global_evidence_boundary", "modern_conditional_resampling",
    "point_order", "points", "remaining_before_owner_decision", "sample_structure",
    "schema_version", "source_bindings", "status", "tax_context",
}
V7_POINT_KEYS = {
    "composition", "deep_history", "exact_six_sleeve_weights", "global_history",
    "loss_biography", "modern", "point_id", "selection_status", "transition_and_instrument",
}
D6_KEYS = {
    "artifact", "assumption_pack_sha256", "authority", "case_order", "contract_sha256",
    "contribution_cell_count", "cross_scenario_aggregation", "frontier_composition_sha256",
    "point_order", "points", "portfolio_row_count", "scenario_order", "schema_version",
    "v7_source_sha256",
}


class V9FrontierDecisionKitError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise V9FrontierDecisionKitError(message)


def _reject_prohibited_keys(value: Any, path: str) -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            normalized = str(key).lower()
            prohibited = (
                normalized in {"recommendation", "ranking", "winner", "selected_point", "selected_candidate", "probability", "probabilities", "tactical_weight", "tactical_weights"}
                or normalized.endswith("_recommendation")
                or normalized.endswith("_ranking")
                or normalized.endswith("_probability")
                or normalized.endswith("_probabilities")
            )
            _require(not prohibited, f"prohibited decision field at {path}.{key}")
            _reject_prohibited_keys(nested, f"{path}.{key}")
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            _reject_prohibited_keys(nested, f"{path}[{index}]")


def compose(base: Mapping[str, Any], d6: Mapping[str, Any]) -> dict[str, Any]:
    _require(set(base) == V7_KEYS, "V7 schema differs")
    _require(base.get("artifact") == "v7_frontier_convergence_kit", "V7 base identity differs")
    _require(tuple(base.get("point_order", ())) == POINT_IDS, "V7 point order differs")
    _require(base.get("authority") == AUTHORITY, "V7 authority differs")
    _require(set(d6) == D6_KEYS, "D6 schema differs")
    _require(d6.get("artifact") == "d6_base_scenario_robustness_result", "D6 identity differs")
    _require(tuple(d6.get("point_order", ())) == POINT_IDS, "D6 point order differs")
    _require(tuple(d6.get("scenario_order", ())) == SCENARIO_IDS, "D6 scenario order differs")
    _require(tuple(d6.get("case_order", ())) == CASE_IDS, "D6 case order differs")
    _require(d6.get("portfolio_row_count") == 168, "D6 row count differs")
    _require(d6.get("contribution_cell_count") == 1008, "D6 contribution count differs")
    _require(d6.get("cross_scenario_aggregation") is None, "D6 aggregation differs")
    _require(set(d6.get("authority", {}).values()) == {False}, "D6 authority differs")

    base_points = base.get("points")
    d6_points = d6.get("points")
    _require(isinstance(base_points, list) and isinstance(d6_points, list), "point payload differs")
    _require(tuple(row.get("point_id") for row in base_points) == POINT_IDS, "V7 point payload differs")
    _require(tuple(row.get("point_id") for row in d6_points) == POINT_IDS, "D6 point payload differs")

    points = []
    for base_point, d6_point in zip(base_points, d6_points, strict=True):
        _reject_prohibited_keys(base_point, f"V7.{base_point.get('point_id', '?')}")
        _require(set(base_point) == V7_POINT_KEYS, f"{base_point['point_id']} V7 point schema differs")
        _require(base_point.get("selection_status") == "DEFERRED", f"{base_point['point_id']} selection differs")
        _require(
            base_point.get("transition_and_instrument", {}).get("status") == "UNAVAILABLE_PENDING_D3",
            f"{base_point['point_id']} D3 status differs",
        )
        _require(set(d6_point) == {"point_id", "weights", "scenario_results"}, f"{base_point['point_id']} D6 point schema differs")
        composition = base_point.get("composition", {})
        try:
            expected_weights = dict(zip(
                composition["sleeve_order"],
                composition["binary64_weights"],
                strict=True,
            ))
        except (KeyError, TypeError, ValueError):
            raise V9FrontierDecisionKitError(
                f"{base_point['point_id']} V7 composition differs"
            ) from None
        _require(expected_weights == d6_point.get("weights"), f"{base_point['point_id']} D6 weights differ")
        scenarios = d6_point.get("scenario_results")
        _require(
            isinstance(scenarios, list)
            and tuple(row.get("scenario_id") for row in scenarios) == SCENARIO_IDS,
            f"{base_point['point_id']} D6 scenarios differ",
        )
        for scenario in scenarios:
            _reject_prohibited_keys(scenario, f"D6.{base_point['point_id']}.{scenario.get('scenario_id', '?')}")
            _require(
                set(scenario) == {"scenario_id", "label", "horizon_months", "return_convention", "interpretation", "cases"},
                f"{base_point['point_id']} D6 scenario schema differs",
            )
            _require(
                tuple(case.get("case_id") for case in scenario.get("cases", ())) == CASE_IDS,
                f"{base_point['point_id']} D6 cases differ",
            )
            _require(
                all(set(case) == {"case_id", "portfolio_return", "sleeve_contributions", "contributions_reconcile"} for case in scenario["cases"]),
                f"{base_point['point_id']} D6 case schema differs",
            )
        points.append({**copy.deepcopy(base_point), "scenario_robustness": copy.deepcopy(scenarios)})

    result = copy.deepcopy(dict(base))
    result.update({
        "schema_version": "3.0",
        "artifact": "v9_frontier_convergence_kit",
        "status": "PROVISIONAL_PENDING_D3_D7_AND_OWNER_DECISION",
        "points": points,
        "scenario_evidence_boundary": {
            "use": "ASSUMPTION_CONDITIONED_ROBUSTNESS_ONLY",
            "horizon": "12_MONTH_EUR_EQUIVALENT_NOMINAL_TOTAL_RETURN",
            "cases": "THREE_COMPLETE_JOINT_VECTORS_PER_NARRATIVE_NO_MARGINAL_RECOMBINATION",
            "probabilities": None,
            "cross_scenario_aggregation": None,
            "forecast_skill_claimed": False,
            "tactical_weight_authority": False,
            "prolonged_stagnation_scope": "FIRST_YEAR_EFFECT_ONLY_D4_GOVERNS_LONG_RUN_REAL_ENDURANCE",
        },
        "convention_tax_disposition": {
            "modern_country_local_and_global_panels_remain_separate": True,
            "common_cash_hurdle_formula_reconciled": True,
            "provisional_owner_tax_reported_separately": True,
            "common_tax_assumption_may_rank_points": False,
            "vehicle_specific_tax": "UNAVAILABLE_PENDING_IMPLEMENTATION_EVIDENCE",
        },
        "optional_successor_sleeves": {
            "status": "UNAVAILABLE_ZERO_WEIGHT_UNTIL_SEPARATELY_ADMITTED",
            "blocks_base_owner_decision": False,
        },
        "remaining_before_owner_decision": [
            "D3 exact-instrument admission, prospective execution evidence, and same-snapshot transition economics for all seven points",
            "complete the base-policy D7 owner package with the reviewed D6 robustness panel",
            "apply the precommitted owner decision procedure",
        ],
        "authority": dict(AUTHORITY),
    })
    return result


__all__ = ("V9FrontierDecisionKitError", "compose")

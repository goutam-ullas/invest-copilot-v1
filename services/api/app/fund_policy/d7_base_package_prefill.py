"""Pure public-evidence prefill for the unselected D7 base owner package."""

from __future__ import annotations

import copy
from typing import Any, Mapping

from app.fund_policy import strategic_measurement_d7 as d7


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
AUTHORITY = {
    "selection": False,
    "ranking": False,
    "allocation": False,
    "deployment": False,
    "orders": False,
    "trades": False,
}
V9_AUTHORITY_KEYS = frozenset(("allocation", "deployment", "orders", "selection", "trades"))
D7_RECEIPT_AUTHORITY_KEYS = frozenset(
    (
        "allocation",
        "automatic_portfolio_use",
        "deployment",
        "metric_admission",
        "orders",
        "ranking",
        "selection",
        "trades",
    )
)
V9_REMAINING_DEPENDENCIES = (
    "D3 exact-instrument admission, prospective execution evidence, and same-snapshot transition economics for all seven points",
    "complete the base-policy D7 owner package with the reviewed D6 robustness panel",
    "apply the precommitted owner decision procedure",
)


class D7BasePackagePrefillError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise D7BasePackagePrefillError(message)


def _require_exact_false_authority(record: Any, expected_keys: frozenset[str], label: str) -> None:
    _require(isinstance(record, Mapping), f"{label} authority is not a mapping")
    actual_keys = set(record)
    _require(actual_keys == expected_keys, f"{label} authority key set differs")
    _require(all(record[key] is False for key in expected_keys), f"{label} authority value differs")


def _validate_v9(v9: Mapping[str, Any]) -> None:
    _require(v9.get("artifact") == "v9_frontier_convergence_kit", "V9 identity differs")
    _require(v9.get("schema_version") == "3.0", "V9 schema version differs")
    _require(v9.get("status") == "PROVISIONAL_PENDING_D3_D7_AND_OWNER_DECISION", "V9 status differs")
    _require(v9.get("point_order") == list(POINT_IDS), "V9 point order differs")
    _require_exact_false_authority(v9.get("authority"), V9_AUTHORITY_KEYS, "V9")
    _require(v9.get("remaining_before_owner_decision") == list(V9_REMAINING_DEPENDENCIES), "V9 remaining dependencies differ")
    _require(v9.get("scenario_evidence_boundary", {}).get("probabilities") is None, "V9 scenario probabilities differ")
    _require(v9.get("scenario_evidence_boundary", {}).get("cross_scenario_aggregation") is None, "V9 scenario aggregation differs")
    _require(v9.get("scenario_evidence_boundary", {}).get("tactical_weight_authority") is False, "V9 tactical authority differs")
    _require(v9.get("optional_successor_sleeves") == {
        "blocks_base_owner_decision": False,
        "status": "UNAVAILABLE_ZERO_WEIGHT_UNTIL_SEPARATELY_ADMITTED",
    }, "V9 optional-sleeve disposition differs")

    points = v9.get("points")
    _require(isinstance(points, list) and [point.get("point_id") for point in points] == list(POINT_IDS), "V9 points differ")
    outcome_count = 0
    contribution_count = 0
    for point in points:
        _require(point.get("selection_status") == "DEFERRED", f"{point.get('point_id')} selection differs")
        _require(
            point.get("transition_and_instrument", {}).get("status") == "UNAVAILABLE_PENDING_D3",
            f"{point.get('point_id')} D3 status differs",
        )
        scenarios = point.get("scenario_robustness")
        _require(
            isinstance(scenarios, list) and [row.get("scenario_id") for row in scenarios] == list(SCENARIO_IDS),
            f"{point.get('point_id')} scenario set differs",
        )
        for scenario in scenarios:
            cases = scenario.get("cases")
            _require(isinstance(cases, list) and [case.get("case_id") for case in cases] == ["lower", "point", "upper"], "V9 scenario cases differ")
            for case in cases:
                contributions = case.get("sleeve_contributions")
                _require(isinstance(contributions, Mapping) and len(contributions) == 6, "V9 sleeve contributions differ")
                _require(case.get("contributions_reconcile") is True, "V9 contribution reconciliation differs")
                outcome_count += 1
                contribution_count += len(contributions)
    _require(outcome_count == 168 and contribution_count == 1008, "V9 D6 evidence counts differ")


def _validate_source_receipt(receipt: Mapping[str, Any]) -> None:
    _require(receipt.get("artifact") == "d7_benchmark_source_package_public_receipt", "D7 source receipt identity differs")
    _require(receipt.get("status") == "SOURCE_PACKAGE_CONSTRUCTED_NOT_METRIC_ADMISSION", "D7 source receipt status differs")
    _require(receipt.get("owner_profile_id") == "pilot_project_owner_personal_fund", "D7 source owner differs")
    _require_exact_false_authority(receipt.get("authority"), D7_RECEIPT_AUTHORITY_KEYS, "D7 source")
    sources = receipt.get("sources")
    _require(isinstance(sources, list) and len(sources) == 5, "D7 source inventory differs")
    _require(all(type(source.get("observation_count")) is int and source["observation_count"] > 0 for source in sources), "D7 source counts differ")


def _validate_gross_receipt(receipt: Mapping[str, Any]) -> None:
    _require(receipt.get("artifact") == "d7_gross_benchmark_panel_public_receipt", "D7 gross receipt identity differs")
    _require(receipt.get("status") == "GROSS_PANEL_CONSTRUCTED_AFTER_COST_ADMISSION_BLOCKED_ON_D3", "D7 gross receipt status differs")
    _require(receipt.get("owner_profile_id") == "pilot_project_owner_personal_fund", "D7 gross owner differs")
    _require_exact_false_authority(receipt.get("authority"), D7_RECEIPT_AUTHORITY_KEYS, "D7 gross")
    _require(set(receipt.get("series", {})) == {
        "EUR_synthetic_cash_gross",
        "L1_world_equity_gross_eur",
        "L2_balanced_60_40_gross_eur_monthly_rebalanced",
        "SPY_investable_sp500_proxy_gross_eur",
    }, "D7 gross series set differs")
    _require(all(type(series.get("observation_count")) is int and series["observation_count"] > 0 for series in receipt["series"].values()), "D7 gross series counts differ")


def _measurement_prefill() -> dict[str, Any]:
    layers = {
        "L0": d7.unavailable_metric(d7.LAYER_SPECS["L0"].metric_id, ["private_values_not_authorized"]),
        "L1": d7.unavailable_metric(
            d7.LAYER_SPECS["L1"].metric_id,
            ["instrument_not_admitted", "total_return_series_not_admitted", "d3_cost_evidence_incomplete"],
        ),
        "L2": d7.unavailable_metric(
            d7.LAYER_SPECS["L2"].metric_id,
            ["instrument_not_admitted", "total_return_series_not_admitted", "d3_cost_evidence_incomplete"],
        ),
        "L3": d7.unavailable_metric(d7.LAYER_SPECS["L3"].metric_id, ["d3_cost_evidence_incomplete"]),
        "L4": d7.unavailable_metric(d7.LAYER_SPECS["L4"].metric_id, ["policy_not_selected"]),
        "decision": d7.unavailable_metric(
            d7.LAYER_SPECS["decision"].metric_id,
            ["policy_not_selected", "decision_not_taken", "decision_interval_incomplete", "admissible_alternative_set_unfrozen"],
        ),
    }
    context = d7.unavailable_metric(
        d7.CONTEXT_SPEC.metric_id,
        ["total_return_series_not_admitted", "d3_cost_evidence_incomplete", "policy_not_selected"],
    )
    owner_sensitivities = {
        metric_id: d7.unavailable_metric(metric_id, ["measurement_value_not_supplied"])
        for metric_id in d7.OWNER_SENSITIVITY_ORDER
    }
    return d7.build_scoreboard(
        "D7_BASE_POLICY_UNSELECTED",
        "2026-08",
        layers,
        context,
        owner_sensitivities,
    )


def _unavailable_field(*reasons: str) -> dict[str, Any]:
    return {"status": "unavailable", "unavailable_reasons": list(reasons)}


def compose(
    v9: Mapping[str, Any],
    source_receipt: Mapping[str, Any],
    gross_receipt: Mapping[str, Any],
) -> dict[str, Any]:
    """Prefill the public base package without admitting or calculating a metric."""

    _validate_v9(v9)
    _validate_source_receipt(source_receipt)
    _validate_gross_receipt(gross_receipt)

    points = copy.deepcopy(v9["points"])
    return {
        "schema_version": "1.0",
        "artifact": "d7_base_owner_package_prefill",
        "as_of_date": "2026-08-18",
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "status": "PUBLIC_EVIDENCE_PREFILLED_PENDING_D3_POLICY_SELECTION_AND_FINAL_D7",
        "authority": dict(AUTHORITY),
        "base_frontier": {
            "source_artifact": v9["artifact"],
            "point_order": list(POINT_IDS),
            "points": points,
            "composition": copy.deepcopy(v9["composition"]),
            "sample_structure": copy.deepcopy(v9["sample_structure"]),
            "modern_conditional_resampling": copy.deepcopy(v9["modern_conditional_resampling"]),
            "adjacent_regret": copy.deepcopy(v9["adjacent_regret"]),
            "global_adjacent_regret_10y": copy.deepcopy(v9["global_adjacent_regret_10y"]),
            "evidence_boundaries": copy.deepcopy(v9["evidence_boundaries"]),
            "global_evidence_boundary": copy.deepcopy(v9["global_evidence_boundary"]),
            "scenario_evidence_boundary": copy.deepcopy(v9["scenario_evidence_boundary"]),
        },
        "prefill_counts": {
            "frontier_points": 7,
            "d6_portfolio_outcomes": 168,
            "d6_sleeve_contributions": 1008,
            "d3_available_point_records": 0,
            "selected_points": 0,
            "official_d7_available_metrics": 0,
        },
        "benchmark_source_readiness": {
            "status": "GROSS_RESEARCH_PANEL_AVAILABLE_OFFICIAL_AFTER_COST_METRICS_UNAVAILABLE",
            "source_inventory": copy.deepcopy(source_receipt["sources"]),
            "gross_series": copy.deepcopy(gross_receipt["series"]),
            "limitations": copy.deepcopy(gross_receipt["limitations"]),
            "metric_admission": False,
            "d3_costs_applied": False,
        },
        "data_access_and_provenance": {
            "private_storage_or_files_queried_by_prefill": False,
            "private_origin_owner_values_propagated_from_v9": True,
            "propagated_v9_fields": [
                "tax_context",
                "convention_tax_disposition",
            ],
            "interpretation": (
                "No private store or file was queried by this prefill. The two named owner-context "
                "fields were copied from the already-published, hash-bound V9 artifact."
            ),
        },
        "measurement_prefill": _measurement_prefill(),
        "owner_economics_context": {
            "status": "ADMITTED_RESEARCH_CONTEXT_NOT_D7_SCOREBOARD_METRIC",
            "tax_context": copy.deepcopy(v9["tax_context"]),
            "convention_tax_disposition": copy.deepcopy(v9["convention_tax_disposition"]),
        },
        "optional_successor_sleeves": copy.deepcopy(v9["optional_successor_sleeves"]),
        "selected_policy_dependent_fields": {
            "selected_point_id": _unavailable_field("policy_not_selected"),
            "selected_policy_weights": _unavailable_field("policy_not_selected"),
            "policy_band_and_rebalance_rule": _unavailable_field("policy_not_selected"),
            "volatility_matched_context": _unavailable_field("policy_not_selected", "d3_cost_evidence_incomplete"),
            "same_snapshot_transition_plan": _unavailable_field("policy_not_selected", "d3_cost_evidence_incomplete"),
            "allocation_regret": _unavailable_field(
                "decision_not_taken", "decision_interval_incomplete", "admissible_alternative_set_unfrozen"
            ),
        },
        "remaining_dependencies": list(V9_REMAINING_DEPENDENCIES),
        "decision_state": {
            "all_frontier_points_retained": True,
            "ranking_performed": False,
            "risk_point_selected": False,
            "missing_values_imputed": False,
        },
    }


__all__ = (
    "AUTHORITY",
    "D7_RECEIPT_AUTHORITY_KEYS",
    "D7BasePackagePrefillError",
    "POINT_IDS",
    "SCENARIO_IDS",
    "V9_REMAINING_DEPENDENCIES",
    "V9_AUTHORITY_KEYS",
    "compose",
)

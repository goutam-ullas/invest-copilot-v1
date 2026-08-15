"""Compose the reviewed modern and deep-history V6 evidence without re-estimation."""

from __future__ import annotations

from typing import Any, Mapping

from app.fund_policy import v6_modern_seven_point as modern


POINT_IDS = modern.POINT_IDS
PAIR_IDS = tuple(f"{low}__{high}" for low, high in zip(POINT_IDS, POINT_IDS[1:]))
SLEEVE_ORDER = ("global_equity", "nominal_bonds", "inflation_linked_bonds", "gold", "broad_commodities", "cash")
RATIONAL_WEIGHT_STRINGS = {
    "R04": ("2/13", "12/65", "6/65", "4/65", "2/65", "31/65"),
    "R06": ("3/13", "18/65", "9/65", "6/65", "3/65", "14/65"),
    "R08": ("23/60", "7/30", "7/60", "1/10", "1/20", "7/60"),
    "R10": ("119/220", "39/220", "17/220", "17/220", "1/20", "17/220"),
    "R12": ("27/40", "17/120", "1/24", "1/20", "1/24", "1/20"),
    "R14": ("31/40", "13/120", "1/120", "1/20", "1/120", "1/20"),
    "R16": ("13/15", "1/15", "0/1", "1/30", "0/1", "1/30"),
}
DEEP_METRICS = (
    "INFLATION_PLUS_3_CLEARANCE",
    "BILL_RATE_PROXY_PLUS_2_5_CLEARANCE",
    "REAL_DRAWDOWN_LE_10",
    "REAL_DRAWDOWN_LE_20",
    "REAL_DRAWDOWN_LE_30",
    "REAL_DRAWDOWN_LE_40",
)


class V6FrontierDecisionKitError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise V6FrontierDecisionKitError(message)


def _point_map(rows: Any, name: str) -> dict[str, Mapping[str, Any]]:
    _require(isinstance(rows, list), f"{name} rows differ")
    result = {row.get("point_id"): row for row in rows if isinstance(row, Mapping)}
    _require(tuple(result) == POINT_IDS, f"{name} point order differs")
    return result


def _rate(source: Mapping[str, Any], horizon: str, point: str, metric: str) -> dict[str, Any]:
    row = source["base_rates"][horizon][point][metric]
    contributors = row["all_contributors"]
    return {
        "equal_country_rate": contributors["equal_country_rate"],
        "pooled_window_rate": contributors["pooled_window_rate"],
        "window_count": contributors["window_count"],
        "bootstrap_interval": row["bootstrap"]["interval"],
    }


def _pct(value: float) -> str:
    return f"{100.0 * value:.1f}%"


def _loss_biography(point: str, modern_risk: Mapping[str, Any], modern_owner: Mapping[str, Any], deep: Mapping[str, Any]) -> str:
    observed = modern_risk["observed_metric_distributions"]
    shocks = [
        row["worst_historical_target_signed_return"]["distribution"]["median"]
        for row in modern_risk["fixed_signed_shocks"].values()
    ]
    full = deep["full_history"][point]
    stagflation = deep["episodes"][point]["STAGFLATION_1973_74"]["cumulative_real_return"]["median"]
    gfc = deep["episodes"][point]["GFC_2008_09"]["cumulative_real_return"]["median"]
    seven = _rate(deep, "7", point, "INFLATION_PLUS_3_CLEARANCE")
    ten = _rate(deep, "10", point, "INFLATION_PLUS_3_CLEARANCE")
    return (
        f"In the 2012-2026 modern proxy, {point} realized {_pct(observed['annualized_volatility']['median'])} volatility "
        f"and a {_pct(-observed['maximum_drawdown_magnitude']['median'])} maximum drawdown; its worst frozen linear shock was {_pct(min(shocks))}. "
        f"In generic century proxies, its median cumulative real return over the episode was {_pct(stagflation)} in 1973-74 and {_pct(gfc)} in 2008-09. "
        f"Across full country histories, median deepest real drawdown was {_pct(full['deepest_real_drawdown']['median'])}, "
        f"the worst was {_pct(full['deepest_real_drawdown']['minimum'])}, and median longest time underwater including censored episodes was "
        f"{full['longest_including_censored_years']['median']:.1f} years. It cleared inflation plus 3% in "
        f"{_pct(seven['equal_country_rate'])} of seven-year and {_pct(ten['equal_country_rate'])} of ten-year equal-country windows."
    )


def _modern_point(risk: Mapping[str, Any], owner: Mapping[str, Any]) -> dict[str, Any]:
    observed = risk["observed_metric_distributions"]
    return {
        "sample": "2012-09_to_2026-07_seven_unique_paths",
        "nominal_return": observed["pre_tax_nominal_geometric_return"],
        "annualized_volatility": observed["annualized_volatility"],
        "maximum_drawdown_magnitude": observed["maximum_drawdown_magnitude"],
        "expected_shortfall_5pct": observed["expected_shortfall_5pct"],
        "longest_recovery_months": observed["longest_recovery_months"],
        "annualized_turnover": observed["annualized_turnover"],
        "annualized_trading_cost": observed["annualized_trading_cost"],
        "conditional_bootstrap_envelope": risk["conditional_bootstrap"]["labelled_block_length_envelope"],
        "fixed_signed_shocks": {
            scenario: values["worst_historical_target_signed_return"]
            for scenario, values in risk["fixed_signed_shocks"].items()
        },
        "historical_windows": risk["historical_windows"],
        "eur_real_return": owner["release_treatments"]["revised"]["annualized_real_return"],
        "inflation_plus_3_clearance": owner["release_treatments"]["revised"]["inflation_plus_3_clearance"],
        "cash_plus_2_5_additive_clearance": {
            "rolling_84m": owner["cash_plus_2_5_additive_percentage_points"]["rolling_84m_clearance"],
            "rolling_120m": owner["cash_plus_2_5_additive_percentage_points"]["rolling_120m_clearance"],
        },
        "maintained_weight_reserve_opportunity_cost": owner["maintained_weight_reserve_opportunity_cost"],
    }


def _deep_point(source: Mapping[str, Any], point: str) -> dict[str, Any]:
    positive = source["correlation_state"]["10"]["POSITIVE_CORRELATION"]["points"][point]
    non_positive = source["correlation_state"]["10"]["NON_POSITIVE_CORRELATION"]["points"][point]
    return {
        "sample": "JST_generic_three_asset_non_PIT_discovery_stress",
        "base_rates": {
            horizon: {metric: _rate(source, horizon, point, metric) for metric in DEEP_METRICS}
            for horizon in ("7", "10")
        },
        "full_history": source["full_history"][point],
        "episodes": source["episodes"][point],
        "ten_year_correlation_cuts": {
            "positive": positive,
            "non_positive": non_positive,
        },
    }


def _pairwise(modern_owner: Mapping[str, Any], deep: Mapping[str, Any]) -> list[dict[str, Any]]:
    modern_pairs = {row["pair_id"]: row for row in modern_owner["adjacent_regret_120m"]}
    _require(tuple(modern_pairs) == PAIR_IDS, "modern pair order differs")
    _require(tuple(deep["adjacent_regret_10y"]) == PAIR_IDS, "deep pair order differs")
    output = []
    for pair in PAIR_IDS:
        recent = modern_pairs[pair]["release_treatments"]["revised"]
        century = deep["adjacent_regret_10y"][pair]["ALL"]
        output.append({
            "pair_id": pair,
            "modern_nine_start_dates": {
                "median_wealth_difference_per_100": recent["wealth_difference_per_100"]["across_variant_statistics"]["median"]["median"],
                "worst_wealth_difference_per_100": recent["global_worst_wealth_observation"]["wealth_difference_per_100"],
                "higher_risk_underperformance_rate": recent["underperformance"]["descriptive_total_share"],
                "median_break_even_annual_premium": recent["break_even_annual_premium"]["across_variant_statistics"]["median"]["median"],
                "sample_structure": {
                    "unique_economic_paths": 1,
                    "overlapping_start_dates": modern_pairs[pair]["historical_start_date_count"],
                    "maximum_non_overlapping_complete_windows": 1,
                    "variant_count": recent["wealth_difference_per_100"]["variant_count"],
                    "raw_variant_windows": recent["wealth_difference_per_100"]["variant_count"] * recent["wealth_difference_per_100"]["observations_per_variant"],
                },
                "inference_authorized": False,
            },
            "deep_history_1930_windows": {
                "median_wealth_difference_per_100": century["wealth_difference_per_100"]["median"],
                "worst_wealth_difference_per_100": century["wealth_difference_per_100"]["minimum"],
                "higher_risk_underperformance_rate": century["underperformance_rate"],
                "median_break_even_annual_premium": century["break_even_annualized_premium"]["median"],
                "when_higher_risk_was_wrong": century["underperformance_profile"],
                "inference_authorized": False,
            },
        })
    return output


def _pending_d3(d3b: Mapping[str, Any], d3c: Mapping[str, Any]) -> dict[str, Any]:
    _require(d3b.get("artifact") == "strategic_d3b_aggregate_readiness", "D3B identity differs")
    _require(d3c.get("artifact") == "strategic_d3c_owner_transition_readiness", "D3C identity differs")
    _require(d3b.get("owner_profile_id") == d3c.get("owner_profile_id"), "D3 owner differs")
    pending = (
        d3b.get("slots_satisfying_gate", 0) < d3b.get("enabled_slots", 0)
        or d3b.get("controls", {}).get("instrument_admission_granted") is not True
        or d3c.get("gates", {}).get("owner_specific_transition_calculation") != "completed"
    )
    _require(pending, "D3 is no longer pending; construct a successor kit")
    return {
        "status": "UNAVAILABLE_PENDING_D3",
        "evidence_as_of": {"d3b": d3b.get("as_of_date"), "d3c": d3c.get("as_of_date")},
        "eligible_observations": d3b.get("eligible_observations"),
        "slots_satisfying_gate": d3b.get("slots_satisfying_gate"),
        "enabled_slots": d3b.get("enabled_slots"),
        "instrument_admission": d3c["gates"]["instrument_admission"],
        "owner_specific_transition_calculation": d3c["gates"]["owner_specific_transition_calculation"],
        "turnover": None,
        "execution_cost": None,
        "funding_shortfall": None,
    }


def compose(
    d1_result: Mapping[str, Any],
    d2_result: Mapping[str, Any],
    deep_result: Mapping[str, Any],
    d3b_readiness: Mapping[str, Any],
    d3c_readiness: Mapping[str, Any],
) -> dict[str, Any]:
    _require(d1_result.get("status") == "research_only_d1_v6_modern_risk", "D1 identity differs")
    _require(d2_result.get("artifact") == "d2_v6_modern_seven_point_owner_economics", "D2 identity differs")
    _require(deep_result.get("artifact") == "d4_v6_seven_point_deep_history_aggregate", "D4 identity differs")
    risks = _point_map(d1_result.get("point_results"), "D1")
    owners = _point_map(d2_result.get("point_results"), "D2")
    _require(tuple(deep_result["full_history"]) == POINT_IDS, "D4 point order differs")
    d3_status = _pending_d3(d3b_readiness, d3c_readiness)
    points = []
    for point in POINT_IDS:
        _require(risks[point].get("status") == "AVAILABLE_COMPLETE_135_VARIANTS", f"{point} D1 unavailable")
        _require(owners[point].get("status") == "AVAILABLE", f"{point} D2 unavailable")
        points.append({
            "point_id": point,
            "composition": {
                "sleeve_order": list(SLEEVE_ORDER),
                "exact_fraction_weights": list(RATIONAL_WEIGHT_STRINGS[point]),
                "binary64_weights": list(modern.POINT_WEIGHTS[point]),
            },
            "exact_six_sleeve_weights": list(modern.POINT_WEIGHTS[point]),
            "modern": _modern_point(risks[point], owners[point]),
            "deep_history": _deep_point(deep_result, point),
            "transition_and_instrument": dict(d3_status),
            "loss_biography": _loss_biography(point, risks[point], owners[point], deep_result),
            "selection_status": "DEFERRED",
        })
    return {
        "schema_version": "1.0",
        "artifact": "v6_frontier_convergence_kit",
        "status": "PROVISIONAL_PENDING_D3_D5_AND_OWNER_DECISION",
        "authority": {"selection": False, "allocation": False, "deployment": False, "orders": False, "trades": False},
        "point_order": list(POINT_IDS),
        "points": points,
        "adjacent_regret": _pairwise(d2_result, deep_result),
        "tax_context": d2_result["owner_tax_context"],
        "composition": {
            "sleeve_order": list(SLEEVE_ORDER),
            "weight_representation": "exact rational declarations plus reviewed binary64 conversion",
        },
        "sample_structure": {
            "modern": {
                "shared_market_history_count": 1,
                "point_specific_portfolio_path_count": 7,
                "historical_identifier_count_per_point": d1_result["method"]["variant_count_per_point"],
                "distinct_path_count_per_point": 1,
                "d1_common_month_count": 167,
                "d2_common_month_count": 128,
                "rolling_7y_starts": 45,
                "rolling_10y_starts": 9,
                "rolling_7y_raw_variant_windows": 6075,
                "rolling_10y_raw_variant_windows": 1215,
                "maximum_non_overlapping_complete_7y_windows": 1,
                "maximum_non_overlapping_complete_10y_windows": 1,
                "independence_claimed": False,
            },
            "deep_history": {
                "source_country_count": deep_result["coverage"]["source_country_count"],
                "analytical_country_clusters": deep_result["coverage"]["analytical_country_count"],
                "eligible_country_years": deep_result["coverage"]["eligible_country_years"],
                "rolling_7y_country_windows": deep_result["base_rates"]["7"]["R04"]["INFLATION_PLUS_3_CLEARANCE"]["all_contributors"]["window_count"],
                "rolling_10y_country_windows": deep_result["base_rates"]["10"]["R04"]["INFLATION_PLUS_3_CLEARANCE"]["all_contributors"]["window_count"],
                "overlapping_windows_are_independent": False,
            },
        },
        "modern_conditional_resampling": {
            "label": "conditional historical resampling envelopes; not confidence intervals, forecasts, or probabilities",
            "block_lengths_months": d1_result["method"]["block_lengths_months"],
            "replications_per_block_length": d1_result["method"]["replications_per_block_length"],
            "bootstrap_quantiles": d1_result["method"]["bootstrap_quantiles"],
            "shared_calendar_month_count": 167,
            "independence_claimed": False,
        },
        "evidence_boundaries": {
            "modern": "one unique recent economic path per point; 135 identifiers are exact duplicates in the analysis window",
            "deep_history": "generic three-asset country proxies; non-PIT discovery/stress evidence, not actual instruments or forecasts",
            "deep_proxy_collapse": "inflation-linked bonds map to nominal sovereign bonds; gold, broad commodities, and cash map to bills",
            "cash_conventions": "modern additive D2B and deep multiplicative bill conventions remain separate",
            "decision": "no utility function, dominance claim, or risk point is inferred",
        },
        "remaining_before_owner_decision": [
            "D3 instrument admission and same-snapshot transition economics for all seven points",
            "D5 successor-sleeve frontier-shift evidence where candidates become eligible",
            "final provisional-tax and convention reconciliation",
            "apply the precommitted owner decision procedure",
        ],
    }


__all__ = ("PAIR_IDS", "POINT_IDS", "RATIONAL_WEIGHT_STRINGS", "SLEEVE_ORDER", "V6FrontierDecisionKitError", "compose")

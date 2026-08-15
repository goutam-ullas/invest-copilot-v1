"""Add reviewed D4G global-diversification evidence to the V6 frontier kit."""

from __future__ import annotations

from typing import Any, Mapping

from app.fund_policy import v6_frontier_decision_kit as v6


class V7FrontierDecisionKitError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise V7FrontierDecisionKitError(message)


def _sensitivity_envelope(d4g: Mapping[str, Any], panel: str, point: str) -> dict[str, list[float]]:
    specs = d4g["weighting_sensitivities"][panel]
    rows = [specs["common_country_balanced"], specs["usa_50pct"], *specs["leave_one_out"].values()]
    fields = {
        "annualized_real_return": [row["points"][point]["annualized_real_return"] for row in rows],
        "maximum_real_drawdown": [row["points"][point]["maximum_real_drawdown"] for row in rows],
        "inflation_plus_3_rate_7y": [row["windows"]["7"]["points"][point]["INFLATION_PLUS_3_CLEARANCE"]["rate"] for row in rows],
        "inflation_plus_3_rate_10y": [row["windows"]["10"]["points"][point]["INFLATION_PLUS_3_CLEARANCE"]["rate"] for row in rows],
    }
    return {name: [min(values), max(values)] for name, values in fields.items()}


def _global_point(d4g: Mapping[str, Any], point: str) -> dict[str, Any]:
    panels = {}
    for panel_name, panel in d4g["panels"].items():
        panels[panel_name] = {
            "span": [panel["first_year"], panel["last_year"]],
            "year_count": panel["year_count"],
            "adverse_assignment_count": panel["adverse_assignment_count"],
            "window_sample_structure": {
                horizon: {
                    "overlapping_window_count": panel["windows"][horizon]["overlapping_window_count"],
                    "maximum_nonoverlapping_complete_windows": panel["year_count"] // int(horizon),
                    "independence_claimed": False,
                }
                for horizon in ("7", "10")
            },
            "full_period": panel["points"][point],
            "rolling_7y": panel["windows"]["7"]["points"][point],
            "rolling_10y": panel["windows"]["10"]["points"][point],
            "episodes": {name: None if values is None else values[point] for name, values in panel["episodes"].items()},
        }
    return {
        "currency_convention": d4g["currency_convention"],
        "panels": panels,
        "weighting_sensitivity_envelopes": {
            panel: _sensitivity_envelope(d4g, panel, point)
            for panel in ("AVAILABILITY_CONDITIONED", "CLEAN_LAGGED")
        },
        "limitations": d4g["limitations"],
    }


def compose(base: Mapping[str, Any], d4g: Mapping[str, Any]) -> dict[str, Any]:
    _require(base.get("artifact") == "v6_frontier_convergence_kit", "V6 base identity differs")
    _require(d4g.get("artifact") == "d4g_stage1_netherlands_investor_global_composite", "D4G identity differs")
    _require(d4g.get("status") == "RESEARCH_COMPLETE_NO_SELECTION", "D4G is incomplete")
    _require(not any(d4g.get("authority", {}).values()), "D4G authority differs")
    _require(tuple(row["point_id"] for row in base["points"]) == v6.POINT_IDS, "base point order differs")
    _require(tuple(d4g["proxy_weights"]) == v6.POINT_IDS, "D4G point order differs")
    result = dict(base)
    result["schema_version"] = "2.0"
    result["artifact"] = "v7_frontier_convergence_kit"
    result["status"] = "PROVISIONAL_PENDING_D3_D5_TAX_AND_OWNER_DECISION"
    result["points"] = [
        {**row, "global_history": _global_point(d4g, row["point_id"])}
        for row in base["points"]
    ]
    result["global_adjacent_regret_10y"] = {
        panel: d4g["panels"][panel]["adjacent_regret_10y"]
        for panel in d4g["panels"]
    }
    result["global_evidence_boundary"] = {
        "availability_conditioned": "1880-2020 contemporaneous membership; diversification diagnostic, not investable",
        "lagged_adverse": "1881-2020 lagged membership with 11 preregistered -100% missing-asset assignments",
        "clean_lagged": "1947-2017 bounded lagged-investable proxy with complete observed returns",
        "currency": "Netherlands-base unhedged; xrusd meaning anchor-supported, not retained-dictionary-proven",
        "relationship_to_country_local_D4": "complementary global-diversification evidence; country-disaster panel remains separate",
    }
    result["remaining_before_owner_decision"] = [
        "D3 instrument admission and same-snapshot transition economics for all seven points",
        "D5 successor-sleeve frontier-shift evidence where candidates become eligible",
        "final provisional-tax and return-convention reconciliation",
        "apply the precommitted owner decision procedure",
    ]
    return result


__all__ = ("V7FrontierDecisionKitError", "compose")

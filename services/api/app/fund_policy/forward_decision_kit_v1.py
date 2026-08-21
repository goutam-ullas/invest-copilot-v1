"""Pure assembly and validation for the F8.7 decision-facing point rows."""

from __future__ import annotations

import math
from typing import Mapping, Sequence

from app.fund_policy.forward_regime_foundation_v1 import FRONTIER_POINTS, SLEEVES


def _finite(value: float, name: str) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def assemble_point_row(
    point: Mapping[str, object],
    simulation_results: Mapping[str, Mapping[str, object]],
    scenarios: Sequence[Mapping[str, object]],
    cost_preview: Mapping[str, object],
) -> dict[str, object]:
    point_id = point.get("point_id")
    if point_id not in FRONTIER_POINTS:
        raise ValueError("frontier point differs")
    composition = point["composition"]
    if tuple(composition["sleeve_order"]) != SLEEVES:
        raise ValueError("sleeve order differs")
    weights = [_finite(value, "weight") for value in composition["binary64_weights"]]
    if not math.isclose(math.fsum(weights), 1.0, rel_tol=0, abs_tol=1e-12):
        raise ValueError("weights do not sum to one")
    if set(simulation_results) != {"pessimistic", "central", "optimistic"}:
        raise ValueError("structural cases differ")

    scenario_points = {}
    for scenario in scenarios:
        cases = {case["case_id"]: case for case in scenario["cases"]}
        if set(cases) != {"lower", "point", "upper"}:
            raise ValueError("scenario cases differ")
        scenario_points[scenario["scenario_id"]] = {
            "lower": _finite(cases["lower"]["portfolio_return"], "scenario return"),
            "point": _finite(cases["point"]["portfolio_return"], "scenario return"),
            "upper": _finite(cases["upper"]["portfolio_return"], "scenario return"),
        }

    global_panel = point["global_history"]["panels"]["CLEAN_LAGGED"]
    central = simulation_results["central"]
    return {
        "point_id": point_id,
        "weights": dict(zip(SLEEVES, weights, strict=True)),
        "forward_structural_simulation": {
            "pessimistic_nominal_median": simulation_results["pessimistic"]["nominal_cagr"]["p50"],
            "central_nominal": central["nominal_cagr"],
            "central_real": central["real_cagr"],
            "central_maximum_drawdown": central["maximum_drawdown"],
            "central_probability_clear_inflation_plus_3": central["probability_clear_inflation_plus_3"],
            "central_probability_clear_cash_plus_2_5": central["probability_clear_cash_plus_2_5"],
            "optimistic_nominal_median": simulation_results["optimistic"]["nominal_cagr"]["p50"],
        },
        "named_12m_scenarios_no_probabilities": scenario_points,
        "global_century_clean_lagged": {
            "maximum_real_drawdown": global_panel["full_period"]["maximum_real_drawdown"],
            "longest_real_underwater_years": global_panel["full_period"]["longest_real_underwater_years_including_censored"],
            "inflation_plus_3_clearance_10y": global_panel["rolling_10y"]["INFLATION_PLUS_3_CLEARANCE"],
            "cash_plus_2_5_clearance_10y": global_panel["rolling_10y"]["NLD_BILL_PLUS_2_5_CLEARANCE"],
        },
        "provisional_entry_cost": {
            "basis_points": cost_preview["known_sleeve_cost_contribution_bps"],
            "measured_weight": cost_preview["measured_weight"],
            "missing_sleeves": list(cost_preview["missing_sleeves"]),
            "formal_D3_admission": False,
        },
        "loss_biography_v9": point["loss_biography"],
        "selection_status": "NOT_SELECTED",
    }


def validate_kit(rows: Sequence[Mapping[str, object]], *, decision_armed: bool) -> None:
    if tuple(row.get("point_id") for row in rows) != FRONTIER_POINTS:
        raise ValueError("point order differs")
    if decision_armed:
        raise ValueError("preview cannot arm owner decision")
    for row in rows:
        if row.get("selection_status") != "NOT_SELECTED":
            raise ValueError("selection status differs")
        if row["provisional_entry_cost"].get("formal_D3_admission") is not False:
            raise ValueError("D3 preview mislabeled")


__all__ = ("assemble_point_row", "validate_kit")

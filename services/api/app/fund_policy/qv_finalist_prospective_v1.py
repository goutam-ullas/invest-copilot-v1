"""Pure planning and paper-return logic for the QV finalist matrix."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


POINT_EQUITY_WEIGHTS = {"R10": 0.5409090909090909, "R12": 0.675, "R14": 0.775}
RETAINED_DOSES = (0.0, 0.10, 0.20, 0.30, 0.50)


def configuration_id(point: str, dose: float) -> str:
    if point not in POINT_EQUITY_WEIGHTS or dose not in RETAINED_DOSES:
        raise ValueError("configuration is outside the frozen finalist matrix")
    return f"{point}_Q{int(dose * 100):02d}"


def finalist_matrix() -> list[dict[str, float | str | bool]]:
    rows = []
    for point, equity_weight in POINT_EQUITY_WEIGHTS.items():
        for dose in RETAINED_DOSES:
            qv_nav = equity_weight * dose
            rows.append({
                "configuration_id": configuration_id(point, dose),
                "point": point,
                "qv_dose_of_equity": dose,
                "qv_weight_of_nav": qv_nav,
                "remaining_global_equity_weight_of_nav": equity_weight * (1.0 - dose),
                "qv_boundary_only": dose == 0.50,
                "qv_comparator": dose == 0.0,
            })
    return rows


def initial_entry_cost_plan(
    *,
    portfolio_nav_eur: float,
    qv_weight_of_nav: float,
    maximum_qv_name_weight: float,
    usd_per_eur: float = 1.17,
    order_count: int = 200,
    minimum_commission_usd_per_order: float = 0.35,
    spread_bps: float = 5.0,
) -> dict[str, float | int | None]:
    values = (portfolio_nav_eur, qv_weight_of_nav, maximum_qv_name_weight, usd_per_eur, minimum_commission_usd_per_order, spread_bps)
    if not all(math.isfinite(value) and value >= 0 for value in values) or portfolio_nav_eur <= 0 or usd_per_eur <= 0 or order_count < 0:
        raise ValueError("cost planning inputs are invalid")
    notional = portfolio_nav_eur * qv_weight_of_nav
    if notional == 0:
        return {
            "qv_notional_eur": 0.0,
            "order_count_assumption": 0,
            "minimum_commission_eur": 0.0,
            "spread_cost_eur": 0.0,
            "total_planning_cost_eur": 0.0,
            "total_planning_cost_bps_of_qv": 0.0,
            "total_planning_cost_bps_of_nav": 0.0,
            "maximum_current_name_notional_eur": 0.0,
        }
    commission = order_count * minimum_commission_usd_per_order / usd_per_eur
    spread = notional * spread_bps / 10_000.0
    total = commission + spread
    return {
        "qv_notional_eur": notional,
        "order_count_assumption": order_count,
        "minimum_commission_eur": commission,
        "spread_cost_eur": spread,
        "total_planning_cost_eur": total,
        "total_planning_cost_bps_of_qv": total / notional * 10_000.0,
        "total_planning_cost_bps_of_nav": total / portfolio_nav_eur * 10_000.0,
        "maximum_current_name_notional_eur": notional * maximum_qv_name_weight,
    }


def paper_configuration_return(
    *,
    base_point_return: float,
    qv_return: float,
    broad_us_return: float,
    point: str,
    dose: float,
) -> float:
    configuration_id(point, dose)
    values = (base_point_return, qv_return, broad_us_return)
    if not all(math.isfinite(value) and value > -1.0 for value in values):
        raise ValueError("paper returns are invalid")
    result = base_point_return + POINT_EQUITY_WEIGHTS[point] * dose * (qv_return - broad_us_return)
    if result <= -1.0:
        raise ValueError("paper configuration return is invalid")
    return result


def build_paper_rows(observations: Sequence[Mapping[str, float | str]]) -> list[dict[str, float | str]]:
    output = []
    for observation in observations:
        session = str(observation["session"])
        for row in finalist_matrix():
            point = str(row["point"])
            dose = float(row["qv_dose_of_equity"])
            output.append({
                "session": session,
                "configuration_id": str(row["configuration_id"]),
                "paper_return": paper_configuration_return(
                    base_point_return=float(observation[f"base_{point}_return"]),
                    qv_return=float(observation["qv_return"]),
                    broad_us_return=float(observation["broad_us_return"]),
                    point=point,
                    dose=dose,
                ),
            })
    return output

"""Power and source-feasibility checks for Program A V3."""

from __future__ import annotations

from math import prod, sqrt
from statistics import NormalDist, stdev
from typing import Mapping, Sequence


DEFENSIVE_SLEEVES = (
    "nominal_government_bonds",
    "inflation_linked_bonds",
    "gold",
    "broad_commodities",
    "cash",
)
SOURCE_STATUSES = {"READY", "PARTIAL", "BLOCKED"}


def independent_block_count(
    month_count: int, horizon_months: int, *, calibration_months: int = 60
) -> int:
    if month_count <= 0 or horizon_months <= 0 or calibration_months < 0:
        raise ValueError("month counts and horizon must be valid")
    return max(0, (month_count - calibration_months) // horizon_months)


def optimistic_standardized_mde(
    observations: int, *, alpha: float = 0.10, power: float = 0.80
) -> float:
    """Return the optimistic one-sided normal-test minimum detectable effect."""
    if observations < 2:
        raise ValueError("at least two independent observations are required")
    if not 0 < alpha < 1 or not 0 < power < 1:
        raise ValueError("alpha and power must be between zero and one")
    normal = NormalDist()
    return (normal.inv_cdf(1 - alpha) + normal.inv_cdf(power)) / sqrt(observations)


def nonoverlapping_annualized_returns(
    rows: Sequence[Mapping[str, float]], sleeve: str, horizon_months: int
) -> list[float]:
    values: list[float] = []
    for start in range(0, len(rows) - horizon_months + 1, horizon_months):
        block = rows[start : start + horizon_months]
        gross = prod(1.0 + float(row[sleeve]) for row in block)
        values.append(gross ** (12.0 / horizon_months) - 1.0)
    return values


def pair_trade_mde_bps(
    rows: Sequence[Mapping[str, float]],
    sleeve_a: str,
    sleeve_b: str,
    *,
    horizon_months: int = 12,
    transfer_weight: float = 0.10,
    alpha: float = 0.10,
    power: float = 0.80,
) -> dict[str, float | int]:
    if sleeve_a == sleeve_b:
        raise ValueError("pair sleeves must differ")
    if not 0 < transfer_weight <= 1:
        raise ValueError("transfer weight must be in (0, 1]")
    returns_a = nonoverlapping_annualized_returns(rows, sleeve_a, horizon_months)
    returns_b = nonoverlapping_annualized_returns(rows, sleeve_b, horizon_months)
    differences = [
        transfer_weight * (left - right)
        for left, right in zip(returns_a, returns_b, strict=True)
    ]
    if len(differences) < 2:
        raise ValueError("insufficient non-overlapping blocks")
    sigma = stdev(differences)
    standardized = optimistic_standardized_mde(
        len(differences), alpha=alpha, power=power
    )
    return {
        "independent_blocks": len(differences),
        "annualized_difference_sd_bps": sigma * 10_000,
        "optimistic_mde_bps_per_year": sigma * standardized * 10_000,
    }


def pair_trade_alignment_range_bps(
    rows: Sequence[Mapping[str, float]],
    sleeve_a: str,
    sleeve_b: str,
    *,
    horizon_months: int = 12,
    transfer_weight: float = 0.10,
) -> dict[str, float]:
    estimates = [
        float(
            pair_trade_mde_bps(
                rows[offset:],
                sleeve_a,
                sleeve_b,
                horizon_months=horizon_months,
                transfer_weight=transfer_weight,
            )["optimistic_mde_bps_per_year"]
        )
        for offset in range(horizon_months)
        if len(rows[offset:]) // horizon_months >= 2
    ]
    return {"minimum": min(estimates), "maximum": max(estimates)}


def assess_v3_feasibility(
    rows: Sequence[Mapping[str, float]],
    source_status: Mapping[str, str],
    *,
    calibration_months: int = 60,
) -> dict[str, object]:
    required = {
        "inflation_level_uncertainty",
        "breakevens",
        "real_yields",
        "nominal_curve",
        "stock_bond_dependence",
        "credit_liquidity",
        "eur_currency",
        "defensive_outcomes",
    }
    if set(source_status) != required:
        raise ValueError("source-status keys differ from the frozen V3 inventory")
    if any(status not in SOURCE_STATUSES for status in source_status.values()):
        raise ValueError("source status must be READY, PARTIAL or BLOCKED")
    if not rows:
        raise ValueError("outcome rows are required")

    evaluation_rows = rows[calibration_months:]
    horizons = {}
    for horizon in (12, 24, 36):
        blocks = independent_block_count(
            len(rows), horizon, calibration_months=calibration_months
        )
        horizons[str(horizon)] = {
            "independent_blocks": blocks,
            "optimistic_standardized_mde": optimistic_standardized_mde(blocks),
        }

    pair_results = {}
    for index, sleeve_a in enumerate(DEFENSIVE_SLEEVES):
        for sleeve_b in DEFENSIVE_SLEEVES[index + 1 :]:
            key = f"{sleeve_a}__vs__{sleeve_b}"
            pair_results[key] = pair_trade_mde_bps(
                evaluation_rows, sleeve_a, sleeve_b
            )
            pair_results[key]["alignment_range_bps_per_year"] = (
                pair_trade_alignment_range_bps(
                    evaluation_rows, sleeve_a, sleeve_b
                )
            )

    incomplete_sources = sorted(
        key for key, status in source_status.items() if status != "READY"
    )
    rates_pairs = (
        "nominal_government_bonds__vs__inflation_linked_bonds",
        "nominal_government_bonds__vs__cash",
        "inflation_linked_bonds__vs__cash",
    )
    real_asset_pairs = [
        key
        for key in pair_results
        if "gold" in key or "broad_commodities" in key
    ]
    return {
        "month_count": len(rows),
        "calibration_months": calibration_months,
        "horizon_power": horizons,
        "pair_trade_power_at_10pct_transfer": pair_results,
        "source_status": dict(source_status),
        "incomplete_sources": incomplete_sources,
        "rates_family": {
            "pair_return_spread_sizing_only": True,
            "forecast_skill_power_estimated": False,
            "disposition": "BLOCKED_SOURCE_COVERAGE"
            if any(
                source_status[key] != "READY"
                for key in ("breakevens", "real_yields", "credit_liquidity")
            )
            else "READY_FOR_SEPARATE_FORECAST_PREREGISTRATION",
        },
        "real_asset_family": {
            "pair_return_spread_sizing_only": True,
            "forecast_skill_power_estimated": False,
            "disposition": "BLOCKED_SOURCE_COVERAGE"
            if any(
                source_status[key] != "READY"
                for key in ("breakevens", "real_yields", "credit_liquidity")
            )
            else "REQUIRES_SEPARATE_FORECAST_SCORE_POWER_DESIGN",
        },
        "verdict": "STOP_BEFORE_V3_1_SOURCE_INCOMPLETE"
        if incomplete_sources
        else "SOURCE_GATE_PASSED_POWER_NOT_YET_ESTABLISHED",
    }


__all__ = (
    "DEFENSIVE_SLEEVES",
    "assess_v3_feasibility",
    "independent_block_count",
    "nonoverlapping_annualized_returns",
    "optimistic_standardized_mde",
    "pair_trade_alignment_range_bps",
    "pair_trade_mde_bps",
)

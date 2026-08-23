from __future__ import annotations

import pytest

from app.fund_policy.v15_conditional_diversifier_feasibility_v3 import (
    assess_v3_feasibility,
    independent_block_count,
    optimistic_standardized_mde,
    pair_trade_alignment_range_bps,
    pair_trade_mde_bps,
)


def _rows(count: int = 294) -> list[dict[str, float]]:
    rows = []
    for index in range(count):
        cycle = (index % 12) - 5.5
        rows.append(
            {
                "nominal_government_bonds": cycle * 0.0002,
                "inflation_linked_bonds": cycle * 0.00015,
                "gold": cycle * 0.0015,
                "broad_commodities": -cycle * 0.0013,
                "cash": 0.0001,
            }
        )
    return rows


def _sources(real_yields: str = "BLOCKED") -> dict[str, str]:
    return {
        "inflation_level_uncertainty": "READY",
        "breakevens": "PARTIAL",
        "real_yields": real_yields,
        "nominal_curve": "PARTIAL",
        "stock_bond_dependence": "READY",
        "credit_liquidity": "PARTIAL",
        "eur_currency": "READY",
        "defensive_outcomes": "READY",
    }


def test_independent_block_counts_and_optimistic_power():
    assert independent_block_count(294, 12) == 19
    assert independent_block_count(294, 24) == 9
    assert independent_block_count(294, 36) == 6
    assert optimistic_standardized_mde(19) == pytest.approx(0.4870892458)
    assert optimistic_standardized_mde(6) == pytest.approx(0.8667816656)


def test_pair_trade_power_uses_nonoverlapping_blocks():
    result = pair_trade_mde_bps(
        _rows()[60:],
        "nominal_government_bonds",
        "inflation_linked_bonds",
    )
    assert result["independent_blocks"] == 19
    assert result["optimistic_mde_bps_per_year"] >= 0


def test_source_block_fails_closed_before_forecast_construction():
    result = assess_v3_feasibility(_rows(), _sources())
    assert result["verdict"] == "STOP_BEFORE_V3_1_SOURCE_INCOMPLETE"
    assert result["incomplete_sources"] == [
        "breakevens",
        "credit_liquidity",
        "nominal_curve",
        "real_yields",
    ]
    assert result["horizon_power"]["36"]["independent_blocks"] == 6
    assert result["rates_family"]["forecast_skill_power_estimated"] is False


def test_complete_sources_do_not_claim_forecast_power():
    result = assess_v3_feasibility(
        _rows(), {key: "READY" for key in _sources()}
    )
    assert result["verdict"] == "SOURCE_GATE_PASSED_POWER_NOT_YET_ESTABLISHED"
    assert (
        result["real_asset_family"]["disposition"]
        == "REQUIRES_SEPARATE_FORECAST_SCORE_POWER_DESIGN"
    )


def test_block_alignment_range_contains_primary_estimate():
    rows = _rows()[60:]
    primary = pair_trade_mde_bps(
        rows, "nominal_government_bonds", "cash"
    )["optimistic_mde_bps_per_year"]
    sensitivity = pair_trade_alignment_range_bps(
        rows, "nominal_government_bonds", "cash"
    )
    assert sensitivity["minimum"] <= primary <= sensitivity["maximum"]


def test_inventory_schema_and_inputs_fail_closed():
    with pytest.raises(ValueError):
        assess_v3_feasibility(_rows(), {"real_yields": "READY"})
    invalid = _sources()
    invalid["real_yields"] = "MISSING"
    with pytest.raises(ValueError):
        assess_v3_feasibility(_rows(), invalid)
    with pytest.raises(ValueError):
        independent_block_count(0, 12)
    with pytest.raises(ValueError):
        optimistic_standardized_mde(1)
    with pytest.raises(ValueError):
        pair_trade_mde_bps(_rows()[60:], "cash", "cash")

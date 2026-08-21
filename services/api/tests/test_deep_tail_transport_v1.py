import math

import pytest

from app.fund_policy.deep_tail_transport_v1 import (
    SLEEVES,
    compound,
    convert_usd_nominal_to_nld_real,
    episode_result,
    nominal_to_real,
    select_positive_correlation_worst_window,
)


def test_return_convention_arithmetic():
    assert math.isclose(nominal_to_real(.10, .02), 1.10 / 1.02 - 1)
    assert math.isclose(convert_usd_nominal_to_nld_real(.10, 1.05, .02), 1.10 * 1.05 / 1.02 - 1)
    assert math.isclose(compound([.10, -.10]), -.01)


def test_episode_linker_scenarios_are_explicit():
    rows = {2000: {
        "global_equity": -.2, "nominal_bonds": -.1, "gold": .1,
        "broad_commodities": .2, "cash": 0.0,
    }}
    weights = dict(zip(SLEEVES, [.2, .2, .2, .1, .1, .2]))
    nominal = episode_result(rows, [2000], weights, linker_mode="NOMINAL_BOND_PROXY")
    principal = episode_result(rows, [2000], weights, linker_mode="ZERO_REAL_PRINCIPAL_PROXY")
    assert math.isclose(nominal["cumulative_real_return"], -.05)
    assert math.isclose(principal["cumulative_real_return"], -.03)


def test_episode_fails_closed_on_missing_observed_sleeve():
    weights = dict(zip(SLEEVES, [1, 0, 0, 0, 0, 0]))
    with pytest.raises(ValueError, match="incomplete"):
        episode_result({2000: {"global_equity": .1}}, [2000], weights, linker_mode="NOMINAL_BOND_PROXY")


def test_positive_correlation_window_selection_is_deterministic():
    rows = {}
    for year in range(1990, 2021):
        equity = .01 * (year - 1989)
        bond = equity * 0.5
        if year in {2005, 2006, 2007}:
            equity, bond = -.2, -.1
        rows[year] = {"global_equity": equity, "nominal_bonds": bond}
    selected = select_positive_correlation_worst_window(rows, first_year=2000, last_year=2020)
    assert selected["years"] == [2005, 2006, 2007]
    assert selected["eligible_window_count"] > 0


def test_invalid_weights_are_rejected():
    rows = {2000: {
        "global_equity": 0, "nominal_bonds": 0, "gold": 0,
        "broad_commodities": 0, "cash": 0,
    }}
    weights = dict(zip(SLEEVES, [.2] * 6))
    with pytest.raises(ValueError, match="sum"):
        episode_result(rows, [2000], weights, linker_mode="ZERO_REAL_PRINCIPAL_PROXY")

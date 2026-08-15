from __future__ import annotations

import pytest

from app.fund_policy import d2_cash_hurdle_bridge as bridge
from app.fund_policy import d2_v6_modern_owner_economics as d2


def test_multiplicative_hurdle_includes_cross_term():
    candidate = [1.0551 ** (1 / 12) - 1] * 84
    cash = [1.03 ** (1 / 12) - 1] * d2.RETURN_COUNT
    result = bridge._horizon([candidate + [0.0] * (d2.RETURN_COUNT - 84)], cash, 84)
    assert result["additive_percentage_point"]["success_count"] == 1
    assert result["multiplicative_wealth"]["success_count"] == 0
    assert result["classification_disagreement_count"] == 1


def test_duplicate_paths_are_collapsed():
    path = [0.01] * d2.RETURN_COUNT
    assert bridge._distinct_paths([path, list(path)]) == [path]


@pytest.mark.parametrize("values", [[], [float("nan")], [-1.0]])
def test_invalid_paths_fail_closed(values):
    with pytest.raises(bridge.D2CashHurdleBridgeError):
        bridge._wealth(values)


def test_horizon_discloses_overlap_and_no_independence():
    path = [0.01] * d2.RETURN_COUNT
    result = bridge._horizon([path], [0.0] * d2.RETURN_COUNT, 120)
    assert result["overlapping_window_count"] == 9
    assert result["maximum_nonoverlapping_complete_windows_per_path"] == 1
    assert result["independence_claimed"] is False

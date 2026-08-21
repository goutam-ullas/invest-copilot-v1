import math

import pytest

from app.fund_policy.robust_frontier_integration_v14 import stress_span, validate_point_set, weighted_return


def test_weighted_return_requires_complete_common_sleeves():
    assert math.isclose(weighted_return({"a": .4, "b": .6}, {"a": .1, "b": .2}), .16)
    with pytest.raises(ValueError, match="differ"):
        weighted_return({"a": 1}, {"b": .1})


def test_stress_span_does_not_imply_scenarios_bound_reality():
    result = stress_span({
        "NOMINAL_BOND_SCENARIO": {"cumulative_real_return": -.2},
        "ZERO_REAL_PRINCIPAL_SCENARIO": {"cumulative_real_return": -.1},
    })
    assert result == {"minimum": -.2, "maximum": -.1, "scenario_spread": .1}


def test_point_set_is_frozen():
    validate_point_set({point: {} for point in ("R04", "R06", "R08", "R10", "R12", "R14", "R16")})
    with pytest.raises(ValueError, match="differs"):
        validate_point_set({"R04": {}})

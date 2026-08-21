import numpy as np
import pytest

from app.fund_policy.joint_policy_simulation_v1 import simulate_joint_policy_paths


def test_joint_policy_simulation_is_deterministic_and_complete():
    rows = np.array([
        [.01, .002, .001],
        [-.02, .003, .004],
        [.015, -.001, -.002],
        [.005, .001, .002],
    ])
    kwargs = dict(paths=8, months=24, expected_block_length=3, seed=17)
    first = simulate_joint_policy_paths(rows, [.05, .02], .02, [.6, .4], **kwargs)
    second = simulate_joint_policy_paths(rows, [.05, .02], .02, [.6, .4], **kwargs)
    assert first == second
    assert set(first) == {"nominal_cagr", "real_cagr", "maximum_drawdown", "turnover"}
    assert all(len(values) == 8 for values in first.values())


def test_costs_reduce_nominal_outcomes_when_rebalancing_occurs():
    rows = np.array([[.30, -.10, .001], [-.10, .30, .001], [.25, -.05, .001]])
    kwargs = dict(paths=10, months=24, expected_block_length=2, seed=4)
    free = simulate_joint_policy_paths(rows, [.05, .03], .02, [.5, .5], **kwargs)
    costly = simulate_joint_policy_paths(rows, [.05, .03], .02, [.5, .5], cost_bps_per_unit_turnover=100, **kwargs)
    assert np.mean(costly["nominal_cagr"]) < np.mean(free["nominal_cagr"])


def test_non_finite_joint_input_fails_closed():
    with pytest.raises(ValueError, match="finite"):
        simulate_joint_policy_paths([[.01, .001], [np.nan, .002]], [.05], .02, [1.0], paths=2, months=12, expected_block_length=2, seed=1)

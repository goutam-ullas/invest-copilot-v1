from __future__ import annotations

import time

import numpy as np
import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import strategic_risk_completion_d1a as d1a
from app.fund_policy import strategic_risk_completion_d1b as d1b


def matrices(variants: int = 3, months: int = 24):
    base = np.linspace(-0.04, 0.05, months)
    returns = np.vstack([base + offset for offset in np.linspace(-0.005, 0.005, variants)])
    turnover = np.abs(returns) / 2
    costs = turnover * 0.001
    return returns, turnover, costs


def test_stationary_indices_are_exact_and_reproducible():
    first = d1b.stationary_indices(12, 6, 3)
    second = d1b.stationary_indices(12, 6, 3)
    assert np.array_equal(first, second)
    assert first.tolist() == [
        [5, 3, 4, 5, 6, 7, 8, 9, 10, 0, 1, 2],
        [11, 0, 5, 6, 7, 1, 2, 1, 2, 3, 4, 5],
        [1, 2, 3, 4, 10, 8, 9, 10, 11, 0, 2, 3],
    ]


def test_fractional_expected_shortfall_matches_canonical_tail():
    returns = np.arange(1, 168, dtype=np.float64) / 10_000
    returns[:9] *= -1
    values = d1b.metric_values(returns[None, :], np.zeros((1, 167)), np.zeros((1, 167)))
    ordered = np.sort(returns)
    expected = -(ordered[:8].sum() + 0.35 * ordered[8]) / 8.35
    assert values["expected_shortfall_5pct"][0] == pytest.approx(expected)


def test_recovery_and_conservative_directions():
    returns = np.zeros((2, 24))
    returns[0, :2] = (-0.1, 1 / 9)
    returns[1, :2] = (0.1, -0.2)
    zeros = np.zeros_like(returns)
    values = d1b.metric_values(returns, zeros, zeros)
    assert values["longest_recovery_months"].tolist() == [2.0, 23.0]
    scores = d1b.conservative_scores(values)
    assert scores["pre_tax_nominal_geometric_return"] == min(values["pre_tax_nominal_geometric_return"])
    assert scores["maximum_drawdown_magnitude"] == max(values["maximum_drawdown_magnitude"])


def test_batched_and_unbatched_results_are_exact():
    returns, turnover, costs = matrices()
    indices = d1b.stationary_indices(returns.shape[1], 6, 20)
    observed_one, intervals_one = d1b.candidate_uncertainty(returns, turnover, costs, indices, batch_size=20)
    observed_many, intervals_many = d1b.candidate_uncertainty(returns, turnover, costs, indices, batch_size=4)
    assert observed_one == observed_many
    assert intervals_one == intervals_many


def test_metrics_match_canonical_runtime_and_d1a_recovery():
    returns, turnover, costs = matrices(variants=4, months=167)
    values = d1b.metric_values(returns, turnover, costs)
    for row in range(returns.shape[0]):
        canonical = runtime.nominal_metrics(returns[row], turnover[row], costs[row])
        for metric, expected in canonical.items():
            assert values[metric][row] == pytest.approx(expected, abs=1e-15)
        recovery = d1a.recovery_diagnostic(returns[row].tolist())
        assert values["longest_recovery_months"][row] == recovery["longest_recovery_months"]


def test_real_shape_synthetic_benchmark_is_bounded():
    returns, turnover, costs = matrices(variants=135, months=167)
    indices = d1b.stationary_indices(167, 6, 100)
    started = time.monotonic()
    observed, intervals = d1b.candidate_uncertainty(returns, turnover, costs, indices, batch_size=100)
    assert time.monotonic() - started < 10
    assert set(observed) == set(d1b.METRICS)
    assert set(intervals) == set(d1b.METRICS)

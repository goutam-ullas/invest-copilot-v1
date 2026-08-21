import math

import pytest

from app.fund_policy.conditional_distribution_v1 import (
    compound_returns,
    gaussian_metrics,
    partially_pooled_moments,
    sample_moments,
)


def test_compound_returns():
    assert compound_returns([.1, -.1]) == pytest.approx(-.01)


def test_sample_moments_use_sample_variance():
    mean, variance = sample_moments([1, 2, 3])
    assert mean == 2
    assert variance == 1


def test_partial_pooling_shrinks_toward_unconditional():
    mean, variance, weight = partially_pooled_moments(
        [0, 0, 0, 0], [1, 1], prior_strength=2
    )
    assert weight == .5
    assert mean == .5
    assert variance > 0


def test_sparse_state_falls_back_to_unconditional():
    unconditional = sample_moments([0, 1, 2])
    mean, variance, weight = partially_pooled_moments([0, 1, 2], [4])
    assert (mean, variance) == unconditional
    assert weight == 0


def test_gaussian_metrics_reward_center_and_are_finite():
    centered = gaussian_metrics(0, 0, 1)
    distant = gaussian_metrics(3, 0, 1)
    assert centered["negative_log_likelihood"] < distant["negative_log_likelihood"]
    assert centered["inside_80"]
    assert distant["below_10"] is False
    assert math.isfinite(centered["negative_log_likelihood"])

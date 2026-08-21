import numpy as np
import pytest

from app.fund_policy.joint_risk_sampling_v1 import sample_joint_rows, stationary_block_indexes


def test_indexes_are_deterministic_and_end_restarts_are_not_fixed_wraps():
    indexes = stationary_block_indexes(5, paths=200, months=20, expected_block_length=1000, seed=9)
    assert np.array_equal(indexes, stationary_block_indexes(5, paths=200, months=20, expected_block_length=1000, seed=9))
    after_end = {
        int(right)
        for row in indexes
        for left, right in zip(row[:-1], row[1:])
        if left == 4
    }
    assert len(after_end) > 1


def test_sampling_preserves_joint_rows():
    rows = np.array([[1., 10.], [2., 20.], [3., 30.]])
    indexes = np.array([[0, 2], [1, 0]])
    sampled = sample_joint_rows(rows, indexes)
    assert sampled.tolist() == [[[1., 10.], [3., 30.]], [[2., 20.], [1., 10.]]]


def test_invalid_parameters_fail_closed():
    with pytest.raises(ValueError):
        stationary_block_indexes(1, paths=1, months=1, expected_block_length=12, seed=1)
    with pytest.raises(ValueError, match="non-finite"):
        sample_joint_rows(np.array([[1.0], [np.nan]]), np.array([[0, 1]]))

"""Joint non-circular stationary-block sampling for F11 research paths."""

from __future__ import annotations

import numpy as np


def stationary_block_indexes(
    row_count: int,
    *,
    paths: int,
    months: int,
    expected_block_length: float,
    seed: int,
) -> np.ndarray:
    if row_count < 2 or paths <= 0 or months <= 0 or expected_block_length < 1:
        raise ValueError("sampling parameters are invalid")
    rng = np.random.default_rng(seed)
    restart_probability = 1.0 / expected_block_length
    indexes = np.empty((paths, months), dtype=np.int32)
    for path in range(paths):
        current = int(rng.integers(0, row_count))
        for month in range(months):
            indexes[path, month] = current
            must_restart = current + 1 >= row_count
            if must_restart or rng.random() < restart_probability:
                current = int(rng.integers(0, row_count))
            else:
                current += 1
    return indexes


def sample_joint_rows(rows: np.ndarray, indexes: np.ndarray) -> np.ndarray:
    values = np.asarray(rows, dtype=float)
    if values.ndim != 2 or indexes.ndim != 2:
        raise ValueError("rows and indexes must be two-dimensional")
    if not np.isfinite(values).all():
        raise ValueError("rows contain non-finite values")
    if indexes.min() < 0 or indexes.max() >= len(values):
        raise ValueError("index is outside the source panel")
    return values[indexes]


__all__ = ("sample_joint_rows", "stationary_block_indexes")

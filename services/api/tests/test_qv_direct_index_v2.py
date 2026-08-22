from __future__ import annotations

import pytest

from app.fund_policy import qv_direct_index_v2 as subject
from app.fund_policy.v20_qv_confidence import construct_cap_weighted_arms


pytestmark = pytest.mark.unit


def rows(count=1500):
    return [
        {
            "ticker": f"T{index:04d}",
            "market_cap": float((index + 10) ** 4),
            "momentum": index / count,
            "value_components": {"a": index + 1, "b": index + 2},
            "quality_components": {"a": index + 3, "b": index + 4},
        }
        for index in range(count)
    ]


def test_v2_preserves_full_concentration_ceiling_and_exact_counts():
    raw = rows()
    full = construct_cap_weighted_arms(raw)
    compressed = subject.construct_compressed_arms(raw)
    assert full is not None and compressed is not None
    full_cap = max(full["qv_size_neutral"].values())
    for target in (150, 200, 250):
        weights = compressed[f"qv_direct_{target}"]
        assert len(weights) == target
        assert sum(weights.values()) == pytest.approx(1.0)
        assert max(weights.values()) <= full_cap + 1e-12


def test_v2_is_outcome_blind():
    raw = rows()
    altered = [{**row, "realized": index * -50.0} for index, row in enumerate(raw)]
    assert subject.construct_compressed_arms(raw) == subject.construct_compressed_arms(altered)

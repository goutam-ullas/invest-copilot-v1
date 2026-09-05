from __future__ import annotations

import math

from scripts.build_qv_offline_operating_package_v1 import _aggregate


def test_aggregate_preserves_weight_and_keeps_missing_explicit():
    weights = {"A": 0.6, "B": 0.3, "C": 0.1}
    classifications = {
        "A": {"sector": "Technology", "industry": "Software", "scale_market_cap": "6 - Mega", "currency": "USD", "is_delisted": False},
        "B": {"sector": "Financial Services", "industry": "Banks", "scale_market_cap": "5 - Large", "currency": "USD", "is_delisted": False},
    }
    result = _aggregate(weights, classifications)["public"]
    assert math.isclose(sum(result["sector_weights"].values()), 1.0)
    assert result["sector_weights"]["UNCLASSIFIED"] == 0.1
    assert result["top_5_weight"] == 1.0
    assert result["effective_holdings"] > 2


def test_sector_hhi_reflects_concentration():
    weights = {"A": 0.5, "B": 0.5}
    classifications = {
        ticker: {"sector": "Technology", "industry": "Software", "scale_market_cap": "6", "currency": "USD", "is_delisted": False}
        for ticker in weights
    }
    result = _aggregate(weights, classifications)["public"]
    assert result["sector_hhi"] == 1.0
    assert result["effective_sectors"] == 1.0

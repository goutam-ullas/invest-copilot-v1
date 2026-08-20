from __future__ import annotations

import pytest

from app.fund_policy.d5_qv_etf_outcomes import eur_levels, measure_pair, monthly_returns


def test_eur_conversion_and_common_month_end_alignment():
    fx = {"2020-01-30": 2.0, "2020-01-31": 2.0, "2020-02-28": 2.0}
    converted = eur_levels({"2020-01-30": 100, "2020-01-31": 102, "2020-02-28": 104}, fx)
    assert converted["2020-01-31"] == 51


def test_monthly_returns_requires_sufficient_common_history():
    days = {f"{year:04d}-{month:02d}-28": float(year * 12 + month) for year in range(2017, 2021) for month in range(1, 13)}
    panel = monthly_returns({"a": days, "b": days})
    assert len(panel["dates"]) == 47
    assert panel["a"] == panel["b"]


def test_pair_measurement_preserves_frozen_equal_weight():
    dates = [f"{2018 + index // 12:04d}-{index % 12 + 1:02d}-28" for index in range(72)]
    result = measure_pair(dates, [0.02] * 72, [0.0] * 72, [0.005] * 72)
    assert result["annualized_active_return"] == pytest.approx(0.06)
    assert result["candidate_cagr"] == pytest.approx(1.01 ** 12 - 1)
    assert result["effective_nonoverlapping_3y_windows"] == 2

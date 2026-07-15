"""Tests for the P2 demand-supply cycle signal (deterministic pieces)."""
from __future__ import annotations

from datetime import datetime, timedelta

from app.evals import demand_supply_signals as ds


def _series(monthly_vals, start="2015-01-01"):
    d0 = datetime.fromisoformat(start)
    return [(d0 + timedelta(days=30 * i), v) for i, v in enumerate(monthly_vals)]


def test_yoy_reading_positive_when_rising():
    s = _series([100 + i for i in range(30)])          # steadily rising
    as_of = s[-1][0]
    r = ds._yoy_reading(s, as_of)
    assert r is not None and r > 0


def test_direction_from_real_economy_map():
    # inv-to-sales is a demand HEADWIND when rising (direction '-')
    assert ds._direction("retail_inv_to_sales") == -1
    # auto sales up = demand tailwind (direction '+')
    assert ds._direction("auto_saar") == 1
    # cost drivers are margin headwinds when rising ('-')
    assert ds._direction("ppi_metals_yoy") == -1


def test_name_signal_none_for_uncovered_industry():
    scores = {"auto_saar": 1.0, "housing_starts": 0.5}
    assert ds.name_signal(scores, "Software - Application") is None
    assert ds.name_signal(scores, None) is None


def test_name_signal_aggregates_matched_drivers():
    # a positive auto demand reading should make an auto-manufacturer bullish
    scores = {"auto_saar": 2.0, "ppi_metals_yoy": 0.0}
    v = ds.name_signal(scores, "Auto - Manufacturers")
    assert v is not None and v > 0


def test_driver_registry_has_fred_ids():
    assert ds.DRIVER_FRED["housing_starts"] == "HOUST"
    assert ds.DRIVER_FRED["ppi_metals_yoy"] == "WPU10"
    assert len(ds.DRIVER_FRED) >= 20

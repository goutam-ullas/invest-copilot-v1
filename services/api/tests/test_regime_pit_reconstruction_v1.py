from datetime import date

import pytest

from app.fund_policy.regime_pit_reconstruction_v1 import (
    add_months,
    index_vintages,
    inflation_acceleration_as_of,
    latest_growth_as_of,
    value_as_of,
)


def _row(obs, start, end, value):
    return {
        "observation_date": obs,
        "realtime_start": start,
        "realtime_end": end,
        "value": value,
    }


def test_month_arithmetic_handles_month_end():
    assert add_months(date(2024, 3, 31), -1) == date(2024, 2, 29)


def test_value_as_of_uses_interval_and_never_future_vintage():
    rows = index_vintages([
        _row("2020-01-01", "2020-02-01", "2020-02-29", "100"),
        _row("2020-01-01", "2020-03-01", "9999-12-31", "101"),
    ])
    assert value_as_of(rows, date(2020, 1, 1), date(2020, 2, 15)) == 100
    assert value_as_of(rows, date(2020, 1, 1), date(2020, 3, 1)) == 101
    assert value_as_of(rows, date(2020, 1, 1), date(2020, 1, 31)) is None


def test_duplicate_containing_intervals_fail_closed():
    rows = index_vintages([
        _row("2020-01-01", "2020-02-01", "9999-12-31", "100"),
        _row("2020-01-01", "2020-02-01", "9999-12-31", "101"),
    ])
    with pytest.raises(ValueError, match="multiple"):
        value_as_of(rows, date(2020, 1, 1), date(2020, 3, 1))


def test_latest_growth_requires_exact_lag_available_at_cutoff():
    rows = index_vintages([
        _row("2019-01-01", "2019-02-01", "9999-12-31", "100"),
        _row("2020-01-01", "2020-02-01", "9999-12-31", "110"),
    ])
    result = latest_growth_as_of(rows, date(2020, 2, 6))
    assert result == (date(2020, 1, 1), pytest.approx(.1))


def test_inflation_acceleration_uses_three_exact_levels():
    rows = index_vintages([
        _row("2018-01-01", "2018-02-01", "9999-12-31", "100"),
        _row("2019-01-01", "2019-02-01", "9999-12-31", "102"),
        _row("2020-01-01", "2020-02-01", "9999-12-31", "106.08"),
    ])
    obs, inflation, acceleration = inflation_acceleration_as_of(rows, date(2020, 2, 6))
    assert obs == date(2020, 1, 1)
    assert inflation == pytest.approx(.04)
    assert acceleration == pytest.approx(.02)

from __future__ import annotations

import csv
from datetime import date
import io

import pytest

from app.fund_policy import canonical_strategic_runtime_v5 as runtime
from app.fund_policy import strategic_owner_economics_d2a as d2a
from app.fund_policy import strategic_owner_economics_d2b as d2b


def raw(first: date, last: date, value: float = 3.0) -> bytes:
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=("TIME_PERIOD", "OBS_VALUE"))
    writer.writeheader()
    for observed in d2b.expected_target_dates(first, last):
        writer.writerow({"TIME_PERIOD": observed.isoformat(), "OBS_VALUE": value})
    return stream.getvalue().encode()


def test_easter_and_target_calendar_contract():
    assert d2b.easter_sunday(2024) == date(2024, 3, 31)
    dates = d2b.expected_target_dates(date(2024, 3, 28), date(2024, 4, 2))
    assert dates == [date(2024, 3, 28), date(2024, 4, 2)]
    assert len(d2b.expected_target_dates(d2b.EONIA_FIRST_DATE, d2b.EONIA_LAST_DATE)) == 980
    assert len(d2b.expected_target_dates(d2b.ESTR_FIRST_DATE, d2b.ESTR_LAST_DATE)) == 1751


def test_parser_rejects_missing_duplicate_and_invalid_rows():
    source = raw(date(2024, 1, 2), date(2024, 1, 5))
    assert len(d2b.parse_ecb_csv(source, date(2024, 1, 2), date(2024, 1, 5))) == 4
    with pytest.raises(d2b.StrategicOwnerEconomicsD2BError, match="coverage"):
        d2b.parse_ecb_csv(b"TIME_PERIOD,OBS_VALUE\n2024-01-02,3\n", date(2024, 1, 2), date(2024, 1, 5))
    duplicate = source + b"2024-01-02,3\n"
    with pytest.raises(d2b.StrategicOwnerEconomicsD2BError, match="observation"):
        d2b.parse_ecb_csv(duplicate, date(2024, 1, 2), date(2024, 1, 5))


def test_monthly_cash_uses_simple_calendar_boundary_attribution():
    months, returns = d2b.build_monthly_cash_returns(raw(d2b.EONIA_FIRST_DATE, d2b.EONIA_LAST_DATE), raw(d2b.ESTR_FIRST_DATE, d2b.ESTR_LAST_DATE))
    assert len(months) == len(returns) == 128
    assert months[0] == "2015-12" and months[-1] == "2026-07"
    assert all(value > 0 for value in returns)


def test_simple_boundary_attribution_and_exact_estr_spread():
    one_day = d2b.simple_act360_factor(3.0, 1)
    two_days = d2b.simple_act360_factor(3.0, 2)
    three_days = d2b.simple_act360_factor(3.0, 3)
    assert one_day * two_days != three_days
    assert three_days == pytest.approx(1.0 + 0.03 * 3 / 360)
    _, baseline = d2b.build_monthly_cash_returns(raw(d2b.EONIA_FIRST_DATE, d2b.EONIA_LAST_DATE, 3.0), raw(d2b.ESTR_FIRST_DATE, d2b.ESTR_LAST_DATE, 3.0))
    _, lower_estr = d2b.build_monthly_cash_returns(raw(d2b.EONIA_FIRST_DATE, d2b.EONIA_LAST_DATE, 3.0), raw(d2b.ESTR_FIRST_DATE, d2b.ESTR_LAST_DATE, 3.0 - d2b.ESTR_SPREAD_PERCENTAGE_POINTS))
    splice_index = d2a._month_range(d2a.FIRST_RETURN_MONTH, d2a.RETURN_COUNT).index("2019-10")
    assert baseline[:splice_index] == lower_estr[:splice_index]
    assert all(left > right for left, right in zip(baseline[splice_index:], lower_estr[splice_index:], strict=True))


def test_candidate_hurdle_comparison_and_tie_rule():
    months = d2a._month_range(d2a.FIRST_RETURN_MONTH, d2a.RETURN_COUNT)
    paths = [{"completed_origin_count": 128, "fund_returns": ["0.005000000000"] * 128} for _ in runtime.CANONICAL_VARIANT_IDS]
    result = d2b.analyze_candidate("candidate", runtime.CANONICAL_VARIANT_IDS, months, paths, [0.001] * 128)
    expected = (1.005 ** 12 - 1) - (1.001 ** 12 - 1) - 0.025
    assert result["full_period_cash_hurdle_excess"]["lower"] == pytest.approx(expected)
    assert result["full_period_hurdle_cleared_by_every_variant"] is True
    assert result["worst_rolling_84m_window_start"] == "2015-12"
    assert result["worst_rolling_84m_window_end"] == "2022-11"

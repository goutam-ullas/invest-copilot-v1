"""Tests for market_calendar.py — trading day detection, market status, period labels."""
from datetime import date, datetime, timezone, timedelta
import pytest
from app.engines.market_calendar import (
    get_market_status,
    is_trading_day,
    last_trading_day,
    previous_week_last_close_date,
)


class TestIsTradingDay:
    def test_normal_weekday(self):
        assert is_trading_day(date(2026, 6, 16)) is True  # Tuesday

    def test_weekend_saturday(self):
        assert is_trading_day(date(2026, 6, 20)) is False

    def test_weekend_sunday(self):
        assert is_trading_day(date(2026, 6, 21)) is False

    def test_juneteenth(self):
        assert is_trading_day(date(2026, 6, 19)) is False

    def test_good_friday(self):
        assert is_trading_day(date(2026, 4, 3)) is False

    def test_christmas_observed(self):
        assert is_trading_day(date(2026, 12, 25)) is False

    def test_july_4_observed_on_friday(self):
        # 2026-07-04 is Saturday → observed on Friday 07-03
        assert is_trading_day(date(2026, 7, 3)) is False
        assert is_trading_day(date(2026, 7, 2)) is True

    def test_mlk_day(self):
        assert is_trading_day(date(2026, 1, 19)) is False  # 3rd Monday

    def test_day_before_holiday_is_open(self):
        assert is_trading_day(date(2026, 6, 18)) is True  # Thu before Juneteenth


class TestLastTradingDay:
    def test_from_sunday(self):
        # Sunday 6/21 → last trading day = Thu 6/18 (Fri 6/19 is Juneteenth)
        assert last_trading_day(date(2026, 6, 21)) == date(2026, 6, 18)

    def test_from_saturday(self):
        assert last_trading_day(date(2026, 6, 20)) == date(2026, 6, 18)

    def test_from_weekday(self):
        # From Wed 6/17 → Tue 6/16
        assert last_trading_day(date(2026, 6, 17)) == date(2026, 6, 16)


class TestPreviousWeekLastCloseDate:
    def test_normal_week(self):
        # Reference: Thu 6/18 (week of 6/15). Prior week's last trading day = Fri 6/12
        assert previous_week_last_close_date(date(2026, 6, 18)) == date(2026, 6, 12)

    def test_monday_reference(self):
        # Reference: Mon 6/15. Prior week = 6/8–6/14, last trading day = Fri 6/12
        assert previous_week_last_close_date(date(2026, 6, 15)) == date(2026, 6, 12)


class TestGetMarketStatus:
    def test_sunday_shows_closed_weekend(self):
        # Sunday 6/21 2pm UTC
        now = datetime(2026, 6, 21, 14, 0, 0, tzinfo=timezone.utc)
        s = get_market_status(now)
        assert s["is_trading_day"] is False
        assert s["is_market_open"] is False
        assert s["market_status"] == "closed_weekend"
        assert s["period_type"] == "week"
        assert s["period_label"] == "This week"

    def test_friday_market_open(self):
        # Friday 6/12 at 2pm ET = 6pm UTC
        now = datetime(2026, 6, 12, 18, 0, 0, tzinfo=timezone.utc)
        s = get_market_status(now)
        assert s["is_trading_day"] is True
        assert s["is_market_open"] is True
        assert s["market_status"] == "open"
        assert s["period_label"] == "Today"
        assert s["period_type"] == "today"

    def test_friday_after_hours(self):
        # Friday 6/12 at 5pm ET = 9pm UTC
        now = datetime(2026, 6, 12, 21, 0, 0, tzinfo=timezone.utc)
        s = get_market_status(now)
        assert s["is_market_open"] is False
        assert s["market_status"] == "after_hours"
        assert s["period_label"] == "Today"
        assert s["period_type"] == "today"

    def test_monday_pre_market(self):
        # Monday 6/15 at 8am ET = 12pm UTC
        now = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
        s = get_market_status(now)
        assert s["is_trading_day"] is True
        assert s["is_market_open"] is False
        assert s["market_status"] == "pre_market"
        # Pre-market: last trading day is previous Fri 6/12
        assert s["last_trading_date"] == "2026-06-12"
        # The current week hasn't traded yet → keep the prior week's view (the
        # same thing the weekend showed), NOT a stale single-day "Today".
        assert s["period_type"] == "week"
        assert s["period_label"] == "Last week"

    def test_weekend_and_monday_preopen_are_consistent(self):
        """Nothing trades between Fri close and Mon open, so the Today surface
        must show the same period across the weekend → Monday-pre-open boundary
        (the reported bug: it flipped weekly→single-day the instant the ISO week
        rolled over). Anchored on the Juneteenth week (last trade Thu 6/18)."""
        sat = get_market_status(datetime(2026, 6, 20, 14, 0, 0, tzinfo=timezone.utc))   # Sat 10:00 ET
        mon_pre = get_market_status(datetime(2026, 6, 22, 9, 0, 0, tzinfo=timezone.utc))  # Mon 05:00 ET
        for s in (sat, mon_pre):
            assert s["is_market_open"] is False
            assert s["last_trading_date"] == "2026-06-18"
            assert s["period_type"] == "week"
        assert sat["market_status"] == "closed_weekend"
        assert mon_pre["market_status"] == "pre_market"

    def test_tuesday_preopen_after_one_session_shows_that_day(self):
        """When the current week HAS traded (Mon 6/22), Tue-pre-open shows that
        single completed session — a genuine 'last_day', not a stale week."""
        s = get_market_status(datetime(2026, 6, 23, 9, 0, 0, tzinfo=timezone.utc))  # Tue 05:00 ET
        assert s["is_market_open"] is False
        assert s["period_type"] == "last_day"
        assert s["last_trading_date"] == "2026-06-22"
        assert s["period_label"] == "Monday"

    def test_holiday_shows_closed_holiday(self):
        # Juneteenth 6/19 at noon ET = 4pm UTC
        now = datetime(2026, 6, 19, 16, 0, 0, tzinfo=timezone.utc)
        s = get_market_status(now)
        assert s["is_trading_day"] is False
        assert s["market_status"] == "closed_holiday"
        assert s["last_trading_date"] == "2026-06-18"
        # 4 trading days this week (Mon-Thu) → "This week"
        assert s["period_type"] == "week"

    def test_saturday_after_single_day_week(self):
        # If a week only had 1 trading day, should show day name
        # Good Friday is 4/3/2026 → that week (Mon 3/30 – Sun 4/5):
        # Mon 3/30, Tue 3/31, Wed 4/1, Thu 4/2 = 4 trading days, Fri 4/3 holiday
        # So actually 4 days → "This week". Let's just verify it works.
        now = datetime(2026, 4, 4, 14, 0, 0, tzinfo=timezone.utc)  # Saturday after Good Friday
        s = get_market_status(now)
        assert s["market_status"] == "closed_weekend"
        assert s["last_trading_date"] == "2026-04-02"
        assert s["period_type"] == "week"  # 4 trading days that week

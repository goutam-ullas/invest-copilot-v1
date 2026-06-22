"""US market calendar — trading day detection, market status, period labels."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

_ET = ZoneInfo("America/New_York")
_MARKET_OPEN = time(9, 30)
_MARKET_CLOSE = time(16, 0)

_GOOD_FRIDAYS = frozenset([
    date(2025, 4, 18), date(2026, 4, 3), date(2027, 3, 26),
    date(2028, 4, 14), date(2029, 3, 30), date(2030, 4, 19),
])

_DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Return the nth occurrence of weekday (0=Mon) in the given month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    """Return the last occurrence of weekday (0=Mon) in the given month."""
    if month == 12:
        last_day = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(year, month + 1, 1) - timedelta(days=1)
    offset = (last_day.weekday() - weekday) % 7
    return last_day - timedelta(days=offset)


def _observed(d: date) -> date:
    """Apply observed-holiday rule: Sat→Fri, Sun→Mon."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _nyse_holidays(year: int) -> frozenset[date]:
    holidays = set()
    holidays.add(_observed(date(year, 1, 1)))
    holidays.add(_nth_weekday(year, 1, 0, 3))       # MLK: 3rd Monday Jan
    holidays.add(_nth_weekday(year, 2, 0, 3))       # Presidents: 3rd Monday Feb
    holidays.add(_last_weekday(year, 5, 0))          # Memorial: last Monday May
    holidays.add(date(year, 6, 19) if date(year, 6, 19).weekday() < 5
                 else _observed(date(year, 6, 19)))  # Juneteenth
    holidays.add(_observed(date(year, 7, 4)))        # Independence Day
    holidays.add(_nth_weekday(year, 9, 0, 1))        # Labor: 1st Monday Sep
    holidays.add(_nth_weekday(year, 11, 3, 4))       # Thanksgiving: 4th Thursday Nov
    holidays.add(_observed(date(year, 12, 25)))      # Christmas
    for gf in _GOOD_FRIDAYS:
        if gf.year == year:
            holidays.add(gf)
    return frozenset(holidays)


_holiday_cache: dict[int, frozenset[date]] = {}


def _get_holidays(year: int) -> frozenset[date]:
    if year not in _holiday_cache:
        _holiday_cache[year] = _nyse_holidays(year)
    return _holiday_cache[year]


def is_trading_day(d: date) -> bool:
    if d.weekday() >= 5:
        return False
    return d not in _get_holidays(d.year)


def last_trading_day(before: date | None = None) -> date:
    """Most recent trading day strictly before `before` (default: today ET)."""
    if before is None:
        before = datetime.now(_ET).date()
    d = before - timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def previous_week_last_close_date(reference: date) -> date:
    """Last trading day of the ISO week before the one containing `reference`."""
    iso_week_start = reference - timedelta(days=reference.weekday())  # Monday
    prev_week_end = iso_week_start - timedelta(days=1)  # Sunday of prior week
    # Walk back to the last trading day
    d = prev_week_end
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def _count_trading_days_this_week(today_et: date, last_trade: date) -> int:
    """Count completed trading days in the ISO week of last_trade."""
    week_start = last_trade - timedelta(days=last_trade.weekday())  # Monday
    count = 0
    d = week_start
    while d <= last_trade:
        if is_trading_day(d):
            count += 1
        d += timedelta(days=1)
    return count


def get_market_status(now_utc: datetime | None = None) -> dict:
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    now_et = now_utc.astimezone(_ET)
    today_et = now_et.date()
    t = now_et.time()

    trading_today = is_trading_day(today_et)

    if trading_today:
        if t < _MARKET_OPEN:
            status = "pre_market"
            is_open = False
        elif t >= _MARKET_CLOSE:
            status = "after_hours"
            is_open = False
        else:
            status = "open"
            is_open = True
        last_trade = today_et if t >= _MARKET_CLOSE else last_trading_day(today_et)
    else:
        is_open = False
        if today_et.weekday() >= 5:
            status = "closed_weekend"
        else:
            status = "closed_holiday"
        last_trade = last_trading_day(today_et)

    # Determine period label
    if is_open or (trading_today and t >= _MARKET_CLOSE):
        period_label = "Today"
        period_type = "today"
    else:
        # Count trading days completed in TODAY's ISO week
        this_week_start = today_et - timedelta(days=today_et.weekday())
        if last_trade < this_week_start:
            # The current week hasn't opened yet (weekend just ended, Monday
            # pre-market, or a holiday-shortened start). Nothing has traded since
            # last week, so show the *completed prior week* instead of flipping to
            # a single day's move the instant the ISO week rolls over. The figures
            # match what the weekend showed (only the label rolls "This week" ->
            # "Last week"); they stay stable from the last close until the next
            # session actually opens.
            period_label = "Last week"
            period_type = "week"
        else:
            week_days = _count_trading_days_this_week(today_et, last_trade)
            if week_days >= 2:
                period_label = "This week"
                period_type = "week"
            else:
                period_label = _DAY_NAMES[last_trade.weekday()]
                period_type = "last_day"

    return {
        "is_trading_day": trading_today,
        "is_market_open": is_open,
        "market_status": status,
        "last_trading_date": last_trade.isoformat(),
        "period_label": period_label,
        "period_type": period_type,
    }

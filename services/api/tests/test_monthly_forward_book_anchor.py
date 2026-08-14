from datetime import date

from scripts.run_monthly_forward_book import _equity_anchor_for_utc_day


def test_equity_anchor_uses_supplied_utc_day_without_future_grid_date():
    assert _equity_anchor_for_utc_day(date(2026, 8, 1)) == "2026-07-02"
    assert _equity_anchor_for_utc_day(date(2026, 8, 2)) == "2026-08-02"
    assert _equity_anchor_for_utc_day(date(2027, 1, 1)) == "2026-12-02"

"""Unit tests for the earnings reported_at matcher.

Covers the two `period_end` semantics in earnings_actuals and the
EPS-primary / date-window-fallback strategy.
"""
from datetime import date

from scripts.backfill_earnings_reported_at import _match_report_date, _eps_close


def _d(s: str) -> date:
    y, m, dd = (int(x) for x in s.split("-"))
    return date(y, m, dd)


def test_calendar_quarter_end_matches_forward_report():
    # finnhub-style row: period_end is a true quarter-end; the real report
    # lands ~30 days later and EPS agrees.
    fmp = [(_d("2026-02-05"), 1.24), (_d("2025-10-30"), 0.80)]
    rd, eps_ok = _match_report_date(_d("2025-12-31"), fmp, 1.24)
    assert rd == _d("2026-02-05")
    assert eps_ok is True


def test_fmp_report_date_row_matches_exactly():
    # fmp-style row: period_end already holds the report date (delta 0).
    fmp = [(_d("2026-01-29"), 2.85), (_d("2025-10-30"), 1.85)]
    rd, eps_ok = _match_report_date(_d("2026-01-29"), fmp, 2.85)
    assert rd == _d("2026-01-29")
    assert eps_ok is True


def test_fiscal_offset_eps_primary_beats_date_window():
    # NVDA-style: calendar-rounded period_end (2025-12-31) for a quarter that
    # actually reported BEFORE that label (2025-11-19, eps 1.30). A naive
    # forward date-window would wrongly grab the next report (2026-02-25,
    # eps 1.62); EPS-primary correctly picks 2025-11-19.
    fmp = [(_d("2026-02-25"), 1.62), (_d("2025-11-19"), 1.30), (_d("2025-08-27"), 1.05)]
    rd, eps_ok = _match_report_date(_d("2025-12-31"), fmp, 1.30)
    assert rd == _d("2025-11-19")
    assert eps_ok is True


def test_eps_basis_mismatch_still_matches_correct_date():
    # JPM-style: stored eps 5.23 (one basis) vs the correct report's FMP
    # epsActual 4.63 (another basis). The prior quarter (eps 5.07) is
    # coincidentally within 5% of 5.23 — but it sits ~-78d away, outside the
    # back-window, so it can't divert the match. Closest-to-period_end wins
    # (+13d), and the EPS disagreement is flagged but not used to filter.
    fmp = [(_d("2026-01-13"), 4.63), (_d("2025-10-14"), 5.07)]
    rd, eps_ok = _match_report_date(_d("2025-12-31"), fmp, 5.23)
    assert rd == _d("2026-01-13")
    assert eps_ok is False


def test_no_eps_uses_date_window():
    fmp = [(_d("2026-02-05"), None), (_d("2025-10-30"), None)]
    rd, eps_ok = _match_report_date(_d("2025-12-31"), fmp, None)
    assert rd == _d("2026-02-05")
    assert eps_ok is None


def test_out_of_window_returns_none():
    # Only candidate is the prior quarter's report (~-90d), outside the
    # date-window slack, and no EPS to rescue it.
    fmp = [(_d("2025-09-30"), None)]
    rd, eps_ok = _match_report_date(_d("2025-12-31"), fmp, None)
    assert rd is None


def test_eps_close_tolerance():
    assert _eps_close(2.84, 2.85) is True       # rounding/basis noise
    assert _eps_close(1.30, 1.62) is False       # different quarters
    assert _eps_close(None, 1.0) is False

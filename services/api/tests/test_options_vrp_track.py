"""Forward VRP paper track — pure date/cycle helpers (no S3, no DB). See app/evals/options_vrp_track.py."""
from datetime import date

from app.evals import options_vrp_track as vrp


def test_third_friday_known_values():
    assert vrp._third_friday(2026, 1) == date(2026, 1, 16)   # 3rd Friday of Jan 2026
    assert vrp._third_friday(2026, 7) == date(2026, 7, 17)
    assert vrp._third_friday(2024, 8) == date(2024, 8, 16)


def test_latest_third_friday_is_on_or_before_ref():
    # ref after this month's 3rd Friday -> that Friday
    assert vrp._latest_third_friday(date(2026, 7, 28)) == date(2026, 7, 17)
    # ref before this month's 3rd Friday -> previous month's
    assert vrp._latest_third_friday(date(2026, 7, 5)) == date(2026, 6, 19)
    # January wrap -> previous December
    assert vrp._latest_third_friday(date(2026, 1, 3)) == date(2025, 12, 19)


def test_next_third_friday_is_the_following_cycle():
    assert vrp._next_third_friday(date(2026, 7, 17)) == date(2026, 8, 21)
    assert vrp._next_third_friday(date(2026, 12, 18)) == date(2027, 1, 15)   # year wrap


def test_entry_before_expiry_and_about_a_month():
    entry = vrp._latest_third_friday(date(2026, 7, 28))
    expiry = vrp._next_third_friday(entry)
    assert entry < expiry
    assert 25 <= (expiry - entry).days <= 36        # ~monthly cycle


def test_backtest_guards_on_thin_track(monkeypatch):
    monkeypatch.setattr(vrp, "net_return_series", lambda **k: {"2026-07": 0.01})
    r = vrp.backtest()
    assert r["ok"] is False and "too_few" in r["error"]   # accumulates forward; not judged early

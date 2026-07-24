"""Event-driven PEAD pod signal — PIT + decay + windowing (SQLite, no monkeypatch needed: event_score takes conn).
See app/evals/event_pod.py."""
import pytest
from sqlalchemy import create_engine, text

from app.evals import event_pod as ep


@pytest.fixture
def conn():
    e = create_engine("sqlite://")
    c = e.connect()
    c.execute(text("CREATE TABLE earnings_actuals (symbol TEXT, period_end TEXT, surprise_pct REAL, "
                   "actual_eps REAL, estimated_eps REAL, reported_at TEXT)"))
    c.execute(text("CREATE TABLE sharadar_sep (ticker TEXT, date TEXT, closeadj REAL)"))  # for _price_asof
    c.commit()
    yield c
    c.close()


def _price(c, sym, d, px):
    c.execute(text("INSERT INTO sharadar_sep (ticker, date, closeadj) VALUES (:t,:d,:p)"),
              {"t": sym, "d": d, "p": px})
    c.commit()


def _add(c, sym, reported_at, surprise_pct=None, actual=None, est=None, period_end="2026-06-30"):
    c.execute(text("INSERT INTO earnings_actuals (symbol, period_end, surprise_pct, actual_eps, estimated_eps, "
                   "reported_at) VALUES (:s,:pe,:sp,:a,:e,:r)"),
              {"s": sym, "pe": period_end, "sp": surprise_pct, "a": actual, "e": est, "r": reported_at})
    c.commit()


def test_recent_beat_is_positive_and_decayed(conn):
    _add(conn, "AAA", "2026-07-01", surprise_pct=8.0)         # reported 21d before the anchor
    v = ep.event_score(conn, "AAA", "2026-07-22", drift_window_days=90)
    assert v is not None and v > 0, "a recent beat drifts up (positive)"
    # decay: 21/90 elapsed -> weight ~0.767 -> score ~ 8*0.767
    assert abs(v - 8.0 * (1 - 21 / 90)) < 1e-6


def test_recent_miss_is_negative(conn):
    _add(conn, "BBB", "2026-07-10", surprise_pct=-12.0)
    v = ep.event_score(conn, "BBB", "2026-07-22")
    assert v is not None and v < 0


def test_out_of_window_returns_none(conn):
    _add(conn, "CCC", "2026-01-01", surprise_pct=20.0)        # ~200d before anchor, outside 90d window
    assert ep.event_score(conn, "CCC", "2026-07-22", drift_window_days=90) is None


def test_pit_ignores_future_reports(conn):
    _add(conn, "DDD", "2026-08-15", surprise_pct=30.0)        # reported AFTER the anchor
    assert ep.event_score(conn, "DDD", "2026-07-22") is None, "must not use an earnings report after the anchor"


def test_fresher_report_has_larger_weight(conn):
    _add(conn, "E1", "2026-07-20", surprise_pct=10.0)         # 2d ago
    _add(conn, "E2", "2026-05-01", surprise_pct=10.0)         # ~82d ago (near window edge)
    v_fresh = ep.event_score(conn, "E1", "2026-07-22")
    v_stale = ep.event_score(conn, "E2", "2026-07-22")
    assert v_fresh > v_stale > 0, "same surprise, fresher report drifts more"


def test_derives_surprise_when_pct_missing(conn):
    _add(conn, "FFF", "2026-07-05", surprise_pct=None, actual=1.10, est=1.00)  # +10% derived
    v = ep.event_score(conn, "FFF", "2026-07-22")
    assert v is not None and v > 0


def test_surprise_capped(conn):
    _add(conn, "GGG", "2026-07-22", surprise_pct=500.0)       # tiny-EPS blowout, reported same day (decay~1)
    v = ep.event_score(conn, "GGG", "2026-07-22", surprise_cap=50.0)
    assert v is not None and v <= 50.0 + 1e-9, "huge surprises winsorized to the cap"


def test_reaction_positive_jump(conn):
    _add(conn, "AAA", "2026-07-05", surprise_pct=5.0)   # reported 2026-07-05
    _price(conn, "AAA", "2026-07-04", 100.0)            # close before
    _price(conn, "AAA", "2026-07-07", 110.0)            # close report+2 -> +10% jump
    v = ep.announcement_reaction(conn, "AAA", "2026-07-22", pre_days=1, post_days=2)
    assert v is not None and v > 0, "a positive announcement jump drifts up"
    assert abs(v - 0.10 * (1 - 17 / 90)) < 1e-6         # +10% reaction, 17d decay


def test_reaction_pit_guard_drops_unobserved_window(conn):
    _add(conn, "BBB", "2026-07-20", surprise_pct=5.0)   # reported 2 days before the anchor
    _price(conn, "BBB", "2026-07-19", 100.0)
    _price(conn, "BBB", "2026-07-25", 120.0)            # report+2 = 2026-07-22 == anchor? guard is strict >
    # anchor 2026-07-21 -> report(07-20)+2 = 07-22 > 07-21 -> window not fully observed -> None (no look-ahead)
    assert ep.announcement_reaction(conn, "BBB", "2026-07-21", post_days=2) is None


def test_reaction_none_when_no_prices(conn):
    _add(conn, "CCC", "2026-07-05", surprise_pct=5.0)   # earnings but no price rows
    assert ep.announcement_reaction(conn, "CCC", "2026-07-22") is None


def test_event_scores_drops_none(conn):
    _add(conn, "H1", "2026-07-10", surprise_pct=5.0)
    _add(conn, "H2", "2026-01-01", surprise_pct=5.0)          # out of window -> dropped
    sc = ep.event_scores(conn, "2026-07-22", ["H1", "H2", "H3"])
    assert "H1" in sc and "H2" not in sc and "H3" not in sc

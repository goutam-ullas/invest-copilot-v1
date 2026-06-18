# tests/test_earnings_recap.py
"""Tests for earnings_engine.get_earnings_recap — post-earnings recap pairing
the latest report with Dawo's pre-earnings view + guidance credibility."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
import app.engines.earnings_engine as ee


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
              symbol TEXT, region TEXT, view TEXT, conviction REAL,
              run_ts TEXT, model_version TEXT
            )
        """))
        conn.commit()
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: eng)
    return eng


def _d(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")


def _seed_report(conn, sym, reported_days_ago, actual, est, surprise_pct, sdir):
    conn.execute(text("""
        INSERT INTO earnings_actuals (symbol, period_end, actual_eps, estimated_eps, surprise_pct, surprise_dir, reported_at)
        VALUES (:s, :pe, :a, :e, :sp, :sd, :ra)
    """), {"s": sym, "pe": _d(reported_days_ago + 5), "a": actual, "e": est, "sp": surprise_pct, "sd": sdir, "ra": _d(reported_days_ago)})


def _seed_view(conn, sym, view, conv, days_ago):
    conn.execute(text("""
        INSERT INTO analyst_research (symbol, region, view, conviction, run_ts, model_version)
        VALUES (:s, 'us', :v, :c, :ts, 'lead_analyst:v1')
    """), {"s": sym, "v": view, "c": conv, "ts": _d(days_ago)})


def test_recap_beat_with_pre_and_post_view(db_engine):
    with db_engine.connect() as conn:
        _seed_report(conn, "NVDA", reported_days_ago=10, actual=2.5, est=2.2, surprise_pct=13.6, sdir="beat")
        _seed_view(conn, "NVDA", "POSITIVE", 72, days_ago=15)   # pre-earnings (before report)
        _seed_view(conn, "NVDA", "POSITIVE", 80, days_ago=2)    # current (after report)
        conn.commit()
    r = ee.get_earnings_recap("nvda")
    assert r is not None
    assert r["surprise_dir"] == "beat" and r["surprise_pct"] == 13.6
    assert r["pre_view"] == "POSITIVE" and r["pre_conviction"] == 72
    assert r["now_view"] == "POSITIVE" and r["now_conviction"] == 80
    assert r["view_changed"] is False
    assert r["reported_at"] == (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")


def test_recap_view_changed(db_engine):
    with db_engine.connect() as conn:
        _seed_report(conn, "TSLA", reported_days_ago=8, actual=0.5, est=0.9, surprise_pct=-44.0, sdir="miss")
        _seed_view(conn, "TSLA", "NEUTRAL", 55, days_ago=12)
        _seed_view(conn, "TSLA", "NEGATIVE", 40, days_ago=1)
        conn.commit()
    r = ee.get_earnings_recap("TSLA")
    assert r["surprise_dir"] == "miss"
    assert r["pre_view"] == "NEUTRAL" and r["now_view"] == "NEGATIVE"
    assert r["view_changed"] is True


def test_recap_none_when_no_recent_report(db_engine):
    with db_engine.connect() as conn:
        _seed_report(conn, "OLD", reported_days_ago=400, actual=1.0, est=1.0, surprise_pct=0.0, sdir="in_line")
        conn.commit()
    assert ee.get_earnings_recap("OLD") is None  # outside the ~120d window


def test_recap_disabled(db_engine, monkeypatch):
    monkeypatch.setattr(ee, "EARNINGS_SEASON_MODE_ENABLED", False)
    assert ee.get_earnings_recap("NVDA") is None


def test_recap_no_symbol(db_engine):
    assert ee.get_earnings_recap("") is None


def test_recap_report_without_view(db_engine):
    """Report exists but no analyst_research view → recap still returns, view fields None."""
    with db_engine.connect() as conn:
        _seed_report(conn, "ZZZ", reported_days_ago=5, actual=1.0, est=0.95, surprise_pct=5.3, sdir="beat")
        conn.commit()
    r = ee.get_earnings_recap("ZZZ")
    assert r is not None and r["surprise_dir"] == "beat"
    assert r["pre_view"] is None and r["now_view"] is None and r["view_changed"] is False

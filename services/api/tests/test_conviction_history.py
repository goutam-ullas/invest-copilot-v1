# tests/test_conviction_history.py
"""Tests for GET /engines/analyst/history/{symbol} — the conviction timeline.
Calls the route function directly against a seeded SQLite DB (analyst_research
is created here since it lives outside the migration set)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
              symbol TEXT, region TEXT, view TEXT, conviction REAL,
              upside_pct REAL, run_ts TEXT, model_version TEXT
            )
        """))
        conn.commit()
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def _seed(conn, rows):
    for view, conv, ups, ts in rows:
        conn.execute(text(
            "INSERT INTO analyst_research (symbol, region, view, conviction, upside_pct, run_ts, model_version) "
            "VALUES ('TSLA','us',:v,:c,:u,:ts,'lead_analyst:v1')"
        ), {"v": view, "c": conv, "u": ups, "ts": ts})
    conn.commit()


def _d(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")


def test_history_timeline_shape_and_changes(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, [
            ("NEGATIVE", 40, 0.05, _d(0)),    # newest
            ("NEUTRAL", 55, 0.12, _d(30)),
            ("POSITIVE", 75, 0.28, _d(60)),   # oldest tracked
        ])
    from app.routes.engines import analyst_conviction_history
    res = analyst_conviction_history(symbol="tsla", region="us", limit=12, user_id="u1")
    assert res["symbol"] == "TSLA"
    assert res["count"] == 3
    pts = res["points"]
    # newest-first
    assert pts[0]["view"] == "NEGATIVE" and pts[0]["conviction"] == 40
    # step 0 vs older(NEUTRAL,55): verdict change + conviction -15
    assert pts[0]["change"]["view_changed"] is True
    assert pts[0]["change"]["view_prev"] == "NEUTRAL"
    assert pts[0]["change"]["conviction_delta"] == -15
    assert pts[0]["trigger_reason"].startswith("Verdict NEUTRAL → NEGATIVE")
    # oldest has no older row → first tracked
    assert pts[-1]["change"] is None
    assert pts[-1]["trigger_reason"] == "First tracked view"


def test_history_conviction_only_move(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, [
            ("POSITIVE", 82, 0.30, _d(0)),
            ("POSITIVE", 70, 0.22, _d(20)),
        ])
    from app.routes.engines import analyst_conviction_history
    res = analyst_conviction_history(symbol="TSLA", region=None, limit=12, user_id="u1")
    p0 = res["points"][0]
    assert p0["change"]["view_changed"] is False
    assert p0["change"]["conviction_delta"] == 12
    assert p0["trigger_reason"] == "Conviction +12"


def test_history_earnings_proximity(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, [
            ("NEGATIVE", 45, 0.04, _d(1)),
            ("POSITIVE", 72, 0.25, _d(40)),
        ])
        # An earnings report 3 days before the latest run → "around earnings".
        conn.execute(text(
            "INSERT INTO earnings_actuals (symbol, period_end, actual_eps, estimated_eps, surprise_pct, surprise_dir, reported_at) "
            "VALUES ('TSLA',:pe, 1.0, 1.2, -16.0, 'miss', :ra)"
        ), {"pe": _d(60), "ra": _d(4)})
        conn.commit()
    from app.routes.engines import analyst_conviction_history
    res = analyst_conviction_history(symbol="TSLA", region="us", limit=12, user_id="u1")
    assert "around earnings" in res["points"][0]["trigger_reason"]


def test_history_collapses_same_day_reruns(db_engine):
    """Multiple runs on one day collapse to the day's LAST view (no intra-day
    flapping in the timeline)."""
    day = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")
    prior_day = (datetime.now(timezone.utc) - timedelta(days=22)).strftime("%Y-%m-%d")
    with db_engine.connect() as conn:
        # Three runs on the SAME calendar day (flapping); the day's latest
        # (14:45) is POSITIVE@80 and must be the one that survives.
        for view, conv, hhmm in [("NEGATIVE", 50, "09:00:00"), ("NEUTRAL", 60, "11:30:00"), ("POSITIVE", 80, "14:45:00")]:
            conn.execute(text(
                "INSERT INTO analyst_research (symbol, region, view, conviction, upside_pct, run_ts, model_version) "
                "VALUES ('TSLA','us',:v,:c,0.2,:ts,'lead_analyst:v1')"
            ), {"v": view, "c": conv, "ts": f"{day} {hhmm}"})
        conn.execute(text(
            "INSERT INTO analyst_research (symbol, region, view, conviction, upside_pct, run_ts, model_version) "
            "VALUES ('TSLA','us','NEUTRAL',55,0.1,:ts,'lead_analyst:v1')"
        ), {"ts": f"{prior_day} 12:00:00"})
        conn.commit()
    from app.routes.engines import analyst_conviction_history
    res = analyst_conviction_history(symbol="TSLA", region="us", limit=12, user_id="u1")
    # One point per day → 2 points, today's = the latest same-day run.
    assert res["count"] == 2
    assert res["points"][0]["view"] == "POSITIVE" and res["points"][0]["conviction"] == 80


def test_history_empty_safe(db_engine):
    from app.routes.engines import analyst_conviction_history
    res = analyst_conviction_history(symbol="NONE", region="us", limit=12, user_id="u1")
    assert res["count"] == 0 and res["points"] == []

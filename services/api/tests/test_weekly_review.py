# tests/test_weekly_review.py
"""Tests for the weekly week-in-review (brief_synthesis.generate_weekly_review
+ the week helpers). LLM + cross-engine assembly are mocked; the SQL helpers
run against a seeded SQLite DB."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
import app.engines.brief_synthesis as bs


@pytest.fixture(autouse=True)
def _clear_cache():
    bs._week_note_cache.clear()
    yield
    bs._week_note_cache.clear()


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    # analyst_research is created outside the migration set (Postgres-side) —
    # create a minimal version so the verdict-change helper can be tested.
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
              symbol TEXT, view TEXT, conviction REAL,
              run_ts TEXT, model_version TEXT
            )
        """))
        conn.commit()
    return eng


_NOW = datetime.now(timezone.utc)
_CUTOFF = (_NOW - timedelta(days=7)).strftime("%Y-%m-%d")
_LATEST = _NOW.strftime("%Y-%m-%d")
_PRIOR = (_NOW - timedelta(days=10)).strftime("%Y-%m-%d")  # before cutoff


def test_week_movers(db_engine):
    with db_engine.connect() as conn:
        for ts, close in [(_LATEST, 110.0), (_PRIOR, 100.0)]:
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
                "VALUES ('GOOGL','us',:ts,:c,1000000)"
            ), {"ts": ts, "c": close})
        conn.commit()
        movers = bs._week_movers(conn, ["GOOGL"], _CUTOFF)
    assert movers == [{"symbol": "GOOGL", "change_pct": 10.0}]


def test_week_verdict_changes(db_engine):
    with db_engine.connect() as conn:
        for view, conv, ts in [("NEGATIVE", 40, _LATEST), ("POSITIVE", 70, _PRIOR)]:
            conn.execute(text(
                "INSERT INTO analyst_research (symbol, view, conviction, run_ts, model_version) "
                "VALUES ('GOOGL',:v,:c,:ts,'lead_analyst:v1')"
            ), {"v": view, "c": conv, "ts": ts})
        conn.commit()
        changes = bs._week_verdict_changes(conn, ["GOOGL"], _CUTOFF)
    assert len(changes) == 1
    ch = changes[0]
    assert ch["view_now"] == "NEGATIVE" and ch["view_prior"] == "POSITIVE"
    assert ch["conviction_delta"] == -30


def test_week_verdict_no_change_skipped(db_engine):
    """Same view + tiny conviction move (<5) → not reported."""
    with db_engine.connect() as conn:
        for conv, ts in [(72, _LATEST), (70, _PRIOR)]:
            conn.execute(text(
                "INSERT INTO analyst_research (symbol, view, conviction, run_ts, model_version) "
                "VALUES ('MSFT','NEUTRAL',:c,:ts,'lead_analyst:v1')"
            ), {"c": conv, "ts": ts})
        conn.commit()
        changes = bs._week_verdict_changes(conn, ["MSFT"], _CUTOFF)
    assert changes == []


def test_week_reported(db_engine):
    with db_engine.connect() as conn:
        # period_end is the (older) fiscal-quarter end; reported_at is the
        # in-window announcement date the helper now filters on.
        conn.execute(text(
            "INSERT INTO earnings_actuals (symbol, period_end, actual_eps, estimated_eps, surprise_pct, surprise_dir, reported_at) "
            "VALUES ('AAPL',:pe, 2.10, 1.95, 7.7, 'beat', :ra)"
        ), {"pe": _PRIOR, "ra": _LATEST})
        conn.commit()
        rep = bs._week_reported(conn, ["AAPL"], _CUTOFF)
    assert len(rep) == 1 and rep[0]["symbol"] == "AAPL" and rep[0]["surprise_dir"] == "beat"


def test_helpers_safe_when_table_absent(tmp_path):
    """No analyst_research / no prices → helpers return [] (never raise)."""
    eng = create_engine(f"sqlite:///{tmp_path/'bare.db'}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        assert bs._week_verdict_changes(conn, ["X"], _CUTOFF) == []
        assert bs._week_movers(conn, ["X"], _CUTOFF) == []


# ── generate_weekly_review (mocked assembler + LLM) ──

_VALID_RAW = {
    "headline": "Your week was the AI-capex repricing",
    "market_take": "The Fed turned hawkish and your growth-heavy book wore it — the week's drawdown was your factor tilt, not the tape.",
    "portfolio_read": "TSM and GOOGL led the weekly decline while META held; the AI-infra cluster moved together.",
    "stock_notes": [
        {"symbol": "TSM", "body": "Down 6% on the week after the price-hike signal; the bottleneck thesis still holds."},
    ],
    "idea_pitch": {},
    "watch_items": [
        {"symbol": "MSFT", "body": "Azure growth next week is the number that resolves the bull/bear divide."},
    ],
}


def test_weekly_disabled(monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "WEEKLY_REVIEW_ENABLED", False)
    res = bs.generate_weekly_review("u1")
    assert res["ok"] is False and res["reason"] == "feature_disabled"


def test_weekly_no_positions(monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "WEEKLY_REVIEW_ENABLED", True)
    monkeypatch.setattr(bs, "_assemble_week_context", lambda uid: None)
    res = bs.generate_weekly_review("u-empty")
    assert res["ok"] is False and res["reason"] == "no_positions"


def test_weekly_happy_and_cache(monkeypatch):
    monkeypatch.setattr(bs, "BRIEF_SYNTHESIS_ENABLED", True)
    monkeypatch.setattr(bs, "WEEKLY_REVIEW_ENABLED", True)
    monkeypatch.setattr(bs, "_assemble_week_context", lambda uid: ("CTX", {"insight_by_symbol": {}}))
    calls = {"n": 0}

    def _fake(**kw):
        calls["n"] += 1
        return _VALID_RAW

    monkeypatch.setattr("app.integrations.openai_llm._call_claude", _fake)
    res = bs.generate_weekly_review("u2")
    assert res["ok"] is True
    assert res["narrative"]["is_weekly"] is True
    assert res["narrative"]["headline"].startswith("Your week")
    # second call served from the per-week cache (no second LLM call)
    res2 = bs.generate_weekly_review("u2")
    assert res2.get("cached") is True
    assert calls["n"] == 1

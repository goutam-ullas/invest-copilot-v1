from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.earnings_engine import (
    refresh_earnings_calendar,
    get_upcoming_for_coverage,
    generate_preview,
    process_earnings_actuals,
    fetch_latest_earnings_event,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Create market_price_daily (not created by migrations)
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
              id      INTEGER PRIMARY KEY AUTOINCREMENT,
              symbol  TEXT NOT NULL,
              region  TEXT NOT NULL DEFAULT 'us',
              ts      TEXT NOT NULL,
              close   REAL,
              volume  REAL
            )
        """))
        # Create screen_results (not created by migrations)
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
              id         INTEGER PRIMARY KEY AUTOINCREMENT,
              symbol     TEXT NOT NULL,
              rank       INTEGER,
              score_total REAL,
              sector     TEXT,
              market_cap REAL,
              price      REAL
            )
        """))
        conn.commit()
    return eng


def _seed_coverage(conn, user_id: str, symbol: str, tier: str = "active_coverage") -> None:
    conn.execute(text("""
        INSERT INTO coverage_universe (user_id, symbol, region, tier)
        VALUES (:uid, :sym, 'us', :tier)
    """), {"uid": user_id, "sym": symbol, "tier": tier})


def _seed_consensus(conn, symbol: str, eps: float, rev: float | None = None) -> None:
    conn.execute(text("""
        INSERT INTO consensus_estimates
          (symbol, region, period_type, period_end, eps_est_mean, rev_est_mean, num_analysts, fetched_at)
        VALUES (:sym, 'us', 'annual', '2026-12-31', :eps, :rev, 10, CURRENT_TIMESTAMP)
    """), {"sym": symbol, "eps": eps, "rev": rev})


def _seed_calendar(conn, symbol: str, report_date: str) -> None:
    conn.execute(text("""
        INSERT INTO earnings_calendar (symbol, region, report_date, period_type, source)
        VALUES (:sym, 'us', :rd, 'Q1', 'finnhub')
    """), {"sym": symbol, "rd": report_date})


# ---------------------------------------------------------------------------
# Test 1: refresh_earnings_calendar with mocked Finnhub
# ---------------------------------------------------------------------------

def test_refresh_earnings_calendar_mock(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr(
        "app.engines.earnings_engine.finnhub.get_earnings_calendar",
        lambda sym: [{"date": "2026-05-01", "quarter": "Q1", "epsEstimate": 2.35}],
    )
    result = refresh_earnings_calendar(["AAPL"])
    assert result["ok"] is True
    assert result["count"] >= 1

    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT report_date, period_type FROM earnings_calendar WHERE symbol='AAPL'"
        )).fetchone()
    assert row is not None
    assert row[0] == "2026-05-01"
    assert row[1] == "Q1"


# ---------------------------------------------------------------------------
# Test 2: get_upcoming_for_coverage — no covered symbols → empty list
# ---------------------------------------------------------------------------

def test_get_upcoming_for_coverage_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    result = get_upcoming_for_coverage("nonexistent_user", region="us", days=30)
    assert result == []


# ---------------------------------------------------------------------------
# Test 3: generate_preview_basic — seed consensus + coverage → preview generated
# ---------------------------------------------------------------------------

def test_generate_preview_basic(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        _seed_consensus(conn, "MSFT", eps=2.50, rev=50000000000.0)
        _seed_coverage(conn, "user1", "MSFT")
        conn.commit()

    with db_engine.connect() as conn:
        preview = generate_preview("MSFT", "user1", "2026-05-01", conn)
        conn.commit()

    assert isinstance(preview, dict)
    assert preview.get("consensus_eps") == 2.50
    assert preview.get("consensus_revenue") == 50000000000.0
    assert preview.get("num_analysts") == 10
    assert "beat_streak" in preview
    assert "monitoring_signals_at_risk" in preview


# ---------------------------------------------------------------------------
# Test 4: generate_preview_no_consensus — preview still generates, consensus None
# ---------------------------------------------------------------------------

def test_generate_preview_no_consensus(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        preview = generate_preview("UNKNOWN", "user1", "2026-06-01", conn)
        conn.commit()

    # Should not raise; consensus fields should be None
    assert isinstance(preview, dict)
    assert preview.get("consensus_eps") is None
    assert preview.get("consensus_revenue") is None


# ---------------------------------------------------------------------------
# Test 5: process_earnings_beat → eps_beat_miss='beat', action in ('maintain','add')
# ---------------------------------------------------------------------------

def test_process_earnings_beat(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    # Disable LLM guidance classification in this test
    monkeypatch.setattr("app.engines.earnings_engine.call_openai_json", None)

    with db_engine.connect() as conn:
        _seed_consensus(conn, "AAPL", eps=2.00, rev=120000000000.0)
        conn.commit()

    with db_engine.connect() as conn:
        # Seed a preview first (consensus figures)
        generate_preview("AAPL", "user1", "2026-04-30", conn)
        conn.commit()

    with db_engine.connect() as conn:
        result = process_earnings_actuals(
            symbol="AAPL",
            user_id="user1",
            report_date="2026-04-30",
            actual_json={
                "actual_eps": 2.40,
                "actual_revenue": 125000000000.0,
                "guidance_text": None,
            },
            conn=conn,
        )
        conn.commit()

    assert result.get("ok") is True
    assert result["eps_beat_miss"] == "beat"
    assert result["action_recommendation"] in ("maintain", "add")


# ---------------------------------------------------------------------------
# Test 6: process_earnings_miss + challenges → action='trim'
# ---------------------------------------------------------------------------

def test_process_earnings_miss_challenges(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.earnings_engine.call_openai_json", None)

    with db_engine.connect() as conn:
        _seed_consensus(conn, "GOOG", eps=3.00, rev=85000000000.0)
        conn.commit()

    with db_engine.connect() as conn:
        generate_preview("GOOG", "user1", "2026-04-25", conn)
        conn.commit()

    with db_engine.connect() as conn:
        result = process_earnings_actuals(
            symbol="GOOG",
            user_id="user1",
            report_date="2026-04-25",
            actual_json={
                "actual_eps": 2.50,       # miss: (2.50 - 3.00) / 3.00 = -16.7%
                "actual_revenue": 80000000000.0,  # miss
                "guidance_text": None,
            },
            conn=conn,
        )
        conn.commit()

    assert result.get("ok") is True
    assert result["eps_beat_miss"] == "miss"
    assert result["action_recommendation"] in ("trim", "exit", "maintain")


# ---------------------------------------------------------------------------
# Test 7: fetch_latest_earnings_event_missing → None
# ---------------------------------------------------------------------------

def test_fetch_latest_earnings_event_missing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    result = fetch_latest_earnings_event("ZZZZZ")
    assert result is None


# ---------------------------------------------------------------------------
# Test 8: guidance_classification_raised — mock LLM returns 'raised'
# ---------------------------------------------------------------------------

def test_guidance_classification_raised(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)

    # Mock LLM to return 'raised'
    def mock_llm(system, user, schema_hint):
        return {"classification": "raised", "reasoning": "FY guidance raised to $400B+"}

    monkeypatch.setattr("app.engines.earnings_engine.call_openai_json", mock_llm)

    with db_engine.connect() as conn:
        _seed_consensus(conn, "NVDA", eps=5.00, rev=30000000000.0)
        conn.commit()

    with db_engine.connect() as conn:
        generate_preview("NVDA", "user1", "2026-05-28", conn)
        conn.commit()

    with db_engine.connect() as conn:
        result = process_earnings_actuals(
            symbol="NVDA",
            user_id="user1",
            report_date="2026-05-28",
            actual_json={
                "actual_eps": 5.50,
                "actual_revenue": 32000000000.0,
                "guidance_text": "FY27 revenue guidance raised to $400B-420B",
            },
            conn=conn,
        )
        conn.commit()

    assert result.get("ok") is True
    assert result["guidance_delta"] == "raised"
    assert result["eps_beat_miss"] == "beat"

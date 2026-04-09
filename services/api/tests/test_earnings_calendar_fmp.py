# tests/test_earnings_calendar_fmp.py
"""Tests for FMP-based earnings calendar refresh."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ── FMP earnings calendar tests ──


def test_fmp_earnings_calendar_batch(db_engine, monkeypatch):
    """FMP batch calendar: fetches and upserts multiple symbols."""
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.earnings_engine.EARNINGS_ENGINE_ENABLED", True)
    monkeypatch.setattr("app.engines.earnings_engine.EARNINGS_CALENDAR_SOURCE", "fmp")

    # Mock FMP batch response
    monkeypatch.setattr("app.engines.earnings_engine.fmp_client.get_earnings_calendar",
        lambda from_date, to_date: [
            {"symbol": "AAPL", "date": "2026-04-25", "eps": None, "epsEstimated": 1.52,
             "revenue": None, "revenueEstimated": 94200000000, "fiscalDateEnding": "2026-03-31"},
            {"symbol": "MSFT", "date": "2026-04-22", "eps": None, "epsEstimated": 3.12,
             "revenue": None, "revenueEstimated": 65700000000, "fiscalDateEnding": "2026-03-31"},
            {"symbol": "TSLA", "date": "2026-04-20", "eps": None, "epsEstimated": 0.68,
             "revenue": None, "revenueEstimated": 25800000000, "fiscalDateEnding": "2026-03-31"},
        ]
    )

    # Finnhub should not be called
    finnhub_called = []
    monkeypatch.setattr("app.engines.earnings_engine.finnhub.get_earnings_calendar",
        lambda sym: finnhub_called.append(sym) or [])

    from app.engines.earnings_engine import refresh_earnings_calendar
    result = refresh_earnings_calendar(["AAPL", "MSFT"], region="us")

    assert result["ok"] is True
    assert result["count"] == 2  # only AAPL and MSFT (not TSLA)
    assert result.get("source") == "fmp"
    assert len(finnhub_called) == 0

    # Verify rows in DB
    with db_engine.connect() as conn:
        rows = conn.execute(text("SELECT symbol, report_date, source FROM earnings_calendar")).fetchall()
    syms = {r[0] for r in rows}
    assert "AAPL" in syms
    assert "MSFT" in syms
    assert all(r[2] == "fmp" for r in rows)


def test_fmp_earnings_calendar_filters_symbols(db_engine, monkeypatch):
    """FMP batch returns many symbols but only requested ones are upserted."""
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.earnings_engine.EARNINGS_ENGINE_ENABLED", True)
    monkeypatch.setattr("app.engines.earnings_engine.EARNINGS_CALENDAR_SOURCE", "fmp")

    monkeypatch.setattr("app.engines.earnings_engine.fmp_client.get_earnings_calendar",
        lambda from_date, to_date: [
            {"symbol": "AAPL", "date": "2026-04-25", "fiscalDateEnding": "2026-03-31"},
            {"symbol": "GOOG", "date": "2026-04-28", "fiscalDateEnding": "2026-03-31"},
            {"symbol": "AMZN", "date": "2026-04-30", "fiscalDateEnding": "2026-03-31"},
        ]
    )

    from app.engines.earnings_engine import refresh_earnings_calendar
    result = refresh_earnings_calendar(["AAPL"], region="us")

    assert result["ok"] is True
    assert result["count"] == 1  # only AAPL

    with db_engine.connect() as conn:
        rows = conn.execute(text("SELECT symbol FROM earnings_calendar")).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "AAPL"


def test_fmp_earnings_calendar_empty_response(db_engine, monkeypatch):
    """FMP returns empty → falls through to Finnhub."""
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.earnings_engine.EARNINGS_ENGINE_ENABLED", True)
    monkeypatch.setattr("app.engines.earnings_engine.EARNINGS_CALENDAR_SOURCE", "fmp")

    monkeypatch.setattr("app.engines.earnings_engine.fmp_client.get_earnings_calendar",
        lambda from_date, to_date: [])

    # Finnhub is called as fallback
    monkeypatch.setattr("app.engines.earnings_engine.finnhub.get_earnings_calendar",
        lambda sym: [{"date": "2026-04-25", "quarter": "Q1"}])

    from app.engines.earnings_engine import refresh_earnings_calendar
    result = refresh_earnings_calendar(["AAPL"], region="us")

    assert result["ok"] is True
    # Finnhub was used as fallback
    assert result.get("source") is None  # Finnhub path doesn't set source key


def test_fmp_earnings_calendar_disabled(db_engine, monkeypatch):
    """When EARNINGS_ENGINE_ENABLED is False, returns skipped."""
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.earnings_engine.EARNINGS_ENGINE_ENABLED", False)

    from app.engines.earnings_engine import refresh_earnings_calendar
    result = refresh_earnings_calendar(["AAPL"])
    assert result["ok"] is True
    assert result["skipped"] is True


def test_finnhub_source_skips_fmp(db_engine, monkeypatch):
    """When EARNINGS_CALENDAR_SOURCE=finnhub, FMP is not tried."""
    monkeypatch.setattr("app.engines.earnings_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.earnings_engine.EARNINGS_ENGINE_ENABLED", True)
    monkeypatch.setattr("app.engines.earnings_engine.EARNINGS_CALENDAR_SOURCE", "finnhub")

    fmp_called = []
    monkeypatch.setattr("app.engines.earnings_engine.fmp_client.get_earnings_calendar",
        lambda from_date, to_date: fmp_called.append(1) or [])

    monkeypatch.setattr("app.engines.earnings_engine.finnhub.get_earnings_calendar",
        lambda sym: [{"date": "2026-04-25", "quarter": "Q1"}])

    from app.engines.earnings_engine import refresh_earnings_calendar
    result = refresh_earnings_calendar(["AAPL"], region="us")

    assert result["ok"] is True
    assert len(fmp_called) == 0  # FMP was not called

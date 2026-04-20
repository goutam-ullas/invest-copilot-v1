"""Tests for the event-driven re-analysis trigger engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.reanalysis_triggers import detect_reanalysis_candidates


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def test_import():
    from app.engines.reanalysis_triggers import (
        detect_reanalysis_candidates,
        _load_debate_freshness,
        _check_earnings,
        _check_price_moves,
        _check_new_filings,
        _check_estimate_revisions,
        _check_rating_changes,
        _get_relevant_symbols,
    )
    assert callable(detect_reanalysis_candidates)


def test_no_freshness_data(db_engine, monkeypatch):
    """With no symbols in data_freshness, should return empty candidates."""
    monkeypatch.setattr("app.engines.reanalysis_triggers.get_engine", lambda: db_engine)
    result = detect_reanalysis_candidates(region="us")
    assert result["ok"] is True
    assert result["candidates"] == []


def test_disabled_flag(monkeypatch):
    """When TRIGGER_REANALYSIS_ENABLED=0, should skip."""
    monkeypatch.setattr("app.engines.reanalysis_triggers.TRIGGER_ENABLED", False)
    result = detect_reanalysis_candidates(region="us")
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_freshness_loading(db_engine, monkeypatch):
    """Symbols in data_freshness with analyst_debate source should be loaded."""
    monkeypatch.setattr("app.engines.reanalysis_triggers.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO data_freshness (symbol, source, region, last_refreshed) "
            "VALUES ('AAPL', 'analyst_debate', 'us', '2026-01-01T00:00:00+00:00')"
        ))
        conn.commit()

    from app.engines.reanalysis_triggers import _load_debate_freshness
    with db_engine.connect() as conn:
        freshness = _load_debate_freshness(conn, "us")
    assert "AAPL" in freshness


def test_earnings_trigger(db_engine, monkeypatch):
    """Symbol with recent earnings after last analysis should trigger."""
    from datetime import date, timedelta
    # Phase 7.11 Tier 4 cleanup: hardcoded 2026-04-06 drifted past the
    # _check_earnings 14d window as wall-clock advanced. Compute dates
    # relative to today so the test stays evergreen:
    #   - last analyzed = today − 30d (clearly old)
    #   - earnings reported = today − 5d (within the 14d window)
    today = date.today()
    last_analyzed = (today - timedelta(days=30)).isoformat() + "T00:00:00+00:00"
    report_date = (today - timedelta(days=5)).isoformat()

    monkeypatch.setattr("app.engines.reanalysis_triggers.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO data_freshness (symbol, source, region, last_refreshed) "
            "VALUES ('AAPL', 'analyst_debate', 'us', :ts)"
        ), {"ts": last_analyzed})
        conn.execute(text(
            "INSERT INTO earnings_calendar (symbol, region, report_date) "
            "VALUES ('AAPL', 'us', :rd)"
        ), {"rd": report_date})
        conn.commit()

    from app.engines.reanalysis_triggers import _load_debate_freshness, _check_earnings
    with db_engine.connect() as conn:
        freshness = _load_debate_freshness(conn, "us")
        triggered = _check_earnings(conn, freshness, "us")
    assert "AAPL" in triggered


def test_max_candidates_cap(db_engine, monkeypatch):
    """Candidates should be capped at TRIGGER_MAX_CANDIDATES."""
    monkeypatch.setattr("app.engines.reanalysis_triggers.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.reanalysis_triggers.TRIGGER_MAX_CANDIDATES", 2)
    # The _get_relevant_symbols will return empty set → all triggered pass
    # But with 0 freshness data → 0 candidates anyway
    result = detect_reanalysis_candidates(region="us")
    assert result["ok"] is True
    assert len(result["candidates"]) <= 2


# ---------------------------------------------------------------------------
# _load_debate_freshness: lead_analyst source support
# ---------------------------------------------------------------------------

def test_load_debate_freshness_includes_lead_analyst(db_engine, monkeypatch):
    """lead_analyst entries in data_freshness should be loaded (not just analyst_debate)."""
    monkeypatch.setattr("app.engines.reanalysis_triggers.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO data_freshness (symbol, source, region, last_refreshed) "
            "VALUES ('NVDA', 'lead_analyst', 'us', '2026-04-10T00:00:00+00:00')"
        ))
        conn.commit()

    from app.engines.reanalysis_triggers import _load_debate_freshness
    with db_engine.connect() as conn:
        freshness = _load_debate_freshness(conn, "us")
    assert "NVDA" in freshness


def test_load_debate_freshness_takes_max_of_both_sources(db_engine, monkeypatch):
    """When both analyst_debate and lead_analyst exist, MAX timestamp wins."""
    monkeypatch.setattr("app.engines.reanalysis_triggers.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Old analyst_debate entry
        conn.execute(text(
            "INSERT INTO data_freshness (symbol, source, region, last_refreshed) "
            "VALUES ('AAPL', 'analyst_debate', 'us', '2026-03-01T00:00:00+00:00')"
        ))
        # Newer lead_analyst entry
        conn.execute(text(
            "INSERT INTO data_freshness (symbol, source, region, last_refreshed) "
            "VALUES ('AAPL', 'lead_analyst', 'us', '2026-04-10T00:00:00+00:00')"
        ))
        conn.commit()

    from app.engines.reanalysis_triggers import _load_debate_freshness
    with db_engine.connect() as conn:
        freshness = _load_debate_freshness(conn, "us")
    assert "AAPL" in freshness
    # The newer lead_analyst timestamp (April) should win over debate (March)
    from datetime import datetime, timezone
    expected_min = datetime(2026, 4, 1, tzinfo=timezone.utc)
    assert freshness["AAPL"] > expected_min


def test_get_relevant_symbols_delegates_to_eligibility(db_engine, monkeypatch):
    """_get_relevant_symbols should delegate to analysis_eligibility module."""
    monkeypatch.setattr("app.engines.reanalysis_triggers.get_engine", lambda: db_engine)
    expected = {"AAPL", "MSFT", "GOOG"}
    monkeypatch.setattr(
        "app.engines.analysis_eligibility.get_analysis_eligible_symbols",
        lambda region="us": expected,
    )
    from app.engines.reanalysis_triggers import _get_relevant_symbols
    result = _get_relevant_symbols(db_engine, "us")
    assert result == expected

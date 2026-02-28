"""Tests for Phase 5B: Event Monitor Worker."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.workers.event_monitor import (
    classify_8k,
    check_price_moves,
    handle_new_filing,
    poll_sec_efts,
    run_event_monitor_cycle,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Ensure market_price_daily table exists (created dynamically by market_data, not migrations)
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'us',
                ts TEXT,
                close REAL,
                volume REAL
            )
        """))
        # coverage_universe is created by migration 0028
    return eng


# ---------------------------------------------------------------------------
# 1. classify_8k — earnings items
# ---------------------------------------------------------------------------

def test_classify_8k_earnings():
    items = ["Item 2.02", "Item 9.01"]
    assert classify_8k(items) == "8k_earnings"


def test_classify_8k_earnings_via_402():
    items = ["Item 4.02", "Item 9.01"]
    assert classify_8k(items) == "8k_earnings"


# ---------------------------------------------------------------------------
# 2. classify_8k — other material
# ---------------------------------------------------------------------------

def test_classify_8k_material_agreement():
    items = ["Item 1.01", "Item 9.01"]
    assert classify_8k(items) == "8k_material_agreement"


def test_classify_8k_acquisition():
    items = ["Item 2.01"]
    assert classify_8k(items) == "8k_acquisition"


def test_classify_8k_management_change():
    items = ["Item 5.02"]
    assert classify_8k(items) == "8k_management_change"


def test_classify_8k_fallback():
    items = ["Item 7.01"]
    assert classify_8k(items) == "8k_material"


def test_classify_8k_empty():
    assert classify_8k([]) == "8k_material"


# ---------------------------------------------------------------------------
# 3. handle_new_filing — inserts market_events row
# ---------------------------------------------------------------------------

def test_handle_new_filing_inserts_event(db_engine, monkeypatch):
    monkeypatch.setattr("app.workers.event_monitor.get_engine", lambda: db_engine)

    import app.workers.durable_jobs as dj
    fake_state = MagicMock()
    fake_state.run_id = "fake-run-id-123"
    mock_queue = MagicMock()
    mock_queue.enqueue.return_value = fake_state
    original_queue = dj.queue
    dj.queue = mock_queue

    try:
        event = {
            "symbol": "AAPL",
            "cik": "0000320193",
            "accession_number": "000032019324000001",
            "form_type": "8-K",
            "filed_at": "2026-02-28T10:00:00",
            "items": ["Item 1.01"],
            "event_type": "8k_material_agreement",
        }
        with db_engine.connect() as conn:
            handle_new_filing(event, conn)
            conn.commit()
    finally:
        dj.queue = original_queue

    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT * FROM market_events WHERE symbol = 'AAPL'"
        )).mappings().first()

    assert row is not None
    assert row["event_type"] == "8k_material_agreement"
    assert row["symbol"] == "AAPL"


# ---------------------------------------------------------------------------
# 4. handle_new_filing — idempotent (same accession twice → 1 row)
# ---------------------------------------------------------------------------

def test_handle_new_filing_idempotent(db_engine, monkeypatch):
    monkeypatch.setattr("app.workers.event_monitor.get_engine", lambda: db_engine)

    import app.workers.durable_jobs as dj
    fake_state = MagicMock()
    fake_state.run_id = "fake-run-id-456"
    mock_queue = MagicMock()
    mock_queue.enqueue.return_value = fake_state
    original_queue = dj.queue
    dj.queue = mock_queue

    # Accession already normalised (no dashes) to match handle_new_filing storage
    event = {
        "symbol": "MSFT",
        "cik": "0000789019",
        "accession_number": "000078901924000001",
        "form_type": "8-K",
        "filed_at": "2026-02-28T12:00:00",
        "items": ["Item 2.02"],
        "event_type": "8k_earnings",
    }

    try:
        with db_engine.connect() as conn:
            handle_new_filing(event, conn)
            conn.commit()

        with db_engine.connect() as conn:
            handle_new_filing(event, conn)
            conn.commit()

        # sec_filing_processed should have exactly one row for this accession
        with db_engine.connect() as conn:
            count = conn.execute(text(
                "SELECT COUNT(*) FROM sec_filing_processed "
                "WHERE accession_number = '000078901924000001'"
            )).scalar()
        assert count == 1
    finally:
        dj.queue = original_queue


# ---------------------------------------------------------------------------
# 5. check_price_moves — no market_price_daily rows → empty list
# ---------------------------------------------------------------------------

def test_check_price_moves_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.workers.event_monitor.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        result = check_price_moves(["AAPL", "MSFT"], threshold_pct=0.05, conn=conn)
    assert result == []


def test_check_price_moves_triggers(db_engine, monkeypatch):
    monkeypatch.setattr("app.workers.event_monitor.get_engine", lambda: db_engine)

    with db_engine.begin() as conn:
        # Yesterday close
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol, region, ts, close) VALUES "
            "('NVDA', 'us', '2026-02-27T21:00:00', 100.0)"
        ))
        # Today close — 10% move
        conn.execute(text(
            "INSERT INTO market_price_daily(symbol, region, ts, close) VALUES "
            "('NVDA', 'us', '2026-02-28T21:00:00', 110.0)"
        ))

    with db_engine.connect() as conn:
        result = check_price_moves(["NVDA"], threshold_pct=0.05, conn=conn)
        conn.commit()

    assert len(result) == 1
    assert result[0]["symbol"] == "NVDA"
    assert abs(result[0]["price_change_pct"] - 0.10) < 0.001


# ---------------------------------------------------------------------------
# 6. run_cycle_disabled — EVENT_MONITOR_ENABLED=False → returns skipped
# ---------------------------------------------------------------------------

def test_run_cycle_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.workers.event_monitor.EVENT_MONITOR_ENABLED", False)
    monkeypatch.setattr("app.workers.event_monitor.get_engine", lambda: db_engine)

    result = run_event_monitor_cycle()
    assert result.get("skipped") is True
    assert result.get("ok") is True


# ---------------------------------------------------------------------------
# 7. poll_sec_efts — mock HTTP → only returns filings for covered CIKs
# ---------------------------------------------------------------------------

def test_poll_sec_efts_filtered(db_engine, monkeypatch):
    monkeypatch.setattr("app.workers.event_monitor.get_engine", lambda: db_engine)

    covered_ciks = {
        "0000320193": "AAPL",   # covered
        "0000789019": "MSFT",   # covered
    }

    fake_response_json = {
        "hits": {
            "hits": [
                {
                    "_source": {
                        "entity_id": "0000320193",
                        "accession_no": "0000320193-26-000001",
                        "form_type": "8-K",
                        "file_date": "2026-02-28",
                    }
                },
                {
                    "_source": {
                        "entity_id": "0000001234",  # NOT in covered_ciks
                        "accession_no": "0000001234-26-000001",
                        "form_type": "8-K",
                        "file_date": "2026-02-28",
                    }
                },
                {
                    "_source": {
                        "entity_id": "0000789019",
                        "accession_no": "0000789019-26-000001",
                        "form_type": "8-K",
                        "file_date": "2026-02-28",
                    }
                },
            ]
        }
    }

    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = fake_response_json

    since_dt = datetime(2026, 2, 28, 0, 0, 0, tzinfo=timezone.utc)

    with patch("app.workers.event_monitor.requests.get", return_value=mock_resp):
        with patch("app.workers.event_monitor.time.sleep"):
            result = poll_sec_efts(since_dt=since_dt, covered_ciks=covered_ciks)

    # Should return only the 2 covered CIK filings
    symbols = [r["symbol"] for r in result]
    assert "AAPL" in symbols
    assert "MSFT" in symbols
    assert len(result) == 2


def test_poll_sec_efts_empty_covered_ciks(db_engine, monkeypatch):
    monkeypatch.setattr("app.workers.event_monitor.get_engine", lambda: db_engine)
    since_dt = datetime(2026, 2, 28, 0, 0, 0, tzinfo=timezone.utc)
    result = poll_sec_efts(since_dt=since_dt, covered_ciks={})
    assert result == []

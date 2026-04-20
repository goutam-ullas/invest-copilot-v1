# services/api/tests/test_mark_failed.py
"""Phase 7.16c — tests for mark_failed + mark_refreshed failure-tracking."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines import symbol_priority as sp


def _create_tables(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS data_freshness (
          symbol TEXT NOT NULL,
          source TEXT NOT NULL,
          region TEXT NOT NULL DEFAULT 'us',
          last_refreshed TEXT,
          next_due TEXT,
          last_failure_at TEXT,
          consecutive_failures INTEGER NOT NULL DEFAULT 0,
          created_at TEXT,
          PRIMARY KEY (symbol, source, region)
        )
    """))


@pytest.fixture
def eng(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        _create_tables(conn)
    monkeypatch.setattr(sp, "get_engine", lambda: engine)
    return engine


class TestMarkFailed:
    def test_inserts_on_first_failure(self, eng):
        sp.mark_failed("BA", "price", region="us")

        with eng.connect() as conn:
            row = conn.execute(text(
                "SELECT symbol, last_failure_at, consecutive_failures FROM data_freshness"
            )).fetchone()
        assert row is not None
        assert row[0] == "BA"
        assert row[1] is not None  # last_failure_at set
        assert row[2] == 1

    def test_increments_on_repeat_failure(self, eng):
        for _ in range(3):
            sp.mark_failed("BA", "price")

        with eng.connect() as conn:
            n = conn.execute(text(
                "SELECT consecutive_failures FROM data_freshness WHERE symbol='BA'"
            )).scalar()
        assert n == 3

    def test_does_not_bump_last_refreshed(self, eng):
        """mark_failed should NOT touch last_refreshed — the row stays stale
        so the orchestrator keeps retrying."""
        sp.mark_failed("BA", "price")

        with eng.connect() as conn:
            last_refreshed = conn.execute(text(
                "SELECT last_refreshed FROM data_freshness WHERE symbol='BA'"
            )).scalar()
        assert last_refreshed is None


class TestMarkRefreshedResetsFailureCounter:
    def test_success_after_failures_resets(self, eng):
        for _ in range(4):
            sp.mark_failed("BA", "price")

        with eng.connect() as conn:
            before = conn.execute(text(
                "SELECT consecutive_failures FROM data_freshness WHERE symbol='BA'"
            )).scalar()
        assert before == 4

        sp.mark_refreshed("BA", "price")

        with eng.connect() as conn:
            after = conn.execute(text(
                "SELECT consecutive_failures, last_refreshed FROM data_freshness WHERE symbol='BA'"
            )).fetchone()
        assert after[0] == 0
        assert after[1] is not None

    def test_fresh_insert_starts_at_zero_failures(self, eng):
        sp.mark_refreshed("BA", "price")

        with eng.connect() as conn:
            n = conn.execute(text(
                "SELECT consecutive_failures FROM data_freshness WHERE symbol='BA'"
            )).scalar()
        assert n == 0

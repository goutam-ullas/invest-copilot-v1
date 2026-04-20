# services/api/tests/test_data_freshness_cleanup.py
"""Phase 7.15a — tests for data_freshness ghost-row cleanup."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines import data_freshness_cleanup as dfc


def _seed_tables(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS data_freshness (
          symbol TEXT NOT NULL,
          source TEXT NOT NULL,
          region TEXT NOT NULL DEFAULT 'us',
          last_refreshed TEXT,
          next_due TEXT,
          created_at TEXT,
          PRIMARY KEY (symbol, source, region)
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS screen_results (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          symbol TEXT NOT NULL,
          run_ts TEXT
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS portfolio_positions (
          account_id TEXT NOT NULL,
          symbol TEXT NOT NULL,
          user_id TEXT,
          qty REAL,
          PRIMARY KEY (account_id, symbol)
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS coverage_universe (
          symbol TEXT PRIMARY KEY,
          coverage_tier TEXT
        )
    """))


@pytest.fixture
def eng():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        _seed_tables(conn)
    return engine


def _freshness_row(conn, symbol: str, source: str, days_ago: int) -> None:
    ts = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    conn.execute(text("""
        INSERT INTO data_freshness (symbol, source, region, last_refreshed)
        VALUES (:s, :src, 'us', :ts)
    """), {"s": symbol, "src": source, "ts": ts})


def _seed_screener(conn, symbols: list[str], days_ago: int = 1) -> None:
    ts = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    for sym in symbols:
        conn.execute(text("INSERT INTO screen_results (symbol, run_ts) VALUES (:s, :ts)"),
                     {"s": sym, "ts": ts})


def _seed_held(conn, symbols: list[str]) -> None:
    for i, sym in enumerate(symbols):
        conn.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty)
            VALUES (:acc, :s, 'u1', 10)
        """), {"acc": f"A{i}", "s": sym})


class TestActiveUniverse:
    def test_empty_returns_empty(self, eng):
        with eng.connect() as conn:
            active = dfc._active_universe_symbols(conn)
        assert active == set()

    def test_unions_three_sources(self, eng):
        with eng.begin() as conn:
            _seed_screener(conn, ["AAPL", "MSFT"], days_ago=1)
            _seed_held(conn, ["TSLA"])
            conn.execute(text(
                "INSERT INTO coverage_universe (symbol, coverage_tier) VALUES ('NVDA', 'active')"
            ))
        with eng.connect() as conn:
            active = dfc._active_universe_symbols(conn)
        assert active == {"AAPL", "MSFT", "TSLA", "NVDA"}

    def test_stale_screener_excluded(self, eng):
        # Screener row from 30 days ago should NOT count as active
        with eng.begin() as conn:
            _seed_screener(conn, ["OLDSYM"], days_ago=30)
        with eng.connect() as conn:
            active = dfc._active_universe_symbols(conn)
        assert active == set()


class TestIdentifyGhostRows:
    def test_no_ghosts_when_all_active(self, eng):
        with eng.begin() as conn:
            _seed_screener(conn, ["AAPL"], days_ago=1)
            _freshness_row(conn, "AAPL", "price", days_ago=30)
        with eng.connect() as conn:
            ghosts = dfc.identify_ghost_rows(conn, age_days=14)
        assert ghosts == []

    def test_finds_old_inactive_rows(self, eng):
        with eng.begin() as conn:
            _seed_screener(conn, ["AAPL"], days_ago=1)
            _freshness_row(conn, "AAPL", "price", days_ago=30)   # active → keep
            _freshness_row(conn, "ARWR", "price", days_ago=30)   # ghost
            _freshness_row(conn, "ARWR", "forensic", days_ago=30) # ghost
        with eng.connect() as conn:
            ghosts = dfc.identify_ghost_rows(conn, age_days=14)
        ghost_syms = {g["symbol"] for g in ghosts}
        assert ghost_syms == {"ARWR"}
        assert len(ghosts) == 2  # two sources

    def test_recent_inactive_symbol_not_ghost(self, eng):
        # ARWR not in active universe but refreshed yesterday → still-possibly
        # tracked, don't delete prematurely
        with eng.begin() as conn:
            _freshness_row(conn, "ARWR", "price", days_ago=1)
        with eng.connect() as conn:
            ghosts = dfc.identify_ghost_rows(conn, age_days=14)
        assert ghosts == []


class TestCleanupGhostRows:
    def test_dry_run_no_deletion(self, eng):
        with eng.begin() as conn:
            _seed_screener(conn, ["AAPL"], days_ago=1)
            _freshness_row(conn, "AAPL", "price", days_ago=30)
            _freshness_row(conn, "ARWR", "price", days_ago=30)
        with eng.connect() as conn:
            result = dfc.cleanup_ghost_rows(conn, dry_run=True)
        assert result["ok"] is True
        assert result["dry_run"] is True
        assert result["ghosts_identified"] == 1
        assert result["deleted"] == 0
        # Row still present
        with eng.connect() as conn:
            n = conn.execute(text("SELECT COUNT(*) FROM data_freshness")).scalar()
        assert n == 2

    def test_execute_deletes_ghosts(self, eng):
        with eng.begin() as conn:
            _seed_screener(conn, ["AAPL"], days_ago=1)
            _freshness_row(conn, "AAPL", "price", days_ago=30)
            _freshness_row(conn, "ARWR", "price", days_ago=30)
            _freshness_row(conn, "ARWR", "forensic", days_ago=30)
            _freshness_row(conn, "ETSY", "sentiment", days_ago=60)
        with eng.connect() as conn:
            result = dfc.cleanup_ghost_rows(conn, dry_run=False)
        assert result["deleted"] == 3
        assert result["total_after"] == 1  # AAPL/price survives
        with eng.connect() as conn:
            rows = conn.execute(text("SELECT symbol FROM data_freshness")).fetchall()
        assert [str(r[0]) for r in rows] == ["AAPL"]

    def test_per_source_breakdown(self, eng):
        with eng.begin() as conn:
            _seed_screener(conn, ["AAPL"], days_ago=1)
            _freshness_row(conn, "AAPL", "price", days_ago=30)
            _freshness_row(conn, "ARWR", "price", days_ago=30)
            _freshness_row(conn, "ARWR", "forensic", days_ago=30)
            _freshness_row(conn, "ETSY", "sentiment", days_ago=30)
        with eng.connect() as conn:
            result = dfc.cleanup_ghost_rows(conn, dry_run=True)
        assert result["per_source_before"]["price"] == 2
        assert result["per_source_before"]["forensic"] == 1
        assert result["per_source_before"]["sentiment"] == 1
        assert result["per_source_ghosts"]["price"] == 1    # ARWR
        assert result["per_source_ghosts"]["forensic"] == 1 # ARWR
        assert result["per_source_ghosts"]["sentiment"] == 1  # ETSY

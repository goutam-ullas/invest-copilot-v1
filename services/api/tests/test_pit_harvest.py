# services/api/tests/test_pit_harvest.py
"""Phase 7.14a — tests for PIT harvest at 60d horizon."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.evals import pit_harvest


def _seed_tables(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS analyst_rankings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            user_id TEXT,
            analyst_view TEXT,
            conviction INTEGER,
            upside_pct REAL,
            run_ts TEXT,
            checklist_json TEXT,
            price_snapshot TEXT,
            thesis TEXT,
            updated_at TEXT
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS market_price_daily (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            ts TEXT,
            close REAL
        )
    """))


@pytest.fixture
def eng(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        _seed_tables(conn)
    monkeypatch.setattr(pit_harvest, "get_engine", lambda: engine)
    return engine


def _seed_ranking(conn, symbol: str, days_ago: int, upside_pct: float,
                  view: str = "POSITIVE", conviction: int = 70,
                  entry_price: float | None = 100.0) -> None:
    ts = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    snap = json.dumps({"price": entry_price}) if entry_price is not None else None
    conn.execute(text("""
        INSERT INTO analyst_rankings
            (symbol, region, run_ts, analyst_view, conviction, upside_pct, price_snapshot)
        VALUES (:s, 'us', :ts, :v, :c, :u, :ps)
    """), {"s": symbol, "ts": ts, "v": view, "c": conviction,
           "u": upside_pct, "ps": snap})


def _seed_price(conn, symbol: str, days_ago: int, close: float) -> None:
    ts = (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%d")
    conn.execute(text("""
        INSERT INTO market_price_daily (symbol, ts, close) VALUES (:s, :ts, :c)
    """), {"s": symbol, "ts": ts, "c": close})


class TestHarvestMaturedVerdicts:
    def test_empty_db_returns_skipped(self, eng):
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["ok"] is True
        assert r["skipped"] is True
        assert "need" in r["reason"]

    def test_insufficient_sample_skipped(self, eng):
        # Seed 3 rows — below the _MIN_SAMPLES=10 threshold
        with eng.begin() as conn:
            for i, sym in enumerate(["A", "B", "C"]):
                _seed_ranking(conn, sym, days_ago=70, upside_pct=0.1)
                _seed_price(conn, sym, 70, 100.0)
                _seed_price(conn, sym, 10, 110.0)
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["skipped"] is True

    def test_happy_path_returns_metrics(self, eng):
        # Seed 12 predictions with perfect directional accuracy at 60d
        syms = [f"SYM{i}" for i in range(12)]
        with eng.begin() as conn:
            for i, sym in enumerate(syms):
                # Predict +10% — all stocks go up 15% over 60d
                _seed_ranking(conn, sym, days_ago=70, upside_pct=0.10,
                              entry_price=100.0)
                # Entry price at t=70d ago
                _seed_price(conn, sym, 70, 100.0)
                # Exit price at t=10d ago (70-60 = 10 days from now)
                _seed_price(conn, sym, 10, 115.0)
                # Phase 7.14.1 liveness floor: symbol must have a price
                # within 30d for EXISTS filter to pass.
                _seed_price(conn, sym, 2, 116.0)
            # SPY flat
            for d in (70, 10, 2):
                _seed_price(conn, "SPY", d, 500.0)

        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["ok"] is True
        assert r["skipped"] is False
        m = r["metrics"]
        assert m["horizon_days"] == 60
        assert m["sample_size"] == 12
        # All predicted up, all realized up+, SPY flat → hit rate = 100%
        assert m["hit_rate_60d"] == 1.0

    def test_filters_unmatured_rows(self, eng):
        # Row 30d old (< 60d cutoff) should be excluded
        with eng.begin() as conn:
            for i in range(12):
                sym = f"RECENT{i}"
                _seed_ranking(conn, sym, days_ago=30, upside_pct=0.10)
                _seed_price(conn, sym, 30, 100.0)
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert r["skipped"] is True  # all filtered

    def test_result_shape(self, eng):
        # Even with no data, result carries expected top-level keys
        r = pit_harvest.harvest_matured_verdicts(horizon_days=60)
        assert set(r.keys()) >= {"ok", "skipped", "metrics", "failures"}

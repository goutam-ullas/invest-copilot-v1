# services/api/tests/test_pit_backtest.py
"""Phase 7.14b — tests for PIT backtest engine."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.evals import pit_backtest
from app.migrations.runner import run_migrations


@pytest.fixture
def eng(tmp_path, monkeypatch):
    """Fresh SQLite with migrations + minimal fact tables seeded."""
    db = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db}")
    run_migrations(engine=engine)

    # Ensure analyst_rankings / company_facts / market_price_daily / comps_analysis exist
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                concept TEXT NOT NULL,
                unit TEXT,
                value REAL,
                period_end TEXT,
                fy INTEGER,
                fp TEXT,
                form TEXT,
                filed TEXT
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
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS comps_analysis (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                run_ts TEXT,
                peer_symbols TEXT,
                regression_implied_value REAL
            )
        """))

    monkeypatch.setattr(pit_backtest, "get_engine", lambda: engine)
    return engine


def _seed_price(conn, symbol: str, ts: str, close: float) -> None:
    conn.execute(
        text("INSERT INTO market_price_daily (symbol, ts, close) VALUES (:s, :t, :c)"),
        {"s": symbol, "t": ts, "c": close},
    )


def _seed_facts(conn, symbol: str, concept: str, year_values: dict[int, float],
                fp: str = "FY", filed_offset_days: int = 60, unit: str = "USD") -> None:
    """Seed 5 years of annual facts with filed dates tied to fiscal year end."""
    for fy, val in year_values.items():
        period_end = f"{fy}-12-31"
        filed = (datetime(fy + 1, 1, 1, tzinfo=timezone.utc)
                 + timedelta(days=filed_offset_days)).strftime("%Y-%m-%d")
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, filed)
            VALUES (:s, :c, :u, :v, :pe, :fy, :fp, '10-K', :filed)
        """), {"s": symbol, "c": concept, "u": unit, "v": val,
               "pe": period_end, "fy": fy, "fp": fp, "filed": filed})


def _seed_full_company(conn, symbol: str) -> None:
    """Seed enough company_facts for _extract_historical to succeed."""
    # 5 years of revenue growing 10%/yr
    rev = {y: 1_000_000_000 * (1.10 ** (y - 2020)) for y in range(2020, 2025)}
    _seed_facts(conn, symbol, "Revenues", rev)
    _seed_facts(conn, symbol, "OperatingIncomeLoss", {y: v * 0.20 for y, v in rev.items()})
    _seed_facts(conn, symbol, "DepreciationDepletionAndAmortization",
                {y: v * 0.05 for y, v in rev.items()})
    _seed_facts(conn, symbol, "PaymentsToAcquirePropertyPlantAndEquipment",
                {y: v * 0.05 for y, v in rev.items()})
    _seed_facts(conn, symbol, "CommonStockSharesOutstanding",
                {y: 1_000_000_000 for y in range(2020, 2025)}, unit="shares")
    _seed_facts(conn, symbol, "LongTermDebt", {y: 100_000_000 for y in range(2020, 2025)})
    _seed_facts(conn, symbol, "CashAndCashEquivalentsAtCarryingValue",
                {y: 500_000_000 for y in range(2020, 2025)})
    # Add the rest so _extract_historical doesn't trip
    _seed_facts(conn, symbol, "IncomeTaxExpenseBenefit",
                {y: v * 0.05 for y, v in rev.items()})
    _seed_facts(conn, symbol, "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                {y: v * 0.18 for y, v in rev.items()})
    _seed_facts(conn, symbol, "AssetsCurrent", {y: v * 0.3 for y, v in rev.items()})
    _seed_facts(conn, symbol, "LiabilitiesCurrent", {y: v * 0.2 for y, v in rev.items()})
    _seed_facts(conn, symbol, "WeightedAverageNumberOfDilutedSharesOutstanding",
                {y: 1_000_000_000 for y in range(2020, 2025)}, unit="shares")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestPITPriceFetch:
    def test_price_at_or_before(self, eng):
        with eng.begin() as conn:
            _seed_price(conn, "AAPL", "2025-01-15", 150.0)
            _seed_price(conn, "AAPL", "2025-02-01", 155.0)
        with eng.connect() as conn:
            p = pit_backtest._price_at_or_before(conn, "AAPL", "2025-01-20")
        assert p == 150.0  # latest on or before

    def test_price_at_or_after(self, eng):
        with eng.begin() as conn:
            _seed_price(conn, "AAPL", "2025-01-15", 150.0)
            _seed_price(conn, "AAPL", "2025-02-01", 155.0)
        with eng.connect() as conn:
            p = pit_backtest._price_at_or_after(conn, "AAPL", "2025-01-20")
        assert p == 155.0


class TestComputePeerPit:
    def test_returns_none_when_no_history(self, eng):
        with eng.connect() as conn:
            r = pit_backtest.compute_peer_pit("AAPL", "2025-01-01", conn)
        assert r is None

    def test_returns_pit_value(self, eng):
        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO comps_analysis (symbol, run_ts, regression_implied_value)
                VALUES ('AAPL', '2026-03-15T00:00:00+00:00', 180.5)
            """))
            conn.execute(text("""
                INSERT INTO comps_analysis (symbol, run_ts, regression_implied_value)
                VALUES ('AAPL', '2026-04-01T00:00:00+00:00', 195.0)
            """))
        # Anchor 2026-03-20 should see only the 2026-03-15 row
        with eng.connect() as conn:
            r = pit_backtest.compute_peer_pit("AAPL", "2026-03-20", conn)
        assert r == 180.5


class TestComputeDcfPit:
    def test_returns_none_with_no_facts(self, eng):
        with eng.connect() as conn:
            r = pit_backtest.compute_dcf_pit("NOSUCH", "2025-01-01", conn)
        assert r is None

    def test_filters_by_filed_date(self, eng):
        """Facts filed after anchor must not be visible."""
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
        # Anchor before any filings → should see none
        with eng.connect() as conn:
            r = pit_backtest.compute_dcf_pit("TEST", "2019-01-01", conn)
        assert r is None

    def test_produces_price_with_seeded_company(self, eng):
        """With 5 years of clean facts, DCF should produce a positive price."""
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
        # Anchor well after all filings → should see all 5 years
        with eng.connect() as conn:
            r = pit_backtest.compute_dcf_pit("TEST", "2026-06-01", conn)
        assert r is not None
        assert r > 0
        assert r < 10_000  # sanity


class TestRunAnchor:
    def test_run_anchor_writes_rows(self, eng):
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
            # Entry price on or before anchor 2025-01-01
            _seed_price(conn, "TEST", "2024-12-31", 100.0)
            # Exit price 90d later for realized_90d_return (2025-04-01)
            _seed_price(conn, "TEST", "2025-04-01", 110.0)

        stats = pit_backtest.run_anchor(
            anchor_date="2025-01-01",
            symbols=["TEST"],
        )
        assert stats["attempted"] == 1
        assert stats["dcf_written"] == 1

        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT method, entry_price, implied_price, realized_90d_return
                FROM pit_backtest_runs WHERE symbol = 'TEST'
            """)).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "dcf"
        assert rows[0][1] == 100.0
        assert rows[0][2] is not None  # implied_price
        assert rows[0][3] is not None  # realized_90d_return
        # 10% realized return
        assert abs(rows[0][3] - 0.10) < 0.001

    def test_run_anchor_idempotent(self, eng):
        """Second run on same (anchor, symbol, method) should update not duplicate."""
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
            _seed_price(conn, "TEST", "2024-12-31", 100.0)

        pit_backtest.run_anchor(anchor_date="2025-01-01", symbols=["TEST"])
        pit_backtest.run_anchor(anchor_date="2025-01-01", symbols=["TEST"])

        with eng.connect() as conn:
            n = conn.execute(text(
                "SELECT COUNT(*) FROM pit_backtest_runs WHERE symbol = 'TEST'"
            )).scalar()
        assert n == 1  # not 2

    def test_run_anchor_skips_when_no_entry_price(self, eng):
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
            # No market_price_daily rows → no entry price
        stats = pit_backtest.run_anchor("2025-01-01", ["TEST"])
        assert stats["no_entry_price"] == 1
        assert stats["dcf_written"] == 0

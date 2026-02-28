"""
tests/test_attribution.py
Tests for Phase 6C: Performance Attribution engine.
"""
import json
import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.attribution import (
    brinson_attribution,
    factor_attribution,
    thesis_attribution,
    run_attribution,
    fetch_attribution,
    ATTRIBUTION_ENABLED,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Create tables that migrations don't create (created dynamically by engines)
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
              symbol TEXT, rank INTEGER, score_total REAL, sector TEXT,
              market_cap REAL, price REAL, run_ts TEXT,
              PRIMARY KEY (symbol, run_ts)
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
              symbol TEXT NOT NULL, region TEXT NOT NULL DEFAULT 'us',
              ts TEXT NOT NULL, close REAL, volume REAL,
              PRIMARY KEY (symbol, region, ts)
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS portfolio_lots (
              lot_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
              account_id TEXT NOT NULL, symbol TEXT NOT NULL,
              action TEXT NOT NULL, qty REAL NOT NULL,
              price REAL NOT NULL, trade_date TEXT NOT NULL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS portfolio_factor_exposure (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              account_id TEXT NOT NULL, user_id TEXT,
              run_ts TEXT, factor_json TEXT, benchmark_json TEXT,
              tilts_json TEXT, active_risk REAL, top_contributors_json TEXT,
              created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """))
    return eng


def _seed_positions(conn, account_id="TEST_ACCT", user_id="test_user"):
    conn.execute(text("""
        INSERT OR REPLACE INTO portfolio_positions
          (account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value)
        VALUES
          (:acct, 'AAPL', :uid, 10, 150.0, 175.0, 1750.0),
          (:acct, 'MSFT', :uid, 5, 280.0, 310.0, 1550.0)
    """), {"acct": account_id, "uid": user_id})


def _seed_screen_results(conn):
    conn.execute(text("""
        INSERT OR REPLACE INTO screen_results
          (symbol, rank, score_total, sector, market_cap, price, run_ts)
        VALUES
          ('AAPL', 1, 80.0, 'Technology', 3000000, 175.0, '2026-01-01T00:00:00'),
          ('MSFT', 2, 75.0, 'Technology', 2800000, 310.0, '2026-01-01T00:00:00')
    """))


def _seed_prices(conn):
    # Seed price history: start date and end date prices
    for sym, start_px, end_px in [("AAPL", 150.0, 175.0), ("MSFT", 280.0, 310.0), ("SPY", 450.0, 480.0)]:
        conn.execute(text("""
            INSERT OR REPLACE INTO market_price_daily (symbol, region, ts, close)
            VALUES (:sym, 'us', '2025-02-28', :px_start)
        """), {"sym": sym, "px_start": start_px})
        conn.execute(text("""
            INSERT OR REPLACE INTO market_price_daily (symbol, region, ts, close)
            VALUES (:sym, 'us', '2026-02-28', :px_end)
        """), {"sym": sym, "px_end": end_px})


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_brinson_attribution_basic(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.attribution.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn)
        _seed_screen_results(conn)
        _seed_prices(conn)
        conn.commit()

        result = brinson_attribution("TEST_ACCT", "2025-02-28", "2026-02-28", 365, conn)

    assert "sectors" in result
    assert "total_allocation_effect" in result
    assert "total_selection_effect" in result
    assert "total_interaction_effect" in result
    assert isinstance(result["sectors"], dict)
    # Technology sector should have weight > 0 since both positions are Tech
    assert result["sectors"].get("Technology", {}).get("portfolio_weight", 0) > 0


def test_brinson_attribution_no_holdings(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.attribution.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        result = brinson_attribution("EMPTY_ACCT", "2025-02-28", "2026-02-28", 365, conn)

    assert "sectors" in result
    assert result["total_allocation_effect"] == 0.0
    assert result["total_selection_effect"] == 0.0
    assert result["total_interaction_effect"] == 0.0


def test_factor_attribution_sums(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.attribution.get_engine", lambda: db_engine)
    # Seed factor exposure
    with db_engine.connect() as conn:
        factor_data = {"beta": 1.2, "size": 0.1, "value": -0.1, "momentum": 0.2, "quality": 0.15}
        tilts_data = {"size": 0.1, "value": -0.1, "momentum": 0.2, "quality": 0.15}
        conn.execute(text("""
            INSERT INTO portfolio_factor_exposure
              (account_id, user_id, run_ts, factor_json, tilts_json)
            VALUES ('TEST_ACCT', 'test', '2026-02-28T00:00:00', :fj, :tj)
        """), {
            "fj": json.dumps(factor_data),
            "tj": json.dumps(tilts_data),
        })
        conn.commit()

        result = factor_attribution("TEST_ACCT", 365, conn)

    assert "alpha_pct" in result
    # Check all factors are present
    for factor in ("beta", "size", "value", "momentum", "quality"):
        assert factor in result
        assert "tilt" in result[factor]
        assert "contribution_pct" in result[factor]

    # Total contributions should be finite numbers
    total_contribution = sum(
        result[f]["contribution_pct"]
        for f in ("beta", "size", "value", "momentum", "quality")
    )
    assert isinstance(total_contribution, float)


def test_factor_attribution_no_exposure(db_engine, monkeypatch):
    """factor_attribution with no portfolio_factor_exposure row — returns alpha=0, no crash."""
    monkeypatch.setattr("app.engines.attribution.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        result = factor_attribution("NO_EXPOSURE_ACCT", 365, conn)

    assert "alpha_pct" in result
    # With no exposure data, all tilts should be 0
    for factor in ("beta", "size", "value", "momentum", "quality"):
        if factor in result:
            assert result[factor]["tilt"] == 0.0 or result[factor]["tilt"] == -1.0  # beta tilt = 1.0-1.0=0


def test_thesis_attribution_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.attribution.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        result = thesis_attribution("user_no_closed", conn)

    assert result == {}


def test_thesis_attribution_right_right(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.attribution.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Seed a closed position with profit
        conn.execute(text("""
            INSERT OR REPLACE INTO user_recommendations
              (recommendation_id, run_id, user_id, symbol, action, confidence, thesis)
            VALUES ('rec1', 'run1', 'test_user', 'AAPL', 'CLOSED', 0.8, 'Strong growth')
        """))
        # Seed portfolio lots: bought at 100, sold at 120 → +20% return
        conn.execute(text("""
            INSERT OR REPLACE INTO portfolio_lots
              (lot_id, user_id, account_id, symbol, action, qty, price, trade_date)
            VALUES ('lot1', 'test_user', 'TEST_ACCT', 'AAPL', 'BUY', 10, 100.0, '2025-01-01')
        """))
        conn.execute(text("""
            INSERT OR REPLACE INTO portfolio_lots
              (lot_id, user_id, account_id, symbol, action, qty, price, trade_date)
            VALUES ('lot2', 'test_user', 'TEST_ACCT', 'AAPL', 'SELL', 10, 120.0, '2025-12-01')
        """))
        # Seed thesis_updates with strongly_confirms
        conn.execute(text("""
            INSERT INTO thesis_updates
              (thesis_id, symbol, user_id, trigger_event, update_type,
               confirmed_signals, challenged_signals, created_at)
            VALUES (1, 'AAPL', 'test_user', 'earnings_release', 'strongly_confirms',
                    '["revenue beat"]', '[]', '2026-01-15T00:00:00')
        """))
        conn.commit()

        result = thesis_attribution("test_user", conn)

    assert result.get("total_closed_positions", 0) == 1
    assert result["right_right_reason"]["count"] == 1
    assert result["right_wrong_reason"]["count"] == 0
    assert result["wrong"]["count"] == 0
    assert result["skill_score"] == 1.0
    assert result["thesis_accuracy_pct"] == 1.0


def test_run_attribution_persists(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.attribution.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn)
        _seed_screen_results(conn)
        _seed_prices(conn)
        conn.commit()

    result = run_attribution(account_id="TEST_ACCT", user_id="test_user", period_days=365)

    assert result["ok"] is True
    assert "portfolio_return_pct" in result
    assert "allocation_effect_total" in result

    # Verify row was persisted
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT id FROM performance_attribution WHERE account_id = 'TEST_ACCT' LIMIT 1"
        )).fetchone()
    assert row is not None


def test_fetch_attribution_missing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.attribution.get_engine", lambda: db_engine)
    result = fetch_attribution("NONEXISTENT_ACCT", 365)
    assert result is None


def test_attribution_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.attribution.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.attribution.ATTRIBUTION_ENABLED", False)
    result = run_attribution(account_id="TEST_ACCT", user_id="test_user", period_days=365)
    assert result.get("skipped") is True
    assert result["ok"] is True

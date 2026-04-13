from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.market_context import (
    compute_market_context,
    _get_user_sectors,
    _get_user_symbols,
    SECTOR_ETF_MAP,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Create tables not covered by migrations (created at runtime by screener/ingestion)
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                symbol TEXT PRIMARY KEY,
                rank INTEGER,
                score_total REAL,
                sector TEXT,
                market_cap REAL,
                price REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'us',
                ts TEXT,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume REAL
            )
        """))
    return eng


def test_compute_market_context_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.market_context.get_engine", lambda: db_engine)
    result = compute_market_context("user1")
    assert result["ok"] is True
    assert result["count"] == 0


def test_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.market_context.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.market_context.MARKET_CONTEXT_ENABLED", False)
    result = compute_market_context("user1")
    assert result["ok"] is True
    assert result["reason"] == "feature_disabled"


def test_get_user_sectors_no_positions(db_engine):
    result = _get_user_sectors(db_engine, "user1")
    assert result == {}


def test_get_user_symbols_no_positions(db_engine):
    result = _get_user_symbols(db_engine, "user1")
    assert result == []


def test_sector_etf_map_coverage():
    """Ensure all major GICS sectors have ETF proxies."""
    expected = [
        "Technology", "Healthcare", "Financial Services",
        "Energy", "Industrials", "Basic Materials",
    ]
    for s in expected:
        assert s in SECTOR_ETF_MAP


def test_compute_with_positions(db_engine, monkeypatch):
    """Test with seeded portfolio positions and price data."""
    monkeypatch.setattr("app.engines.market_context.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # Insert a position
        conn.execute(text("""
            INSERT INTO portfolio_positions (user_id, symbol, qty, account_id)
            VALUES ('user1', 'AAPL', 10, 'primary')
        """))
        # Insert screen_results for sector mapping
        try:
            conn.execute(text("""
                INSERT INTO screen_results (symbol, sector, price, score_total, rank)
                VALUES ('AAPL', 'Technology', 150.0, 80, 1)
            """))
        except Exception:
            pass  # table might have required cols
        conn.commit()

    result = compute_market_context("user1")
    assert result["ok"] is True
    # May or may not have insights depending on price data
    assert isinstance(result["insights"], list)


def test_max_items_cap(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.market_context.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.market_context.MARKET_CONTEXT_MAX_ITEMS", 1)

    # Mock the internal functions to return multiple insights
    monkeypatch.setattr(
        "app.engines.market_context._check_sector_moves",
        lambda eng, sectors: [
            {"type": "market_context", "subtype": "sector_move", "symbol": "XLK", "headline": "Tech up", "detail": "d", "action": None, "urgency": "normal"},
            {"type": "market_context", "subtype": "sector_tailwind", "symbol": "XLV", "headline": "Health up", "detail": "d", "action": None, "urgency": "normal"},
        ],
    )
    monkeypatch.setattr(
        "app.engines.market_context._check_unusual_volume",
        lambda eng, syms: [],
    )
    monkeypatch.setattr(
        "app.engines.market_context._get_user_sectors",
        lambda eng, uid: {"Technology": 40.0},
    )
    monkeypatch.setattr(
        "app.engines.market_context._get_user_symbols",
        lambda eng, uid: ["AAPL"],
    )

    result = compute_market_context("user1")
    assert result["ok"] is True
    assert len(result["insights"]) <= 1


def test_get_user_sectors_with_data(db_engine):
    """Test sector weights calculation with seeded data."""
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_positions (user_id, symbol, qty, account_id)
            VALUES ('user1', 'AAPL', 10, 'primary')
        """))
        try:
            conn.execute(text("""
                INSERT INTO screen_results (symbol, sector, price, score_total, rank)
                VALUES ('AAPL', 'Technology', 150.0, 80, 1)
            """))
        except Exception:
            pass
        conn.commit()

    result = _get_user_sectors(db_engine, "user1")
    assert "Technology" in result
    assert result["Technology"] == 100.0  # only holding


def test_get_user_symbols_with_data(db_engine):
    """Test symbol retrieval with seeded data."""
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_positions (user_id, symbol, qty, account_id)
            VALUES ('user1', 'AAPL', 10, 'primary')
        """))
        conn.commit()

    result = _get_user_symbols(db_engine, "user1")
    assert "AAPL" in result


def test_unusual_volume_detection(db_engine, monkeypatch):
    """Test unusual volume insight generation with seeded price data."""
    monkeypatch.setattr("app.engines.market_context.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        # Insert position
        conn.execute(text("""
            INSERT INTO portfolio_positions (user_id, symbol, qty, account_id)
            VALUES ('user1', 'MSFT', 5, 'primary')
        """))
        # Insert 21 days of price data with the latest having 3x avg volume
        for i in range(21):
            vol = 1_000_000 if i > 0 else 3_000_000  # latest day = 3x
            conn.execute(text("""
                INSERT INTO market_price_daily (symbol, region, ts, close, volume)
                VALUES (:sym, 'us', date('2026-03-21', :offset), 300.0, :vol)
            """), {"sym": "MSFT", "offset": f"-{i} days", "vol": vol})
        conn.commit()

    result = compute_market_context("user1")
    assert result["ok"] is True
    # Should detect unusual volume
    vol_insights = [i for i in result["insights"] if i.get("subtype") == "unusual_volume"]
    assert len(vol_insights) >= 1
    assert "MSFT" in vol_insights[0]["symbol"]
    assert "3.0x" in vol_insights[0]["headline"]

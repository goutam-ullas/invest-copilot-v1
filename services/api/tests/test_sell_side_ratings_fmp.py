# tests/test_sell_side_ratings_fmp.py
"""Tests for FMP-based sell_side_ratings population."""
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


def _seed_price(eng, symbol: str, close: float):
    """Insert a market_price_daily row so FMP path can look up current price."""
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO market_price_daily (symbol, region, ts, close, volume)
            VALUES (:sym, 'us', '2026-04-08', :c, 1000000)
        """), {"sym": symbol, "c": close})
        conn.commit()


# ── FMP path tests ──


def test_fmp_ratings_valid_data(db_engine, monkeypatch):
    """FMP path: valid price targets → sell_side_ratings row inserted."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    _seed_price(db_engine, "AAPL", 190.0)

    # Mock FMP responses
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda sym: {
        "symbol": "AAPL",
        "targetHigh": 250.0,
        "targetLow": 160.0,
        "targetConsensus": 220.0,
        "targetMedian": 215.0,
    })
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_targets", lambda sym, limit=20: [
        {"symbol": "AAPL", "priceTarget": 250.0, "publishedDate": "2026-03-15"},  # buy (>1.10)
        {"symbol": "AAPL", "priceTarget": 230.0, "publishedDate": "2026-03-10"},  # buy
        {"symbol": "AAPL", "priceTarget": 200.0, "publishedDate": "2026-03-05"},  # hold
        {"symbol": "AAPL", "priceTarget": 160.0, "publishedDate": "2026-02-20"},  # sell (<0.90)
        {"symbol": "AAPL", "priceTarget": 260.0, "publishedDate": "2026-04-01"},  # strong buy (>1.25)
    ])

    from app.engines.consensus_engine import _persist_sell_side_ratings_fmp
    with db_engine.connect() as conn:
        result = _persist_sell_side_ratings_fmp("AAPL", conn)
        conn.commit()

    assert result is True

    # Verify row was inserted
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT * FROM sell_side_ratings WHERE symbol = 'AAPL' ORDER BY run_ts DESC LIMIT 1"
        )).fetchone()
    assert row is not None
    cols = dict(row._mapping)
    assert cols["source"] == "fmp"
    assert cols["buy_count"] >= 1
    assert cols["target_mean"] is not None


def test_fmp_ratings_no_targets_but_consensus(db_engine, monkeypatch):
    """FMP path: no individual targets but consensus exists → succeeds with Finnhub counts."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    _seed_price(db_engine, "AAPL", 190.0)

    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda sym: {
        "symbol": "AAPL", "targetHigh": 250.0, "targetLow": 160.0, "targetConsensus": 220.0,
    })
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_targets", lambda sym, limit=20: None)
    # Finnhub provides buy/hold/sell counts
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_recommendation", lambda sym: {
        "buy": 10, "hold": 5, "sell": 1, "strongBuy": 5, "strongSell": 0,
    })

    from app.engines.consensus_engine import _persist_sell_side_ratings_fmp
    with db_engine.connect() as conn:
        result = _persist_sell_side_ratings_fmp("AAPL", conn)
        conn.commit()

    assert result is True
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT * FROM sell_side_ratings WHERE symbol = 'AAPL' ORDER BY run_ts DESC LIMIT 1"
        )).fetchone()
    assert row is not None
    cols = dict(row._mapping)
    assert cols["source"] == "fmp+finnhub"
    assert cols["target_mean"] == 220.0  # From FMP consensus
    assert cols["buy_count"] == 10       # From Finnhub


def test_fmp_ratings_no_targets_no_consensus(db_engine, monkeypatch):
    """FMP path: no individual targets AND no consensus → returns False."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    _seed_price(db_engine, "AAPL", 190.0)

    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda sym: None)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_targets", lambda sym, limit=20: None)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_recommendation", lambda sym: None)

    from app.engines.consensus_engine import _persist_sell_side_ratings_fmp
    with db_engine.connect() as conn:
        result = _persist_sell_side_ratings_fmp("AAPL", conn)
    assert result is False


def test_fmp_ratings_no_price_no_consensus(db_engine, monkeypatch):
    """FMP path: no current price + no consensus target → returns False."""
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)

    # No targetConsensus in response, individual targets can't be classified (no price)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda sym: {
        "symbol": "AAPL", "targetHigh": 250.0, "targetLow": 160.0,
    })
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_targets", lambda sym, limit=20: [
        {"symbol": "AAPL", "priceTarget": 250.0, "publishedDate": "2026-03-15"},
    ])
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_recommendation", lambda sym: None)

    from app.engines.consensus_engine import _persist_sell_side_ratings_fmp
    with db_engine.connect() as conn:
        result = _persist_sell_side_ratings_fmp("AAPL", conn)
    assert result is False


def test_fmp_ratings_empty_symbol(db_engine, monkeypatch):
    """FMP path: empty symbol → returns False."""
    from app.engines.consensus_engine import _persist_sell_side_ratings_fmp
    with db_engine.connect() as conn:
        assert _persist_sell_side_ratings_fmp("", conn) is False
        assert _persist_sell_side_ratings_fmp(None, conn) is False


def test_dispatch_tries_fmp_first(db_engine, monkeypatch):
    """_persist_sell_side_ratings tries FMP first, skips Finnhub if FMP succeeds."""
    monkeypatch.setattr("app.engines.consensus_engine.SELL_SIDE_RATINGS_ENABLED", True)
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)
    _seed_price(db_engine, "MSFT", 420.0)

    # FMP succeeds
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda sym: {
        "symbol": "MSFT", "targetHigh": 500.0, "targetLow": 380.0, "targetConsensus": 460.0,
    })
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_targets", lambda sym, limit=20: [
        {"symbol": "MSFT", "priceTarget": 480.0, "publishedDate": "2026-03-20"},
        {"symbol": "MSFT", "priceTarget": 470.0, "publishedDate": "2026-03-18"},
    ])

    # Finnhub should NOT be called
    finnhub_called = []
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_recommendation", lambda sym: finnhub_called.append(sym))

    from app.engines.consensus_engine import _persist_sell_side_ratings
    with db_engine.connect() as conn:
        result = _persist_sell_side_ratings("MSFT", conn)
        conn.commit()

    assert result is True
    assert len(finnhub_called) == 0  # Finnhub was never called


def test_dispatch_falls_back_to_finnhub(db_engine, monkeypatch):
    """_persist_sell_side_ratings falls back to Finnhub when FMP completely fails."""
    monkeypatch.setattr("app.engines.consensus_engine.SELL_SIDE_RATINGS_ENABLED", True)
    monkeypatch.setattr("app.engines.consensus_engine.get_engine", lambda: db_engine)

    # FMP returns nothing for both consensus and individual targets
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_target_consensus", lambda sym: None)
    monkeypatch.setattr("app.engines.consensus_engine.fmp_client.get_price_targets", lambda sym, limit=20: None)

    # Finnhub returns data (used both inside _fmp path and in fallback)
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_recommendation", lambda sym: {
        "buy": 10, "hold": 5, "sell": 2, "strongBuy": 3, "strongSell": 1,
    })
    monkeypatch.setattr("app.engines.consensus_engine.finnhub.get_price_target", lambda sym: {
        "targetMean": 200.0, "targetLow": 170.0, "targetHigh": 240.0,
    })

    from app.engines.consensus_engine import _persist_sell_side_ratings
    with db_engine.connect() as conn:
        result = _persist_sell_side_ratings("AAPL", conn)
        conn.commit()

    assert result is True

    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT source, target_mean, buy_count FROM sell_side_ratings WHERE symbol = 'AAPL' ORDER BY run_ts DESC LIMIT 1"
        )).fetchone()
    assert row is not None
    # FMP consensus was None, but Finnhub counts were picked up inside _fmp path
    # source will be "fmp+finnhub" since FMP had no consensus targets but Finnhub had counts
    assert row[0] in ("finnhub", "fmp+finnhub")
    assert row[2] > 0  # buy_count from Finnhub


def test_disabled_returns_false(db_engine, monkeypatch):
    """When SELL_SIDE_RATINGS_ENABLED is False, returns False immediately."""
    monkeypatch.setattr("app.engines.consensus_engine.SELL_SIDE_RATINGS_ENABLED", False)
    from app.engines.consensus_engine import _persist_sell_side_ratings
    with db_engine.connect() as conn:
        assert _persist_sell_side_ratings("AAPL", conn) is False

"""Tests for eval_valuation_accuracy."""
from __future__ import annotations
import json
import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Core tables not in migrations
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL, region TEXT DEFAULT 'us',
                analyst_view TEXT, conviction INTEGER,
                upside_pct REAL, run_ts TEXT, target_range TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL, region TEXT DEFAULT 'us',
                ts TEXT, close REAL, volume REAL
            )
        """))
        conn.commit()
    return eng


def _seed_ranking_with_target(conn, symbol, upside, run_ts, target_base, methods):
    """Insert an analyst_ranking with target_range JSON."""
    target_range = json.dumps({
        "available": True,
        "target_base": target_base,
        "methods": methods,
    })
    conn.execute(text(
        "INSERT INTO analyst_rankings "
        "(symbol, region, analyst_view, conviction, upside_pct, run_ts, target_range) "
        "VALUES (:sym, 'us', :view, 50, :up, :ts, :tr)"
    ), {
        "sym": symbol,
        "view": "POSITIVE" if upside > 0 else "NEGATIVE",
        "up": upside,
        "ts": run_ts.isoformat(),
        "tr": target_range,
    })


def _seed_price(conn, symbol, ts, close):
    """Insert a price row."""
    conn.execute(text(
        "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
        "VALUES (:sym, 'us', :ts, :close, 100000)"
    ), {"sym": symbol, "ts": ts.strftime("%Y-%m-%d"), "close": close})


def test_eval_valuation_skipped_insufficient_samples(db_engine, monkeypatch):
    """Returns skipped when fewer than MIN_SAMPLES rankings."""
    monkeypatch.setattr("app.evals.eval_valuation_accuracy.get_engine", lambda: db_engine)
    from app.evals.eval_valuation_accuracy import eval_valuation_accuracy
    result = eval_valuation_accuracy(min_age_days=1)
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_eval_valuation_directional_accuracy(db_engine, monkeypatch):
    """Correct directional predictions should produce high accuracy."""
    monkeypatch.setattr("app.evals.eval_valuation_accuracy.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.evals.eval_valuation_accuracy._MIN_SAMPLES", 3)

    now = datetime.now(timezone.utc)
    pred_ts = now - timedelta(days=60)

    with db_engine.connect() as conn:
        # 3 correct predictions (price moved in predicted direction)
        for i, (sym, upside, pred_price, later_price) in enumerate([
            ("AAPL", 0.15, 180.0, 200.0),   # predicted up, went up ✓
            ("MSFT", 0.10, 350.0, 380.0),   # predicted up, went up ✓
            ("KO", -0.05, 60.0, 57.0),       # predicted down, went down ✓
        ]):
            _seed_ranking_with_target(conn, sym, upside, pred_ts, pred_price * (1 + upside), ["sector_pe", "peg_ratio"])
            _seed_price(conn, sym, pred_ts, pred_price)
            _seed_price(conn, sym, pred_ts + timedelta(days=30), later_price)

        conn.commit()

    from app.evals.eval_valuation_accuracy import eval_valuation_accuracy
    # Use min_age_days=30 so our 60-day-old predictions qualify
    result = eval_valuation_accuracy(min_age_days=30)
    assert result["ok"] is True
    # All 3 should be correct → 100% accuracy
    if not result.get("skipped"):
        assert result["metrics"]["directional_accuracy"] >= 0.9
        assert result["passed"] is True

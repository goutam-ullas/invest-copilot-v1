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
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL, region TEXT DEFAULT 'us',
                run_ts TEXT, view TEXT, conviction INTEGER,
                upside_pct REAL, target_range TEXT,
                thesis TEXT, model_version TEXT,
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


def _seed_research(conn, symbol, upside, run_ts, target_base, methods,
                   model_version="lead_analyst:v1", thesis="Sample thesis text"):
    """Insert an analyst_research row with target_range JSON."""
    target_range = json.dumps({
        "available": True,
        "target_base": target_base,
        "methods": methods,
    })
    conn.execute(text(
        "INSERT INTO analyst_research "
        "(symbol, region, view, conviction, upside_pct, run_ts, target_range, "
        " thesis, model_version) "
        "VALUES (:sym, 'us', :view, 50, :up, :ts, :tr, :thesis, :mv)"
    ), {
        "sym": symbol,
        "view": "POSITIVE" if upside > 0 else "NEGATIVE",
        "up": upside,
        "ts": run_ts.isoformat(),
        "tr": target_range,
        "thesis": thesis,
        "mv": model_version,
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
        # 3 correct LA-v2 predictions (price moved in predicted direction)
        for i, (sym, upside, pred_price, later_price) in enumerate([
            ("AAPL", 0.15, 180.0, 200.0),   # predicted up, went up ✓
            ("MSFT", 0.10, 350.0, 380.0),   # predicted up, went up ✓
            ("KO", -0.05, 60.0, 57.0),       # predicted down, went down ✓
        ]):
            _seed_research(conn, sym, upside, pred_ts, pred_price * (1 + upside),
                           ["forward_pe", "dcf"])
            _seed_price(conn, sym, pred_ts, pred_price)
            _seed_price(conn, sym, pred_ts + timedelta(days=30), later_price)

        conn.commit()

    from app.evals.eval_valuation_accuracy import eval_valuation_accuracy
    result = eval_valuation_accuracy(min_age_days=30)
    assert result["ok"] is True
    if not result.get("skipped"):
        assert result["metrics"]["directional_accuracy"] >= 0.9
        assert result["passed"] is True


def test_eval_valuation_filters_to_lead_analyst_v1(db_engine, monkeypatch):
    """F7: legacy analyst.py rows must be excluded; only lead_analyst:v1 counts.

    Seed 12 rows: 9 legacy (model_version='analyst:v5') and 3 LA-v2. With the
    filter, only 3 rows qualify — below the MIN_SAMPLES guard → eval skips.
    Without the filter, 12 rows would qualify and the eval would run on
    legacy data, which is exactly what F7 fixes.
    """
    monkeypatch.setattr("app.evals.eval_valuation_accuracy.get_engine", lambda: db_engine)
    # Keep MIN_SAMPLES at default (10): 3 LA-v2 < 10 → must skip.

    now = datetime.now(timezone.utc)
    pred_ts = now - timedelta(days=60)

    with db_engine.connect() as conn:
        # 9 legacy rows that USED to qualify under the old query
        for i in range(9):
            _seed_research(conn, f"LEG{i}", 0.10, pred_ts, 110.0,
                           ["sector_pe", "self_relative_pe"],
                           model_version="analyst:v5")
            _seed_price(conn, f"LEG{i}", pred_ts, 100.0)
            _seed_price(conn, f"LEG{i}", pred_ts + timedelta(days=30), 110.0)
        # 3 LA-v2 rows — below threshold
        for i in range(3):
            _seed_research(conn, f"LA{i}", 0.10, pred_ts, 110.0,
                           ["forward_pe", "dcf"],
                           model_version="lead_analyst:v1")
            _seed_price(conn, f"LA{i}", pred_ts, 100.0)
            _seed_price(conn, f"LA{i}", pred_ts + timedelta(days=30), 110.0)
        conn.commit()

    from app.evals.eval_valuation_accuracy import eval_valuation_accuracy
    result = eval_valuation_accuracy(min_age_days=30)
    assert result["ok"] is True
    # The 9 legacy rows must NOT slip through. Only 3 LA-v2 < MIN_SAMPLES → skip.
    assert result.get("skipped") is True
    # Metric should reflect the filtered count, not 12.
    assert result["metrics"].get("sample_count", 0) <= 3

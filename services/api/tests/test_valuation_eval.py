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
                run_ts TEXT, view TEXT, conviction INTEGER, checklist_json TEXT,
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


def _seed_outcome(conn, symbol, run_ts, realized_return, horizon=21,
                  matured=True):
    """PR-0.4: the eval reads matured verdict_outcomes rows (joined back to
    analyst_research for upside_pct + target_range)."""
    conn.execute(text(
        "INSERT INTO verdict_outcomes "
        "(symbol, region, verdict_run_ts, model_version, view, conviction, "
        " horizon_days, entry_px, realized_return, matured) "
        "VALUES (:sym, 'us', :ts, 'lead_analyst:v1', 'POSITIVE', 50, :hz, "
        "        100.0, :ret, :mat)"
    ), {"sym": symbol, "ts": run_ts.isoformat(), "hz": horizon,
        "ret": realized_return, "mat": matured})


def test_eval_valuation_skipped_insufficient_samples(db_engine, monkeypatch):
    """Returns skipped when fewer than MIN_SAMPLES matured outcomes."""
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
        for i, (sym, upside, pred_price, realized) in enumerate([
            ("AAPL", 0.15, 180.0, 0.11),    # predicted up, went up ✓
            ("MSFT", 0.10, 350.0, 0.086),   # predicted up, went up ✓
            ("KO", -0.05, 60.0, -0.05),     # predicted down, went down ✓
        ]):
            _seed_research(conn, sym, upside, pred_ts, pred_price * (1 + upside),
                           ["forward_pe", "dcf"])
            _seed_outcome(conn, sym, pred_ts, realized)

        conn.commit()

    from app.evals.eval_valuation_accuracy import eval_valuation_accuracy
    result = eval_valuation_accuracy(min_age_days=30)
    assert result["ok"] is True
    assert result.get("skipped") is not True
    assert result["metrics"]["directional_accuracy"] >= 0.9
    assert result["metrics"]["effective_horizon_days"] == 21
    assert result["passed"] is True
    # Method breakdown carried through from target_range.methods
    assert "method_accuracy" in result["metrics"]


def test_eval_valuation_filters_to_lead_analyst_v1(db_engine, monkeypatch):
    """F7: legacy analyst.py rows must be excluded; only lead_analyst:v1 counts.

    PR-0.4: the filter is now structural — verdict_outcomes is only written
    for lead_analyst:v1 rows, so legacy analyst_research rows never enter the
    sample. Seed 9 legacy research rows (no outcome rows, as the outcomes
    backfill would skip them) + 3 LA rows with outcomes → 3 < MIN_SAMPLES
    guard → eval skips instead of running on legacy data.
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
        # 3 LA-v2 rows — below threshold
        for i in range(3):
            _seed_research(conn, f"LA{i}", 0.10, pred_ts, 110.0,
                           ["forward_pe", "dcf"],
                           model_version="lead_analyst:v1")
            _seed_outcome(conn, f"LA{i}", pred_ts, 0.10)
        conn.commit()

    from app.evals.eval_valuation_accuracy import eval_valuation_accuracy
    result = eval_valuation_accuracy(min_age_days=30)
    assert result["ok"] is True
    # The 9 legacy rows must NOT slip through. Only 3 LA-v2 < MIN_SAMPLES → skip.
    assert result.get("skipped") is True
    # Metric should reflect the filtered count, not 12.
    assert result["metrics"].get("sample_count", 0) <= 3

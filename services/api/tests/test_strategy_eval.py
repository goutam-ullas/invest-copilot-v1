"""Tests for eval_strategy_outcomes and eval_diagnosis_accuracy."""
from __future__ import annotations
import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Core tables not in migrations — create manually for tests
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL, region TEXT DEFAULT 'us',
                ts TEXT, close REAL, volume REAL
            )
        """))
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
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, sector TEXT, industry TEXT,
                run_ts TEXT, score_total REAL, price REAL,
                market_cap REAL
            )
        """))
        conn.commit()
    return eng


def test_record_strategy_snapshot_no_trades(db_engine, monkeypatch):
    """record_strategy_snapshot returns skipped when no trades."""
    monkeypatch.setattr("app.evals.eval_strategy_outcomes.get_engine", lambda: db_engine)
    # Monkeypatch at the source module where it's imported from
    monkeypatch.setattr("app.engines.portfolio_strategy.generate_portfolio_strategy",
        lambda uid: {"ok": True, "trades": [], "diagnosis": {"portfolio_value": 100000}},
    )
    from app.evals.eval_strategy_outcomes import record_strategy_snapshot
    result = record_strategy_snapshot("test_user")
    assert result["ok"] is True
    assert result["recorded"] == 0


def test_record_strategy_snapshot_records_trades(db_engine, monkeypatch):
    """record_strategy_snapshot writes to DB."""
    import app.evals.eval_strategy_outcomes as mod
    monkeypatch.setattr(mod, "get_engine", lambda: db_engine)

    # Seed price data
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO market_price_daily (symbol, region, ts, close, volume) "
            "VALUES ('UBER', 'us', '2026-03-20', 85.0, 1000000)"
        ))
        conn.commit()

    # Monkeypatch the import inside the function
    fake_strategy = lambda uid: {
        "ok": True,
        "trades": [
            {"action": "TRIM", "symbol": "UBER", "current_weight_pct": 34.0,
             "target_weight_pct": 8.0, "dollar_amount": 120000, "reason": "concentration"},
        ],
        "diagnosis": {"portfolio_value": 500000},
    }
    monkeypatch.setattr("app.engines.portfolio_strategy.generate_portfolio_strategy", fake_strategy)

    result = mod.record_strategy_snapshot("test_user")
    assert result["ok"] is True
    assert result["recorded"] == 1

    # Verify in DB
    with db_engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM strategy_eval_snapshots")).fetchone()[0]
        assert count == 1


def test_eval_strategy_outcomes_skipped_no_data(db_engine, monkeypatch):
    """eval_strategy_outcomes returns skipped when no snapshots."""
    monkeypatch.setattr("app.evals.eval_strategy_outcomes.get_engine", lambda: db_engine)
    from app.evals.eval_strategy_outcomes import eval_strategy_outcomes
    result = eval_strategy_outcomes()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_eval_diagnosis_accuracy_no_users(db_engine, monkeypatch):
    """eval_diagnosis_accuracy skips when no portfolio users."""
    monkeypatch.setattr("app.evals.eval_diagnosis_accuracy.get_engine", lambda: db_engine)
    from app.evals.eval_diagnosis_accuracy import eval_diagnosis_accuracy
    result = eval_diagnosis_accuracy()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_eval_risk_accuracy_no_positions(db_engine, monkeypatch):
    """eval_risk_accuracy skips when no positions."""
    monkeypatch.setattr("app.evals.eval_risk_accuracy.get_engine", lambda: db_engine)
    from app.evals.eval_risk_accuracy import eval_risk_accuracy
    result = eval_risk_accuracy()
    assert result["ok"] is True
    assert result.get("skipped") is True

"""Tests for product_eval.py — recommendation P&L, short book alpha,
coverage completeness, and signal population rate."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test_product.db"
    eng = create_engine(f"sqlite:///{db_path}")
    with eng.connect() as conn:
        _create_tables(conn)
        conn.commit()
    return eng


def _create_tables(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS analyst_rankings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            analyst_view TEXT,
            conviction INTEGER,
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
            region TEXT DEFAULT 'us',
            ts TEXT NOT NULL,
            close REAL,
            volume REAL
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS coverage_universe (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT DEFAULT 'default',
            symbol TEXT NOT NULL,
            tier TEXT NOT NULL DEFAULT 'active_coverage',
            removed_at TEXT
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS forensic_signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            run_ts TEXT,
            beneish_m REAL,
            beneish_flag INTEGER DEFAULT 0
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS forward_models (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            run_ts TEXT,
            scenario_json TEXT,
            intrinsic_value_json TEXT
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS thesis_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            user_id TEXT DEFAULT 'default',
            view TEXT,
            conviction INTEGER,
            status TEXT DEFAULT 'active',
            thesis_json TEXT,
            created_at TEXT,
            updated_at TEXT
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS comps_analysis (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            run_ts TEXT,
            regression_r2 REAL,
            regression_implied_value REAL
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS company_knowledge (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            knowledge_type TEXT NOT NULL,
            content TEXT NOT NULL,
            confidence REAL DEFAULT 0.7,
            superseded INTEGER DEFAULT 0,
            updated_at TEXT
        )
    """))


def _ts(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def _seed_prices(conn, symbol: str, entry_days_ago: float, entry_price: float,
                 exit_days_ago: float, exit_price: float) -> None:
    conn.execute(text("""
        INSERT INTO market_price_daily (symbol, ts, close)
        VALUES (:sym, :ts, :close)
    """), {"sym": symbol, "ts": _ts(entry_days_ago)[:10], "close": entry_price})
    conn.execute(text("""
        INSERT INTO market_price_daily (symbol, ts, close)
        VALUES (:sym, :ts, :close)
    """), {"sym": symbol, "ts": _ts(exit_days_ago)[:10], "close": exit_price})


# ---------------------------------------------------------------------------
# eval_recommendation_pnl
# ---------------------------------------------------------------------------

def test_recommendation_pnl_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_recommendation_pnl
    result = eval_recommendation_pnl()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_recommendation_pnl_positive_returns(db_engine, monkeypatch):
    """12 POSITIVE recs with positive 60-day returns → passed=True."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_recommendation_pnl

    symbols = [f"BUY{i}" for i in range(12)]
    with db_engine.connect() as conn:
        for i, sym in enumerate(symbols):
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, run_ts)
                VALUES (:sym, 'POSITIVE', :ts)
            """), {"sym": sym, "ts": _ts(120 + i)})
            # Entry: 120+i days ago, Exit: 60+i days ago — price up 10%
            _seed_prices(conn, sym, 120 + i, 100.0, 60 + i, 110.0)
        conn.commit()

    result = eval_recommendation_pnl()
    assert result["ok"] is True
    assert result.get("skipped") is not True
    assert result["passed"] is True
    assert result["metrics"]["median_return_pct"] > 0


def test_recommendation_pnl_negative_returns(db_engine, monkeypatch):
    """12 POSITIVE recs with negative returns → passed=False."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_recommendation_pnl

    with db_engine.connect() as conn:
        for i in range(12):
            sym = f"DN{i}"
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, run_ts)
                VALUES (:sym, 'POSITIVE', :ts)
            """), {"sym": sym, "ts": _ts(120 + i)})
            # Price down 15%
            _seed_prices(conn, sym, 120 + i, 100.0, 60 + i, 85.0)
        conn.commit()

    result = eval_recommendation_pnl()
    assert result["ok"] is True
    assert result["passed"] is False
    assert len(result["failures"]) > 0


# ---------------------------------------------------------------------------
# eval_short_book_alpha
# ---------------------------------------------------------------------------

def test_short_book_alpha_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_short_book_alpha
    result = eval_short_book_alpha()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_short_book_alpha_correct_direction(db_engine, monkeypatch):
    """12 NEGATIVE-rated stocks that all declined → correct_direction_rate=1.0."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_short_book_alpha

    with db_engine.connect() as conn:
        for i in range(12):
            sym = f"SHORT{i}"
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, run_ts)
                VALUES (:sym, 'NEGATIVE', :ts)
            """), {"sym": sym, "ts": _ts(120 + i)})
            # Price declined
            _seed_prices(conn, sym, 120 + i, 100.0, 60 + i, 80.0)
        conn.commit()

    result = eval_short_book_alpha()
    assert result["ok"] is True
    assert result.get("skipped") is not True
    assert result["passed"] is True
    assert result["metrics"]["correct_direction_rate"] == 1.0


def test_short_book_alpha_wrong_direction(db_engine, monkeypatch):
    """12 NEGATIVE-rated stocks that all rose → passed=False."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_short_book_alpha

    with db_engine.connect() as conn:
        for i in range(12):
            sym = f"WRONG{i}"
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, run_ts)
                VALUES (:sym, 'NEGATIVE', :ts)
            """), {"sym": sym, "ts": _ts(120 + i)})
            _seed_prices(conn, sym, 120 + i, 100.0, 60 + i, 120.0)
        conn.commit()

    result = eval_short_book_alpha()
    assert result["ok"] is True
    assert result["passed"] is False


# ---------------------------------------------------------------------------
# eval_coverage_completeness
# ---------------------------------------------------------------------------

def test_coverage_completeness_no_active_symbols(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_coverage_completeness
    result = eval_coverage_completeness()
    if result.get("skipped"):
        pytest.skip("coverage_completeness deprecated")
    assert result["ok"] is True
    assert result["passed"] is False
    assert "no active_coverage symbols" in result["failures"][0]


def test_coverage_completeness_fully_populated(db_engine, monkeypatch):
    """2 active symbols with all 5 checks present → passed=True."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_coverage_completeness

    now = _ts(1)
    with db_engine.connect() as conn:
        for sym in ("AAPL", "MSFT"):
            conn.execute(text("INSERT INTO coverage_universe (symbol, tier) VALUES (:s, 'active_coverage')"),
                         {"s": sym})
            conn.execute(text("INSERT INTO forensic_signals (symbol, run_ts) VALUES (:s, :ts)"),
                         {"s": sym, "ts": now})
            conn.execute(text("INSERT INTO forward_models (symbol, run_ts) VALUES (:s, :ts)"),
                         {"s": sym, "ts": now})
            conn.execute(text("INSERT INTO thesis_versions (symbol, status) VALUES (:s, 'active')"),
                         {"s": sym})
            conn.execute(text("INSERT INTO comps_analysis (symbol, run_ts) VALUES (:s, :ts)"),
                         {"s": sym, "ts": now})
            conn.execute(text("INSERT INTO company_knowledge (symbol, knowledge_type, content) VALUES (:s, 'key_risk', 'x')"),
                         {"s": sym})
        conn.commit()

    result = eval_coverage_completeness()
    if result.get("skipped"):
        pytest.skip("coverage_completeness deprecated")
    assert result["ok"] is True
    assert result["passed"] is True
    assert result["metrics"]["overall_completeness_pct"] == 100.0


def test_coverage_completeness_partial(db_engine, monkeypatch):
    """1 active symbol with no data tables → passed=False."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_coverage_completeness

    with db_engine.connect() as conn:
        conn.execute(text("INSERT INTO coverage_universe (symbol, tier) VALUES ('NOPE', 'active_coverage')"))
        conn.commit()

    result = eval_coverage_completeness()
    if result.get("skipped"):
        pytest.skip("coverage_completeness deprecated")
    assert result["ok"] is True
    assert result["passed"] is False


# ---------------------------------------------------------------------------
# eval_signal_population_rate
# ---------------------------------------------------------------------------

def test_signal_population_rate_no_rows(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_signal_population_rate
    result = eval_signal_population_rate()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_signal_population_rate_good(db_engine, monkeypatch):
    """Analyst runs with 12 of 15 signals populated → passed=True."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_signal_population_rate

    # Build checklist with 12 signals in merged_signals
    keys = [
        "revenue_trend", "profitability_fcf", "balance_sheet", "guidance_outlook",
        "forward_estimate_signal", "earnings_accrual_signal", "interest_coverage_signal",
        "price_momentum_signal", "analyst_revision_signal", "insider_sentiment_signal",
        "short_interest_signal", "options_flow_signal",
    ]
    checklist = {"merged_signals": {k: {"label": "ok"} for k in keys}}

    with db_engine.connect() as conn:
        for i in range(20):
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, run_ts, checklist_json)
                VALUES (:sym, :ts, :cj)
            """), {"sym": f"TICK{i}", "ts": _ts(i), "cj": json.dumps(checklist)})
        conn.commit()

    result = eval_signal_population_rate()
    assert result["ok"] is True
    assert result.get("skipped") is not True
    assert result["passed"] is True
    assert result["metrics"]["avg_signals_populated"] == 12.0


def test_signal_population_rate_low(db_engine, monkeypatch):
    """Only 5 signals populated → passed=False."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_signal_population_rate

    keys = ["revenue_trend", "profitability_fcf", "balance_sheet",
            "guidance_outlook", "forward_estimate_signal"]
    checklist = {"merged_signals": {k: {"label": "ok"} for k in keys}}

    with db_engine.connect() as conn:
        for i in range(15):
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, run_ts, checklist_json)
                VALUES (:sym, :ts, :cj)
            """), {"sym": f"LOW{i}", "ts": _ts(i), "cj": json.dumps(checklist)})
        conn.commit()

    result = eval_signal_population_rate()
    assert result["ok"] is True
    assert result["passed"] is False
    assert result["metrics"]["avg_signals_populated"] == 5.0


# ---------------------------------------------------------------------------
# eval_profit_factor
# ---------------------------------------------------------------------------

def test_profit_factor_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_profit_factor
    result = eval_profit_factor()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_profit_factor_profitable(db_engine, monkeypatch):
    """12 BUY recs with 10% gains → profit_factor > 1.0."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_profit_factor

    with db_engine.connect() as conn:
        for i in range(12):
            sym = f"PF{i}"
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, run_ts)
                VALUES (:sym, 'POSITIVE', :ts)
            """), {"sym": sym, "ts": _ts(120 + i)})
            _seed_prices(conn, sym, 120 + i, 100.0, 60 + i, 110.0)
        conn.commit()

    result = eval_profit_factor()
    assert result["ok"] is True
    assert result.get("skipped") is not True
    assert result["passed"] is True
    assert result["metrics"]["profit_factor"] > 1.0


def test_profit_factor_unprofitable(db_engine, monkeypatch):
    """12 BUY recs with 15% losses → profit_factor < 1.0."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_profit_factor

    with db_engine.connect() as conn:
        for i in range(12):
            sym = f"LOS{i}"
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, run_ts)
                VALUES (:sym, 'POSITIVE', :ts)
            """), {"sym": sym, "ts": _ts(120 + i)})
            _seed_prices(conn, sym, 120 + i, 100.0, 60 + i, 85.0)
        conn.commit()

    result = eval_profit_factor()
    assert result["ok"] is True
    assert result["passed"] is False


# ---------------------------------------------------------------------------
# eval_win_loss_ratio
# ---------------------------------------------------------------------------

def test_win_loss_ratio_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_win_loss_ratio
    result = eval_win_loss_ratio()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_win_loss_ratio_good(db_engine, monkeypatch):
    """Mix of wins and losses with wins being larger → ratio > 1.0."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_win_loss_ratio

    with db_engine.connect() as conn:
        for i in range(12):
            sym = f"WL{i}"
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, run_ts)
                VALUES (:sym, 'POSITIVE', :ts)
            """), {"sym": sym, "ts": _ts(120 + i)})
            # 8 winners (+15%), 4 losers (-5%)
            if i < 8:
                _seed_prices(conn, sym, 120 + i, 100.0, 60 + i, 115.0)
            else:
                _seed_prices(conn, sym, 120 + i, 100.0, 60 + i, 95.0)
        conn.commit()

    result = eval_win_loss_ratio()
    assert result["ok"] is True
    assert result.get("skipped") is not True
    assert result["passed"] is True
    assert result["metrics"]["win_loss_ratio"] > 1.0
    assert result["metrics"]["hit_rate"] > 0.5


# ---------------------------------------------------------------------------
# eval_max_drawdown
# ---------------------------------------------------------------------------

def test_max_drawdown_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_max_drawdown
    result = eval_max_drawdown()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_max_drawdown_moderate(db_engine, monkeypatch):
    """12 BUY recs with positive returns → max_drawdown within threshold."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_max_drawdown

    with db_engine.connect() as conn:
        for i in range(12):
            sym = f"DD{i}"
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, run_ts)
                VALUES (:sym, 'POSITIVE', :ts)
            """), {"sym": sym, "ts": _ts(120 + i)})
            _seed_prices(conn, sym, 120 + i, 100.0, 60 + i, 110.0)
        conn.commit()

    result = eval_max_drawdown()
    assert result["ok"] is True
    assert result.get("skipped") is not True
    assert result["passed"] is True
    assert result["metrics"]["max_drawdown_pct"] >= -30


# ---------------------------------------------------------------------------
# eval_brier_score
# ---------------------------------------------------------------------------

def test_brier_score_no_data(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_brier_score
    result = eval_brier_score()
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_brier_score_well_calibrated(db_engine, monkeypatch):
    """High conviction + correct direction → good Brier score."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_brier_score

    with db_engine.connect() as conn:
        for i in range(12):
            sym = f"BR{i}"
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, conviction, run_ts)
                VALUES (:sym, 'POSITIVE', :conv, :ts)
            """), {"sym": sym, "conv": 80, "ts": _ts(120 + i)})
            # All correctly predicted (price up) with high conviction
            _seed_prices(conn, sym, 120 + i, 100.0, 30 + i, 115.0)
        conn.commit()

    result = eval_brier_score()
    assert result["ok"] is True
    assert result.get("skipped") is not True
    assert result["passed"] is True
    assert result["metrics"]["brier_score"] < 0.25


def test_brier_score_poorly_calibrated(db_engine, monkeypatch):
    """High conviction but all wrong → bad Brier score."""
    monkeypatch.setattr("app.evals.product_eval.get_engine", lambda: db_engine)
    from app.evals.product_eval import eval_brier_score

    with db_engine.connect() as conn:
        for i in range(12):
            sym = f"BAD{i}"
            conn.execute(text("""
                INSERT INTO analyst_rankings (symbol, analyst_view, conviction, run_ts)
                VALUES (:sym, 'POSITIVE', :conv, :ts)
            """), {"sym": sym, "conv": 90, "ts": _ts(120 + i)})
            # All wrong (price down) despite high conviction
            _seed_prices(conn, sym, 120 + i, 100.0, 30 + i, 80.0)
        conn.commit()

    result = eval_brier_score()
    assert result["ok"] is True
    assert result.get("skipped") is not True
    assert result["passed"] is False
    assert result["metrics"]["brier_score"] > 0.25

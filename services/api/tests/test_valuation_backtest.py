# tests/test_valuation_backtest.py
"""Tests for valuation_backtest.py — 7 industry-standard valuation quality metrics.

Each test seeds deterministic synthetic data where the mathematical outcome
is known by construction, avoiding circular logic.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _create_tables(conn) -> None:
    # PR-0.4: _fetch_eval_universe reads analyst_research (model_version-
    # filtered), no longer analyst_rankings.
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS analyst_research (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            view TEXT,
            conviction INTEGER,
            upside_pct REAL,
            run_ts TEXT,
            model_version TEXT,
            price_snapshot TEXT,
            target_range TEXT,
            checklist_json TEXT,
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
            volume REAL,
            UNIQUE(symbol, ts)
        )
    """))


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        _create_tables(conn)
        conn.commit()
    return eng


def _ts_ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _date_ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")


def _seed_ranking(conn, symbol: str, conviction: int, upside_pct: float,
                  days_ago: float, view: str = "POSITIVE", entry_price: float = 100.0,
                  model_version: str = "lead_analyst:v1"):
    snap = json.dumps({"price": entry_price})
    conn.execute(text("""
        INSERT INTO analyst_research
            (symbol, region, view, conviction, upside_pct, run_ts,
             model_version, price_snapshot)
        VALUES (:sym, 'us', :view, :conv, :upside, :run_ts, :mv, :snap)
    """), {"sym": symbol, "view": view, "conv": conviction,
           "upside": upside_pct, "run_ts": _ts_ago(days_ago), "snap": snap,
           "mv": model_version})


def _seed_price(conn, symbol: str, date_str: str, close: float):
    conn.execute(text("""
        INSERT OR IGNORE INTO market_price_daily (symbol, region, ts, close, volume)
        VALUES (:sym, 'us', :ts, :close, 1000)
    """), {"sym": symbol, "ts": date_str, "close": close})


# ---------------------------------------------------------------------------
# Helper to build record sets directly (bypassing DB for unit math tests)
# ---------------------------------------------------------------------------

def _make_record(symbol: str, upside_pct: float, realized: float,
                 conviction: int = 50, view: str = "POSITIVE",
                 horizon: int = 90, days_ago: int = 120,
                 spy_return: float | None = None) -> dict:
    """Create a record dict matching _fetch_eval_universe output."""
    run_dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
    rec = {
        "symbol": symbol,
        "run_dt": run_dt,
        "run_ts_str": run_dt.strftime("%Y-%m-%d"),
        "analyst_view": view,
        "conviction": conviction,
        "upside_pct": upside_pct,
        "entry_price": 100.0,
        "returns": {horizon: realized},
        "spy_returns": {},
    }
    if spy_return is not None:
        rec["spy_returns"][horizon] = spy_return
    return rec


# ===========================================================================
# 1. Empty / insufficient data
# ===========================================================================

def test_empty_tables_returns_skipped(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.valuation_backtest.get_engine", lambda: db_engine)
    from app.evals.valuation_backtest import eval_valuation_backtest
    result = eval_valuation_backtest(primary_horizon=90)
    assert result["ok"] is True
    assert result["skipped"] is True


def test_too_few_samples_skipped(db_engine, monkeypatch):
    monkeypatch.setattr("app.evals.valuation_backtest.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        for i in range(3):  # only 3, need >= 10
            _seed_ranking(conn, f"SYM{i}", 60, 0.10, days_ago=120)
            _seed_price(conn, f"SYM{i}", _date_ago(120), 100.0)
            _seed_price(conn, f"SYM{i}", _date_ago(30), 110.0)
        conn.commit()
    from app.evals.valuation_backtest import eval_valuation_backtest
    result = eval_valuation_backtest(primary_horizon=90)
    assert result["ok"] is True
    assert result["skipped"] is True


def test_immature_calls_excluded(db_engine, monkeypatch):
    """Calls from 60 days ago should not be evaluable for 90d horizon."""
    monkeypatch.setattr("app.evals.valuation_backtest.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        for i in range(15):
            _seed_ranking(conn, f"SYM{i}", 60, 0.10, days_ago=60)  # too recent for 90d
            _seed_price(conn, f"SYM{i}", _date_ago(60), 100.0)
        conn.commit()
    from app.evals.valuation_backtest import eval_valuation_backtest
    result = eval_valuation_backtest(primary_horizon=90)
    assert result["ok"] is True
    assert result["skipped"] is True


# ===========================================================================
# 2. Information Coefficient (IC)
# ===========================================================================

def test_ic_perfect_positive():
    """When upside_pct perfectly predicts return ranking, IC should be 1.0."""
    from app.evals.valuation_backtest import compute_information_coefficient
    # 20 stocks: upside = 5%, 10%, ..., 100%; realized = proportional
    records = []
    for i in range(20):
        upside = (i + 1) * 0.05
        realized = upside * 0.8  # proportional → same rank order
        records.append(_make_record(f"S{i:02d}", upside, realized, days_ago=150))
    result = compute_information_coefficient(records, horizon=90)
    assert result["ic"] is not None
    assert result["ic"] > 0.95  # should be ~1.0


def test_ic_perfect_negative():
    """When upside_pct inversely predicts returns, IC should be -1.0."""
    from app.evals.valuation_backtest import compute_information_coefficient
    records = []
    for i in range(20):
        upside = (i + 1) * 0.05
        realized = (20 - i) * 0.04  # reversed order
        records.append(_make_record(f"S{i:02d}", upside, realized, days_ago=150))
    result = compute_information_coefficient(records, horizon=90)
    assert result["ic"] is not None
    assert result["ic"] < -0.95


def test_ic_random_near_zero():
    """Alternating pattern with no consistent signal → IC near 0."""
    from app.evals.valuation_backtest import compute_information_coefficient
    records = []
    for i in range(20):
        upside = (i + 1) * 0.05
        # Alternating: even indices high return, odd low — breaks rank correlation
        realized = 0.30 if i % 2 == 0 else -0.10
        records.append(_make_record(f"S{i:02d}", upside, realized, days_ago=150))
    result = compute_information_coefficient(records, horizon=90)
    assert result["ic"] is not None
    assert abs(result["ic"]) < 0.5  # should be near 0


def test_icir_multiple_months():
    """IC computed across 3 months should produce a valid ICIR."""
    from app.evals.valuation_backtest import compute_information_coefficient
    records = []
    # Use explicit month dates to guarantee different YYYY-MM buckets
    base = datetime.now(timezone.utc)
    for month_offset in [0, 1, 2]:
        month_dt = base - timedelta(days=150 + month_offset * 35)
        for i in range(10):
            upside = (i + 1) * 0.05
            # Perturb returns slightly per month to get different (but high) ICs
            # Month 0: perfect correlation (IC=1.0)
            # Month 1: swap one adjacent pair (IC≈0.98)
            # Month 2: swap two pairs (IC≈0.96)
            realized = upside * 0.9
            if month_offset >= 1 and i == 0:
                realized = 2 * 0.05 * 0.9  # swap rank with i=1
            if month_offset >= 1 and i == 1:
                realized = 1 * 0.05 * 0.9
            if month_offset >= 2 and i == 8:
                realized = 10 * 0.05 * 0.9
            if month_offset >= 2 and i == 9:
                realized = 9 * 0.05 * 0.9
            rec = _make_record(f"S{i:02d}M{month_offset}", upside, realized, days_ago=150 + month_offset * 35)
            rec["run_dt"] = month_dt  # force distinct month
            records.append(rec)
    result = compute_information_coefficient(records, horizon=90)
    assert result["n_months"] >= 2
    assert result["ic"] is not None and result["ic"] > 0.5
    assert result["icir"] is not None


# ===========================================================================
# 3. Quintile Spread
# ===========================================================================

def test_quintile_spread_monotonic():
    """25 stocks with monotonic prediction→return → positive spread, monotonic."""
    from app.evals.valuation_backtest import compute_quintile_spread
    records = []
    for i in range(25):
        upside = -0.20 + i * 0.02  # -20% to +28%
        realized = upside * 0.7    # proportional
        records.append(_make_record(f"S{i:02d}", upside, realized))
    result = compute_quintile_spread(records, horizon=90)
    assert result["spread"] is not None
    assert result["spread"] > 0
    assert result["monotonic"] is True


def test_quintile_spread_inverted():
    """Inverted: higher predicted → lower realized → negative spread."""
    from app.evals.valuation_backtest import compute_quintile_spread
    records = []
    for i in range(25):
        upside = (i + 1) * 0.04
        realized = (25 - i) * 0.03  # inverted
        records.append(_make_record(f"S{i:02d}", upside, realized))
    result = compute_quintile_spread(records, horizon=90)
    assert result["spread"] is not None
    assert result["spread"] < 0


# ===========================================================================
# 4. Multi-Horizon Hit Rate
# ===========================================================================

def test_hit_rate_all_beat_spy():
    """10 BUY calls all outperform SPY → hit_rate=1.0."""
    from app.evals.valuation_backtest import compute_multi_horizon_hit_rate
    records = []
    for i in range(12):
        records.append(_make_record(
            f"S{i}", 0.10, realized=0.15, view="POSITIVE", spy_return=0.05
        ))
    result = compute_multi_horizon_hit_rate(records)
    assert result["90d"]["hit_rate"] == 1.0
    assert result["90d"]["beats"] == 12


def test_hit_rate_mixed():
    """6 beat SPY, 4 don't → hit_rate=0.6."""
    from app.evals.valuation_backtest import compute_multi_horizon_hit_rate
    records = []
    for i in range(10):
        realized = 0.12 if i < 6 else 0.02
        records.append(_make_record(
            f"S{i}", 0.10, realized=realized, view="POSITIVE", spy_return=0.05
        ))
    result = compute_multi_horizon_hit_rate(records)
    assert result["90d"]["hit_rate"] == 0.6
    assert result["90d"]["beats"] == 6


def test_hit_rate_horizon_maturity():
    """Records should appear at horizons where they have matured."""
    from app.evals.valuation_backtest import compute_multi_horizon_hit_rate
    records = []
    for i in range(12):
        rec = _make_record(f"S{i}", 0.10, realized=0.15, view="POSITIVE", spy_return=0.05)
        # Only has 90d return, not 30d or 180d
        records.append(rec)
    result = compute_multi_horizon_hit_rate(records)
    assert result["90d"]["hit_rate"] == 1.0
    # 30d and 180d should not have data since records only have 90d returns
    assert result["30d"].get("skipped") is True or result["30d"]["evaluated"] == 0


# ===========================================================================
# 5. Price Target MAE
# ===========================================================================

def test_mae_perfect_predictions():
    """Exact predictions → MAE = 0."""
    from app.evals.valuation_backtest import compute_price_target_mae
    records = [_make_record(f"S{i}", 0.10, 0.10) for i in range(15)]
    result = compute_price_target_mae(records, horizon=90)
    assert result["mae"] == 0.0


def test_mae_uniform_error():
    """All predictions off by exactly 10% → MAE = 0.10."""
    from app.evals.valuation_backtest import compute_price_target_mae
    records = [_make_record(f"S{i}", 0.20, 0.10) for i in range(15)]  # all off by +0.10
    result = compute_price_target_mae(records, horizon=90)
    assert result["mae"] == pytest.approx(0.10, abs=0.001)


# ===========================================================================
# 6. Calibration Curve
# ===========================================================================

def test_calibration_perfect_linear():
    """Perfect linear mapping: predicted = realized → slope ≈ 1.0."""
    from app.evals.valuation_backtest import compute_calibration_curve
    records = []
    # Spread across upside buckets
    upsides = [-0.15, -0.05, 0.05, 0.15, 0.25]
    for j, u in enumerate(upsides):
        for i in range(5):
            records.append(_make_record(f"S{j}_{i}", u, u))  # realized = predicted
    result = compute_calibration_curve(records, horizon=90)
    assert result["slope"] is not None
    assert result["slope"] > 0.8  # should be ~1.0
    assert result["r2"] is not None
    assert result["r2"] > 0.8


def test_calibration_flat():
    """No relationship: all buckets have same realized return → slope ≈ 0."""
    from app.evals.valuation_backtest import compute_calibration_curve
    records = []
    upsides = [-0.15, -0.05, 0.05, 0.15, 0.25]
    for j, u in enumerate(upsides):
        for i in range(5):
            records.append(_make_record(f"S{j}_{i}", u, 0.05))  # all realized = 5%
    result = compute_calibration_curve(records, horizon=90)
    assert result["slope"] is not None
    assert abs(result["slope"]) < 0.1  # should be ~0


# ===========================================================================
# 7. Conviction Directional Accuracy
# ===========================================================================

def test_conviction_accuracy_monotonic():
    """Higher conviction → higher directional accuracy."""
    from app.evals.valuation_backtest import compute_conviction_directional
    records = []
    # Low conviction (10): 50% accuracy (random direction)
    for i in range(10):
        realized = 0.10 if i < 5 else -0.10
        records.append(_make_record(f"L{i}", 0.05, realized, conviction=15))
    # High conviction (80): 90% accuracy
    for i in range(10):
        realized = 0.10 if i < 9 else -0.10
        records.append(_make_record(f"H{i}", 0.05, realized, conviction=80))
    result = compute_conviction_directional(records, horizon=90)
    low_acc = result.get("0-30", {}).get("accuracy")
    high_acc = result.get("70-100", {}).get("accuracy")
    assert low_acc is not None and high_acc is not None
    assert high_acc > low_acc


# ===========================================================================
# 8. Bias Measurement
# ===========================================================================

def test_bias_optimistic():
    """All predictions overshoot by ~10% → positive bias."""
    from app.evals.valuation_backtest import compute_bias_measurement
    records = [_make_record(f"S{i}", 0.20, 0.10) for i in range(15)]
    result = compute_bias_measurement(records, horizon=90)
    assert result["mean_bias"] is not None
    assert result["mean_bias"] == pytest.approx(0.10, abs=0.001)
    assert result["flagged"] is False  # 10% < 15% threshold


def test_bias_pessimistic():
    """All predictions undershoot → negative bias."""
    from app.evals.valuation_backtest import compute_bias_measurement
    records = [_make_record(f"S{i}", 0.05, 0.20) for i in range(15)]
    result = compute_bias_measurement(records, horizon=90)
    assert result["mean_bias"] is not None
    assert result["mean_bias"] == pytest.approx(-0.15, abs=0.001)
    assert result["flagged"] is False  # |-0.15| = 0.15, not > 0.15


# ===========================================================================
# 9. Full orchestrator (end-to-end with DB)
# ===========================================================================

def test_full_orchestrator(db_engine, monkeypatch):
    """30+ records across multiple symbols → all metric keys present, ok=True."""
    monkeypatch.setattr("app.evals.valuation_backtest.get_engine", lambda: db_engine)

    with db_engine.connect() as conn:
        for i in range(35):
            upside = -0.10 + i * 0.01  # -10% to +24%
            entry_price = 100.0
            realized_return = upside * 0.8  # proportional for monotonic relationship
            exit_price = entry_price * (1.0 + realized_return)

            sym = f"SYM{i:02d}"
            days_ago = 120 + (i % 5)  # slight variation
            _seed_ranking(conn, sym, conviction=30 + i * 2, upside_pct=upside,
                         days_ago=days_ago, view="POSITIVE" if upside > 0 else "NEGATIVE",
                         entry_price=entry_price)
            _seed_price(conn, sym, _date_ago(days_ago), entry_price)
            _seed_price(conn, sym, _date_ago(days_ago - 90), exit_price)  # 90d later
            # PR-0.4 liveness filter: symbol must be priced within 30d
            _seed_price(conn, sym, _date_ago(1), exit_price)

        # Seed SPY for benchmark
        _seed_price(conn, "SPY", _date_ago(150), 400.0)
        _seed_price(conn, "SPY", _date_ago(30), 420.0)
        conn.commit()

    from app.evals.valuation_backtest import eval_valuation_backtest
    result = eval_valuation_backtest(primary_horizon=90)

    assert result["ok"] is True
    assert result["skipped"] is False
    assert "metrics" in result
    m = result["metrics"]
    assert "information_coefficient" in m
    assert "quintile_spread" in m
    assert "hit_rates" in m
    assert "price_target_mae" in m
    assert "calibration" in m
    assert "conviction_directional" in m
    assert "bias" in m
    assert m["universe_size"] > 0
    assert m["primary_horizon_days"] == 90

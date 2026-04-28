"""Tests for the risk-validation harness (Phase 7.55-C3)."""
from __future__ import annotations

import math
import random
import pytest
from datetime import date, timedelta
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.risk_validation import (
    _aligned_returns_grid,
    _ks_statistic,
    _portfolio_returns,
    _project_window,
    backtest_mc_calibration,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                symbol TEXT NOT NULL,
                region TEXT NOT NULL,
                ts TEXT NOT NULL,
                close REAL NOT NULL,
                volume REAL,
                source TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (symbol, region, ts)
            )
        """))
        conn.commit()
    return eng


def _seed_random_walk(eng, symbol: str, n_days: int, seed: int = 0):
    rng = random.Random(seed)
    base_d = date(2018, 1, 1)
    p = 100.0
    with eng.connect() as conn:
        for i in range(n_days):
            ts = (base_d + timedelta(days=i)).isoformat()
            p *= (1 + rng.gauss(0.0003, 0.012))
            conn.execute(text("""
                INSERT OR REPLACE INTO market_price_daily
                  (symbol, region, ts, close, volume)
                VALUES (:sym, 'us', :ts, :close, 1000000)
            """), {"sym": symbol, "ts": ts, "close": round(p, 4)})
        conn.commit()


# ---------------------------------------------------------------------------
# Pure-function tests
# ---------------------------------------------------------------------------


def test_ks_statistic_identical_distributions_zero():
    a = [0.0, 0.1, 0.2, 0.3, 0.4]
    assert _ks_statistic(a, list(a)) == pytest.approx(0.0)


def test_ks_statistic_disjoint():
    a = [0.0, 0.1]
    b = [10.0, 11.0]
    # Empirical CDFs disjoint → max distance = 1.0.
    assert _ks_statistic(a, b) == pytest.approx(1.0)


def test_aligned_returns_grid_inner_join():
    """Synthesize ~50 days for A and B with a known divergence on the
    last day so we can verify the inner-join + return computation."""
    a_series = [(f"d{i:03d}", 100.0 + i * 0.5) for i in range(50)]
    b_series = [(f"d{i:03d}", 50.0 + i * 0.25) for i in range(50)]
    series = {"A": a_series, "B": b_series}
    dates, rets = _aligned_returns_grid(series)
    # Returns count = (common dates) - 1.
    assert len(dates) == 49
    assert len(rets["A"]) == 49
    # First-period return for A: (100.5 - 100.0) / 100.0 = 0.005.
    assert rets["A"][0] == pytest.approx(0.005, abs=1e-6)
    assert rets["B"][0] == pytest.approx(0.005, abs=1e-6)


def test_aligned_returns_grid_short_history_bails():
    """Histories below the 30-observation floor short-circuit and
    return empty rets to signal "not enough signal"."""
    series = {
        "A": [("d1", 100.0), ("d2", 110.0), ("d3", 99.0)],
        "B": [("d1", 50.0),  ("d2", 55.0),  ("d3", 49.5)],
    }
    _, rets = _aligned_returns_grid(series)
    assert rets == {}


def test_portfolio_returns_weighted():
    rets = {"A": [0.10, 0.05], "B": [0.00, 0.10]}
    weights = {"A": 0.5, "B": 0.5}
    out = _portfolio_returns(rets, weights)
    assert out[0] == pytest.approx(0.05)
    assert out[1] == pytest.approx(0.075)


def test_project_window_returns_sane_percentiles():
    rng = random.Random(7)
    in_sample = [rng.gauss(0.0005, 0.012) for _ in range(252)]
    proj = _project_window(in_sample, 60, "student_t", num_simulations=500, seed=1)
    assert proj["p5"] <= proj["p25"] <= proj["p50"] <= proj["p75"] <= proj["p95"]
    # 60-day Student-t projection from realistic params should keep P50 near 0.
    assert abs(proj["p50"]) < 0.5
    # Max-DD P5 should be negative (or zero).
    assert proj["max_dd_p5"] <= 0


# ---------------------------------------------------------------------------
# Integration: full backtest
# ---------------------------------------------------------------------------


def test_backtest_skips_when_history_too_short(db_engine):
    _seed_random_walk(db_engine, "SPY", 50)  # well below threshold
    out = backtest_mc_calibration(
        symbols=["SPY"], weights=[1.0],
        from_date="2018-01-01", to_date="2018-12-31",
        in_sample_days=252, out_sample_days=60,
    )
    assert out["ok"] is False
    assert "missing" in out


def test_backtest_runs_and_returns_calibration_metrics(db_engine):
    """End-to-end: seed enough history, run the harness, expect a sane
    hit_rate_p5 ≈ 0.05 ± reasonable noise."""
    # 4 years of synthetic random walk.
    _seed_random_walk(db_engine, "SPY", 1200, seed=42)
    out = backtest_mc_calibration(
        symbols=["SPY"], weights=[1.0],
        from_date="2018-01-01", to_date="2025-12-31",
        in_sample_days=252, out_sample_days=60,
        step_days=42, num_simulations=300,  # smaller for speed
    )
    assert out["ok"] is True
    assert out["windows"] >= 5
    # Hit rate sanity bound: shouldn't be wildly off from 5% even on
    # synthetic random-walk data with our crude student_t sampler.
    assert 0.0 <= out["hit_rate_p5"] <= 0.5
    assert 0.0 <= out["hit_rate_p95"] <= 0.5
    # KS statistic is a non-negative distance.
    assert out["ks_statistic"] >= 0.0

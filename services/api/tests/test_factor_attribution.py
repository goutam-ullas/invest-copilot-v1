"""Tests for the factor_attribution engine (Phase 7.55-B3)."""
from __future__ import annotations

import math
import random
import pytest
from datetime import date, timedelta
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.factor_attribution import (
    _ols_beta,
    _to_returns,
    _to_yield_diffs_bp,
    _align_pairs,
    compute_factor_betas,
    attribute_position_loss,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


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


def _seed_series(eng, symbol: str, values: list[float], start_d: date | None = None):
    start_d = start_d or date(2024, 1, 1)
    with eng.connect() as conn:
        for i, v in enumerate(values):
            ts = (start_d + timedelta(days=i)).isoformat()
            conn.execute(text("""
                INSERT OR REPLACE INTO market_price_daily
                  (symbol, region, ts, close, volume)
                VALUES (:sym, 'us', :ts, :close, 1000000)
            """), {"sym": symbol, "ts": ts, "close": v})
        conn.commit()


# ---------------------------------------------------------------------------
# Pure-function tests
# ---------------------------------------------------------------------------


def test_ols_beta_perfect_correlation():
    xs = [0.1, 0.2, 0.3, 0.4, 0.5] * 20  # 100 obs
    ys = [2 * x for x in xs]
    assert _ols_beta(xs, ys) == pytest.approx(2.0, abs=1e-9)


def test_ols_beta_below_min_observations_returns_zero():
    xs = [0.1, 0.2, 0.3]
    ys = [0.2, 0.4, 0.6]
    assert _ols_beta(xs, ys) == 0.0


def test_to_returns_basic():
    closes = [("d1", 100.0), ("d2", 110.0), ("d3", 99.0)]
    rets = _to_returns(closes)
    assert rets[0][1] == pytest.approx(0.1, abs=1e-9)
    assert rets[1][1] == pytest.approx(-0.1, abs=1e-9)


def test_to_yield_diffs_bp_converts_pct_to_bp():
    # ^TNX values are quoted in percent. Δ = 0.05% = 5bp.
    closes = [("d1", 4.20), ("d2", 4.25), ("d3", 4.10)]
    diffs = _to_yield_diffs_bp(closes)
    assert diffs[0][1] == pytest.approx(5.0, abs=1e-9)
    assert diffs[1][1] == pytest.approx(-15.0, abs=1e-9)


def test_align_pairs_inner_join():
    a = [("d1", 1.0), ("d2", 2.0), ("d3", 3.0)]
    b = [("d2", 20.0), ("d3", 30.0), ("d5", 50.0)]
    xs, ys = _align_pairs(a, b)
    assert xs == [2.0, 3.0]
    assert ys == [20.0, 30.0]


# ---------------------------------------------------------------------------
# attribute_position_loss
# ---------------------------------------------------------------------------


def test_attribute_position_loss_market_only():
    """No factor betas → all loss attributable to market."""
    out = attribute_position_loss(
        market_beta=1.0, rates_beta=0.0, credit_beta=0.0,
        market_shock=-0.30, rates_bp=200.0, credit_bp=50.0,
    )
    assert out["market"] == pytest.approx(-0.30)
    assert out["rates"] == 0.0
    assert out["credit"] == 0.0
    assert out["total"] == pytest.approx(-0.30)


def test_attribute_position_loss_rates_sensitive_bond_etf():
    """A bond ETF with rates_beta = -0.0005 (loses 5bp per 1bp rate move)
    in a +200bp rate spike should attribute most of the loss to rates."""
    out = attribute_position_loss(
        market_beta=0.1, rates_beta=-0.0005, credit_beta=0.0,
        market_shock=-0.05, rates_bp=200.0, credit_bp=0.0,
    )
    # market: 0.1 × -0.05 = -0.005; rates: -0.0005 × 200 = -0.10
    assert out["market"] == pytest.approx(-0.005)
    assert out["rates"] == pytest.approx(-0.10)
    assert abs(out["rates"]) > abs(out["market"]) * 10


def test_attribute_position_loss_credit_units_calibrated():
    """Phase 7.55-F-fix regression test: in a market_crash scenario
    (market_shock=-0.30, credit_bp=+250bp) with a typical equity
    credit_beta=0.5, the credit contribution should be a reasonable
    fraction of the market piece — NOT dominate it.

    Pre-fix bug: credit_beta × credit_bp = 0.5 × 250 = 125 (a 12,500%
    return, dwarfing market and producing nonsense like 'Market 0% ·
    Credit 100%' attribution.

    Post-fix: credit_bp is converted to an implied HY-LQD return diff
    (~-0.0875 for 250bp at the calibrated factor), so credit contrib =
    0.5 × -0.0875 ≈ -4.4%. Market contrib at β=1.0 = -30%. Market
    should dominate (~87/13 split)."""
    out = attribute_position_loss(
        market_beta=1.0, rates_beta=0.0, credit_beta=0.5,
        market_shock=-0.30, rates_bp=0.0, credit_bp=250.0,
    )
    assert abs(out["credit"]) < abs(out["market"]), (
        f"credit ({out['credit']}) should be smaller than market "
        f"({out['market']}) in a market_crash scenario"
    )
    # Credit should be in the single-digit-percent range, not >>100%.
    assert abs(out["credit"]) < 0.20, f"credit too large: {out['credit']}"
    # Market piece should still be ~-0.30 (β=1, shock=-0.30).
    assert out["market"] == pytest.approx(-0.30)
    # Sanity: attribution share — market should be the dominant factor.
    total = abs(out["market"]) + abs(out["rates"]) + abs(out["credit"])
    market_share = abs(out["market"]) / total
    assert market_share > 0.7, f"market should dominate, got share={market_share}"


def test_attribute_position_loss_crisis_blend_raises_market():
    out = attribute_position_loss(
        market_beta=0.5, rates_beta=0.0, credit_beta=0.0,
        market_shock=-0.30, crisis_beta_blend=0.7,
    )
    # effective beta = 0.5*(1-0.7) + 1.0*0.7 = 0.85
    assert out["market"] == pytest.approx(-0.30 * 0.85, abs=1e-9)


# ---------------------------------------------------------------------------
# compute_factor_betas integration
# ---------------------------------------------------------------------------


def test_compute_factor_betas_no_data_returns_zeros(db_engine):
    """Symbol with no historical data → zero betas (no signal)."""
    with db_engine.connect() as conn:
        out = compute_factor_betas(conn, "ZZZZ")
    assert out["rates_beta"] == 0.0
    assert out["credit_beta"] == 0.0


def test_compute_factor_betas_with_seeded_data(db_engine):
    """Seed a stock that moves perfectly inversely with rates and weakly
    with credit. Expect rates_beta < 0, credit_beta near 0."""
    rng = random.Random(42)
    # 70 trading-day-like series (above MIN_OBSERVATIONS=60).
    n = 70
    # ^TNX yields wandering around 4%
    tnx = [4.0]
    for _ in range(n - 1):
        tnx.append(tnx[-1] + rng.gauss(0, 0.03))
    # Stock that loses 0.5% per +1bp of rate change (big rate sensitivity).
    stock_prices = [100.0]
    for i in range(1, n):
        delta_bp = (tnx[i] - tnx[i - 1]) * 100
        # daily return = -0.005 × Δbp + small noise
        ret = -0.005 * delta_bp + rng.gauss(0, 0.001)
        stock_prices.append(stock_prices[-1] * (1 + ret))
    # HYG and LQD walk independently — credit beta should be ~0.
    hyg = [100.0]
    lqd = [100.0]
    for _ in range(n - 1):
        hyg.append(hyg[-1] * (1 + rng.gauss(0, 0.005)))
        lqd.append(lqd[-1] * (1 + rng.gauss(0, 0.003)))

    _seed_series(db_engine, "^TNX", tnx)
    _seed_series(db_engine, "HYG", hyg)
    _seed_series(db_engine, "LQD", lqd)
    _seed_series(db_engine, "TLT", stock_prices)  # rate-sensitive synthetic

    with db_engine.connect() as conn:
        out = compute_factor_betas(conn, "TLT")

    # Expect rates_beta near -0.005 (return-per-bp).
    assert out["rates_beta"] < 0, f"expected negative rates_beta, got {out['rates_beta']}"
    assert math.isclose(out["rates_beta"], -0.005, abs_tol=0.0015), out["rates_beta"]
    # Credit beta should be small in magnitude.
    assert abs(out["credit_beta"]) < 0.5

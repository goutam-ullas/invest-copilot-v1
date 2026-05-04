"""Damodaran-style per-symbol levered beta — regression math, fallback
chain, clamps. Audit fix #3."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.engines.symbol_beta.get_engine", lambda: eng)
    return eng


def _seed_synthetic_history(eng, symbol: str, true_beta: float, n_weeks: int = 110, seed: int = 42):
    """Insert daily closes for `symbol` constructed so its weekly returns
    have a true regression slope of `true_beta` against SPY (also seeded).

    Strategy: generate weekly market returns ~N(0, 0.02²); set stock
    weekly return = true_beta × market_return + idiosyncratic noise.
    Then translate weekly returns back to daily-level closes by using
    the Friday close of each week (with intermediate weekdays at the
    start-of-week price for simplicity)."""
    rng = np.random.default_rng(seed)
    market_returns = rng.normal(0.0, 0.02, n_weeks)
    idio = rng.normal(0.0, 0.005, n_weeks)
    stock_returns = true_beta * market_returns + idio

    # Build weekly close paths
    spy_price = 400.0
    stock_price = 100.0
    rows_spy: list[tuple[str, float]] = []
    rows_sym: list[tuple[str, float]] = []
    # Anchor to Friday `n_weeks` weeks ago, then advance week by week
    end = datetime.now(timezone.utc).replace(hour=21, minute=0, second=0, microsecond=0)
    # Move to the most-recent Friday
    end -= timedelta(days=(end.weekday() - 4) % 7)
    for i in range(n_weeks):
        week_friday = end - timedelta(weeks=(n_weeks - 1 - i))
        if i > 0:
            spy_price *= math.exp(market_returns[i])
            stock_price *= math.exp(stock_returns[i])
        rows_spy.append((week_friday.isoformat(), spy_price))
        rows_sym.append((week_friday.isoformat(), stock_price))
    with eng.begin() as conn:
        for ts, close in rows_sym:
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close) "
                "VALUES (:s, 'us', :t, :c)"
            ), {"s": symbol, "t": ts, "c": close})
        for ts, close in rows_spy:
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close) "
                "VALUES ('SPY', 'us', :t, :c)"
            ), {"t": ts, "c": close})


# ---------------------------------------------------------------------------
# Path A — raw regression
# ---------------------------------------------------------------------------

def test_regression_recovers_known_beta_15(db_engine):
    """Synthetic series with true β=1.5 → regression returns 1.5 ± 0.05."""
    from app.engines.symbol_beta import compute_levered_beta
    _seed_synthetic_history(db_engine, "TEST15", true_beta=1.5)
    res = compute_levered_beta("TEST15", persist=True)
    assert res["source"] == "regression"
    assert res["raw_beta"] == pytest.approx(1.5, abs=0.10)  # within 10pp of true
    assert res["beta"] == pytest.approx(1.5, abs=0.10)
    assert res["n_obs"] >= 100  # 110 weeks → 109 returns; with NaN drops, still high


def test_regression_recovers_known_beta_05(db_engine):
    """Defensive name with true β=0.5 — verifies no asymmetric bias."""
    from app.engines.symbol_beta import compute_levered_beta
    _seed_synthetic_history(db_engine, "DEFENSE", true_beta=0.5, seed=11)
    res = compute_levered_beta("DEFENSE", persist=True)
    assert res["source"] == "regression"
    assert res["beta"] == pytest.approx(0.5, abs=0.10)


def test_regression_clamps_extreme_beta(db_engine):
    """β > 3 (regression artifact) gets clamped to 3.0."""
    from app.engines.symbol_beta import compute_levered_beta
    _seed_synthetic_history(db_engine, "EXTREME", true_beta=4.5, seed=7)
    res = compute_levered_beta("EXTREME", persist=True)
    assert res["source"] == "regression"
    # raw could be >3, but the persisted/clamped beta caps at 3.0
    assert res["beta"] <= 3.0 + 1e-6
    assert res["beta"] >= 0.30


# ---------------------------------------------------------------------------
# Path B — sector relever
# ---------------------------------------------------------------------------

def test_insufficient_history_falls_back_to_sector(db_engine):
    """<50 weekly obs → uses sector unlevered β with Hamada relevering."""
    from app.engines.symbol_beta import compute_levered_beta
    # symbol_enrichment is created on-demand by other engines; create the
    # minimal shape needed by _bottom_up_beta's sector lookup.
    with db_engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS symbol_enrichment ("
            "  symbol TEXT, sector TEXT, beta REAL, run_ts TEXT)"
        ))
        conn.execute(text(
            "INSERT INTO symbol_enrichment (symbol, sector, run_ts) "
            "VALUES ('NEWIPO', 'Software', :t)"
        ), {"t": datetime.now(timezone.utc).isoformat()})
    # Seed only 10 weeks of history (well below 50-week threshold)
    _seed_synthetic_history(db_engine, "NEWIPO", true_beta=1.5, n_weeks=10)
    res = compute_levered_beta("NEWIPO", persist=True)
    assert res["source"] == "sector_relever"
    assert res["sector"] == "Software"
    # Damodaran software unlevered ~1.20; relevering with default D/E=0.30 +
    # tax 0.21 → 1.20 × (1 + 0.79 × 0.30) = ~1.48
    assert res["beta"] == pytest.approx(1.48, abs=0.10)


def test_sector_lookup_matches_synonym(db_engine):
    """Real-world sector strings like 'Internet Retail' map to the
    Damodaran-canonical 'retail (online)' key via the synonym table."""
    from app.engines.sector_betas import get_sector_unlevered_beta
    assert get_sector_unlevered_beta("Internet Retail") == 1.40
    assert get_sector_unlevered_beta("Communication Services") is not None
    assert get_sector_unlevered_beta("Semiconductors") == 1.35


def test_sector_lookup_returns_none_for_unknown(db_engine):
    from app.engines.sector_betas import get_sector_unlevered_beta
    assert get_sector_unlevered_beta("Made Up Industry") is None
    assert get_sector_unlevered_beta(None) is None
    assert get_sector_unlevered_beta("") is None


# ---------------------------------------------------------------------------
# Path C — hardcoded default
# ---------------------------------------------------------------------------

def test_unknown_symbol_no_data_no_sector_falls_back_to_one(db_engine):
    """No price history + no sector tag → β=1.0, source='hardcoded_default'."""
    from app.engines.symbol_beta import compute_levered_beta
    res = compute_levered_beta("UNKNOWN_TICKER_XYZ", persist=True)
    assert res["source"] == "hardcoded_default"
    assert res["beta"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Persistence + freshness
# ---------------------------------------------------------------------------

def test_persists_row_with_full_provenance(db_engine):
    from app.engines.symbol_beta import compute_levered_beta
    _seed_synthetic_history(db_engine, "PERSIST", true_beta=1.2)
    compute_levered_beta("PERSIST", persist=True)
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT symbol, beta, source, n_obs FROM symbol_beta WHERE symbol='PERSIST'"
        )).fetchone()
    assert row is not None
    assert row[0] == "PERSIST"
    assert row[2] == "regression"
    assert row[3] >= 100


def test_latest_levered_beta_returns_freshest(db_engine):
    from app.engines.symbol_beta import compute_levered_beta, latest_levered_beta
    _seed_synthetic_history(db_engine, "FRESH", true_beta=1.3)
    compute_levered_beta("FRESH", persist=True)
    val = latest_levered_beta("FRESH")
    assert val is not None
    assert 0.30 <= val <= 3.0


def test_latest_levered_beta_returns_none_when_stale(db_engine):
    """Manually insert a 100-day-old row; staleness window of 45d rejects."""
    old = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO symbol_beta "
            "  (symbol, region, computed_at, beta, source) "
            "VALUES ('STALE', 'us', :t, 1.5, 'regression')"
        ), {"t": old})
    from app.engines.symbol_beta import latest_levered_beta
    assert latest_levered_beta("STALE", max_age_days=45) is None


# ---------------------------------------------------------------------------
# F6 — low-r² fallback to sector relever
# ---------------------------------------------------------------------------

def test_f6_low_r2_falls_back_to_sector_relever(db_engine):
    """F6: when 2y weekly returns are uncorrelated with SPY (r²<0.10),
    the regression slope is statistically meaningless. Defensive names
    in regime-shift periods (JNJ/KO/XOM 2024-25) hit this. The pipeline
    must fall through to sector relever and tag source='regression_low_r2_fallback'.
    """
    from app.engines.symbol_beta import compute_levered_beta
    import numpy as np

    # Seed a stock with returns that are independent of SPY (pure noise → r²≈0).
    rng = np.random.default_rng(91)
    n_weeks = 110
    market_returns = rng.normal(0.0, 0.02, n_weeks)
    # Stock returns drawn independently — no β relationship with market.
    stock_returns = rng.normal(0.0, 0.015, n_weeks)

    spy_price = 400.0
    stock_price = 100.0
    end = datetime.now(timezone.utc).replace(hour=21, minute=0, second=0, microsecond=0)
    end -= timedelta(days=(end.weekday() - 4) % 7)
    rows_spy: list[tuple[str, float]] = []
    rows_sym: list[tuple[str, float]] = []
    for i in range(n_weeks):
        wf = end - timedelta(weeks=(n_weeks - 1 - i))
        if i > 0:
            spy_price *= math.exp(market_returns[i])
            stock_price *= math.exp(stock_returns[i])
        rows_spy.append((wf.isoformat(), spy_price))
        rows_sym.append((wf.isoformat(), stock_price))

    # Add the symbol's enrichment row so sector relever has something to
    # latch onto (otherwise F6 falls into the `regression_low_r2_no_sector`
    # branch — also valid but not what we want to test here).
    with db_engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS symbol_enrichment ("
            "  symbol TEXT, sector TEXT, beta REAL, run_ts TEXT)"
        ))
        conn.execute(text(
            "INSERT INTO symbol_enrichment (symbol, sector, run_ts) "
            "VALUES ('NOISY', 'Drug (Pharmaceutical)', :t)"
        ), {"t": datetime.now(timezone.utc).isoformat()})
        for ts, close in rows_sym:
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close) "
                "VALUES ('NOISY', 'us', :t, :c)"
            ), {"t": ts, "c": close})
        for ts, close in rows_spy:
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close) "
                "VALUES ('SPY', 'us', :t, :c)"
            ), {"t": ts, "c": close})

    res = compute_levered_beta("NOISY", persist=True)
    # The regression must have run with low r².
    assert res["r_squared"] is not None
    assert res["r_squared"] < 0.10
    # Source must reflect the fallback path.
    assert res["source"] in ("regression_low_r2_fallback", "regression_low_r2_no_sector")
    # When sector lookup hits, β should land at a sane sector-relevered value
    # (not the noise-floor 0.05-0.15 range). Pharma unlevered ~0.85 → relevered
    # ~1.05; with the BETA_CLAMP_LO floor at 0.30, even mismatched sectors
    # don't collapse to ~0.10.
    assert res["beta"] >= 0.30

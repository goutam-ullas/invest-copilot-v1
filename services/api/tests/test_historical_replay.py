"""Tests for the historical replay engine (Phase 7.55-A1)."""
from __future__ import annotations

import pytest
from datetime import date, timedelta
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.historical_replay import (
    SCENARIOS,
    list_scenarios,
    replay_scenario,
    _compute_drawdown_analytics,
    _normalize_series,
    _forward_fill_to_axis,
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


def _seed_position(eng, user_id: str, symbol: str, value: float):
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT OR REPLACE INTO portfolio_positions
              (user_id, account_id, symbol, qty, mkt_price, mkt_value)
            VALUES (:uid, 'acct1', :sym, 1, :v, :v)
        """), {"uid": user_id, "sym": symbol, "v": value})
        conn.commit()


def _seed_prices(eng, symbol: str, start: str, prices: list[float]):
    """Seed N daily closes starting from `start` for `symbol`."""
    start_d = date.fromisoformat(start)
    with eng.connect() as conn:
        for i, px in enumerate(prices):
            ts = (start_d + timedelta(days=i)).isoformat()
            conn.execute(text("""
                INSERT OR REPLACE INTO market_price_daily
                  (symbol, region, ts, close, volume)
                VALUES (:sym, 'us', :ts, :close, 1000000)
            """), {"sym": symbol, "ts": ts, "close": px})
        conn.commit()


# ---------------------------------------------------------------------------
# Pure-function unit tests
# ---------------------------------------------------------------------------


def test_normalize_series_anchors_at_one():
    out = _normalize_series([("2020-01-01", 200.0), ("2020-01-02", 220.0)])
    assert out[0] == ("2020-01-01", 1.0)
    assert out[1][1] == pytest.approx(1.1)


def test_normalize_series_handles_empty():
    assert _normalize_series([]) == []


def test_forward_fill_basic():
    series = [("2020-01-01", 1.0), ("2020-01-03", 1.2)]
    axis = ["2020-01-01", "2020-01-02", "2020-01-03"]
    out = _forward_fill_to_axis(series, axis)
    assert out == [1.0, 1.0, 1.2]


def test_drawdown_recovers():
    nav = [
        {"ts": "d1", "value": 100.0},
        {"ts": "d2", "value": 80.0},   # -20% drawdown
        {"ts": "d3", "value": 90.0},
        {"ts": "d4", "value": 105.0},  # recovered + above peak
    ]
    res = _compute_drawdown_analytics(nav)
    assert res["max_drawdown_pct"] == pytest.approx(-20.0)
    assert res["max_drawdown_date"] == "d2"
    assert res["recovery_status"] == "recovered"
    # 2 days from trough (d2) to recovery (d4)
    assert res["time_to_recover_days"] == 2


def test_drawdown_still_underwater():
    nav = [
        {"ts": "d1", "value": 100.0},
        {"ts": "d2", "value": 70.0},
        {"ts": "d3", "value": 75.0},
    ]
    res = _compute_drawdown_analytics(nav)
    assert res["max_drawdown_pct"] == pytest.approx(-30.0)
    assert res["recovery_status"] == "still_underwater"
    assert res["time_to_recover_days"] is None


def test_drawdown_no_drawdown():
    nav = [
        {"ts": "d1", "value": 100.0},
        {"ts": "d2", "value": 105.0},
        {"ts": "d3", "value": 110.0},
    ]
    res = _compute_drawdown_analytics(nav)
    assert res["recovery_status"] == "no_drawdown"
    assert res["max_drawdown_pct"] == 0.0


# ---------------------------------------------------------------------------
# Scenario library
# ---------------------------------------------------------------------------


def test_list_scenarios_shape():
    items = list_scenarios()
    assert len(items) == len(SCENARIOS)
    for it in items:
        assert {"id", "label", "start", "end", "benchmark_return_pct"} <= it.keys()


# ---------------------------------------------------------------------------
# replay_scenario integration
# ---------------------------------------------------------------------------


def test_replay_no_holdings_returns_error(db_engine):
    with db_engine.connect() as conn:
        out = replay_scenario(conn, "test_user", "2020_covid")
    assert out.get("error") == "No portfolio data"


def test_replay_full_observed_portfolio(db_engine):
    """Single holding with full price history during the COVID window
    should produce a daily NAV curve, the right per-position return, and
    zero fallback symbols."""
    user = "test_user"
    _seed_position(db_engine, user, "AAPL", 1000.0)

    # Synthetic AAPL prices Feb-Mar 2020 (anchored to real start date so
    # the engine accepts them — values are simplified, not real closes).
    # Path: 100 -> 90 -> 80 -> 95 (worst draw -20%, recovers to -5%)
    _seed_prices(db_engine, "AAPL", "2020-02-19", [100.0, 90.0, 80.0, 95.0])
    # SPY benchmark needs same date axis.
    _seed_prices(db_engine, "SPY", "2020-02-19", [300.0, 280.0, 250.0, 270.0])

    # Override scenario window to match seeded dates.
    SCENARIOS["__test_covid__"] = {
        "label": "Test COVID",
        "start": "2020-02-19",
        "end": "2020-02-22",
        "spy_return": -0.10,
    }
    try:
        with db_engine.connect() as conn:
            out = replay_scenario(conn, user, "__test_covid__")
    finally:
        SCENARIOS.pop("__test_covid__", None)

    assert out["type"] == "historical_scenario"
    assert out["coverage"]["fallback_count"] == 0
    assert out["coverage"]["observed_count"] == 1
    assert len(out["daily_nav"]) == 4
    # AAPL went 100 -> 95: portfolio_return ≈ -5%.
    assert out["portfolio_return_pct"] == pytest.approx(-5.0, abs=0.5)
    # Max drawdown reached at day 3 (-20%).
    assert out["max_drawdown_pct"] == pytest.approx(-20.0, abs=0.5)
    assert out["recovery_status"] in {"recovered", "still_underwater"}


def test_replay_overlay_rebalance(db_engine):
    """Overlay reduces existing weights and adds the target symbol with
    the freed weight. Result reflects the counterfactual."""
    user = "test_user"
    _seed_position(db_engine, user, "SPY", 1000.0)  # 100% SPY
    # SPY drops 30%, AGG (bonds) rallies 5%.
    _seed_prices(db_engine, "SPY", "2020-02-19", [300.0, 250.0, 220.0, 210.0])
    _seed_prices(db_engine, "AGG", "2020-02-19", [110.0, 111.0, 113.0, 115.5])

    SCENARIOS["__test_covid__"] = {
        "label": "Test COVID",
        "start": "2020-02-19",
        "end": "2020-02-22",
        "spy_return": -0.30,
    }
    try:
        # 100% SPY → -30%
        with db_engine.connect() as conn:
            base = replay_scenario(conn, user, "__test_covid__")
            # Counterfactual: 30% AGG, 70% SPY → much milder loss.
            cf = replay_scenario(
                conn, user, "__test_covid__",
                overlay={"swap_pct": 0.30, "target_symbol": "AGG"},
            )
    finally:
        SCENARIOS.pop("__test_covid__", None)

    assert base["overlay"] is None
    assert base["portfolio_return_pct"] == pytest.approx(-30.0, abs=0.5)

    assert cf["overlay"] is not None
    assert cf["overlay"]["target_symbol"] == "AGG"
    assert cf["overlay"]["swap_pct"] == 30.0
    # 0.7 × -30% + 0.3 × +5% = -19.5%
    assert cf["portfolio_return_pct"] == pytest.approx(-19.5, abs=1.0)


def test_replay_custom_window(db_engine):
    """Custom window overrides the named scenario and computes the SPY
    period return from the loaded series."""
    user = "test_user"
    _seed_position(db_engine, user, "AAPL", 1000.0)
    _seed_prices(db_engine, "AAPL", "2024-06-01", [100.0, 110.0, 105.0])
    # SPY: 300 -> 270 (-10%)
    _seed_prices(db_engine, "SPY", "2024-06-01", [300.0, 285.0, 270.0])

    with db_engine.connect() as conn:
        out = replay_scenario(
            conn,
            user,
            "ignored",
            custom_window={
                "start": "2024-06-01",
                "end": "2024-06-03",
                "label": "Test custom window",
            },
        )

    assert out["scenario"] == "Test custom window"
    # SPY return is computed from the series, not from a default.
    assert out["benchmark_return_pct"] == pytest.approx(-10.0, abs=0.5)
    # AAPL went 100 -> 105: +5%.
    assert out["portfolio_return_pct"] == pytest.approx(5.0, abs=0.5)


def test_replay_fallback_symbol_flagged(db_engine):
    """A holding with NO price data during the window should be flagged
    in coverage and modeled with the SPY series."""
    user = "test_user"
    _seed_position(db_engine, user, "COIN", 1000.0)  # no prices seeded
    # SPY only.
    _seed_prices(db_engine, "SPY", "2020-02-19", [300.0, 280.0, 250.0, 270.0])

    SCENARIOS["__test_covid__"] = {
        "label": "Test COVID",
        "start": "2020-02-19",
        "end": "2020-02-22",
        "spy_return": -0.10,
    }
    try:
        with db_engine.connect() as conn:
            out = replay_scenario(conn, user, "__test_covid__")
    finally:
        SCENARIOS.pop("__test_covid__", None)

    assert out["coverage"]["fallback_count"] == 1
    assert "COIN" in out["coverage"]["fallback_symbols"]
    # COIN modeled with SPY → period return matches scenario benchmark.
    assert out["portfolio_return_pct"] == pytest.approx(-10.0, abs=0.5)
    # Methodology copy must mention the fallback.
    assert "no price history" in out["methodology"]

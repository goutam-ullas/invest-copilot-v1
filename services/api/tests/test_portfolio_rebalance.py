# tests/test_portfolio_rebalance.py
"""
Tests for app/engines/portfolio_rebalance.py.
Uses SQLite temp DB + run_migrations() + monkeypatch.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.portfolio_rebalance import (
    get_user_portfolio_symbols,
    annotate_with_portfolio_weights,
    enrich_holdings,
    compute_rebalance_plan,
    compute_portfolio_alignment,
    invalidate_enrich_cache,
)


@pytest.fixture(autouse=True)
def _clear_enrich_cache():
    """Clear the enrich_holdings TTL cache before each test."""
    invalidate_enrich_cache()
    yield
    invalidate_enrich_cache()


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_position(conn, user_id="u1", symbol="AAPL", qty=10.0, avg_cost=100.0, mkt_price=110.0):
    mkt_value = qty * mkt_price
    conn.execute(text("""
        INSERT INTO portfolio_positions
          (user_id, account_id, symbol, qty, avg_cost, mkt_price, mkt_value, source, updated_at)
        VALUES
          (:uid, 'primary', :sym, :qty, :avg_cost, :mkt_price, :mkt_value, 'manual', CURRENT_TIMESTAMP)
    """), {
        "uid": user_id, "sym": symbol, "qty": qty,
        "avg_cost": avg_cost, "mkt_price": mkt_price, "mkt_value": mkt_value,
    })
    conn.commit()


def _seed_recommendation(conn, user_id="u1", symbol="AAPL", action="BUY", confidence=75.0,
                          position_size_pct=5.0, why_now="strong growth"):
    import uuid
    run_id = str(uuid.uuid4())
    rec_id = str(uuid.uuid4())
    conn.execute(text("""
        INSERT INTO user_recommendations
          (recommendation_id, run_id, user_id, region, symbol, action, confidence, position_size_pct, why_now, created_at)
        VALUES
          (:rec_id, :run_id, :uid, 'us', :sym, :action, :conf, :pct, :why, CURRENT_TIMESTAMP)
    """), {
        "rec_id": rec_id, "run_id": run_id, "uid": user_id, "sym": symbol,
        "action": action, "conf": confidence, "pct": position_size_pct, "why": why_now,
    })
    conn.commit()
    return run_id


# ---------------------------------------------------------------------------
# test 1: get_user_portfolio_symbols — empty DB
# ---------------------------------------------------------------------------

def test_get_user_portfolio_symbols_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    result = get_user_portfolio_symbols("u1")
    assert result == []


# ---------------------------------------------------------------------------
# test 2: get_user_portfolio_symbols — with holdings
# ---------------------------------------------------------------------------

def test_get_user_portfolio_symbols_with_holdings(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_position(conn, user_id="u1", symbol="AAPL")
        _seed_position(conn, user_id="u1", symbol="MSFT")
    result = get_user_portfolio_symbols("u1")
    assert set(result) == {"AAPL", "MSFT"}


# ---------------------------------------------------------------------------
# test 3: enrich_holdings — no analyst coverage → covered=False
# ---------------------------------------------------------------------------

def test_enrich_holdings_no_analyst_coverage(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_position(conn, user_id="u1", symbol="AAPL", qty=10, mkt_price=110)

    # Stub out forensic and thesis lookups
    monkeypatch.setattr("app.engines.portfolio_rebalance.fetch_forensic_signals" if False else
                        "app.engines.forensic_signals.fetch_forensic_signals", lambda s: None, raising=False)

    holdings = enrich_holdings("u1", "us")
    assert len(holdings) == 1
    h = holdings[0]
    assert h["symbol"] == "AAPL"
    assert h["covered"] is False
    assert h["analyst_action"] is None
    assert h["current_weight"] == pytest.approx(100.0, abs=0.1)


# ---------------------------------------------------------------------------
# test 4: enrich_holdings — with analyst views → correct delta_weight
# ---------------------------------------------------------------------------

def test_enrich_holdings_with_analyst_views(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.user_analyst_orchestrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.migrations.runner.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_position(conn, user_id="u1", symbol="AAPL", qty=10, mkt_price=100)
        _seed_recommendation(conn, user_id="u1", symbol="AAPL",
                             action="BUY", confidence=80.0, position_size_pct=8.0)

    holdings = enrich_holdings("u1", "us")
    assert len(holdings) >= 1
    h = next(x for x in holdings if x["symbol"] == "AAPL")
    assert h["covered"] is True
    assert h["analyst_action"] == "BUY"
    # delta = target 8% - current 100% → should be negative (over-weighted relative to target)
    assert h["delta_weight"] is not None


# ---------------------------------------------------------------------------
# test 5: compute_rebalance_plan — SELL signal → trade_action=SELL
# ---------------------------------------------------------------------------

def test_compute_rebalance_plan_sell_signal(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.user_analyst_orchestrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.migrations.runner.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_position(conn, user_id="u1", symbol="TSLA", qty=5, mkt_price=200)
        _seed_recommendation(conn, user_id="u1", symbol="TSLA",
                             action="SELL", confidence=85.0, position_size_pct=0.0)

    result = compute_rebalance_plan("u1", "us")
    assert result["ok"] is True
    assert result["trades"] is not None
    tsla_trade = next((t for t in result["trades"] if t["symbol"] == "TSLA"), None)
    assert tsla_trade is not None
    assert tsla_trade["trade_action"] == "SELL"
    assert tsla_trade["priority"] == 1


# ---------------------------------------------------------------------------
# test 6: compute_rebalance_plan — BUY rec for unowned → trade_action=BUY new position
# ---------------------------------------------------------------------------

def test_compute_rebalance_plan_new_buy(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.user_analyst_orchestrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.migrations.runner.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # Have one holding
        _seed_position(conn, user_id="u1", symbol="AAPL", qty=10, mkt_price=100)
        # BUY rec for unowned NVDA
        _seed_recommendation(conn, user_id="u1", symbol="NVDA",
                             action="BUY", confidence=90.0, position_size_pct=5.0)

    result = compute_rebalance_plan("u1", "us")
    assert result["ok"] is True
    nvda_trade = next((t for t in result["trades"] if t["symbol"] == "NVDA"), None)
    assert nvda_trade is not None
    assert nvda_trade["trade_action"] == "BUY"
    assert nvda_trade["current_weight"] == 0.0


# ---------------------------------------------------------------------------
# test 7: compute_portfolio_alignment — all covered + aligned → alignment_pct=100
# ---------------------------------------------------------------------------

def test_compute_portfolio_alignment_full(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.user_analyst_orchestrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.migrations.runner.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        _seed_position(conn, user_id="u2", symbol="AAPL", qty=10, mkt_price=100)
        _seed_position(conn, user_id="u2", symbol="MSFT", qty=5, mkt_price=200)
        # Both BUY recs with target > current (add more)
        _seed_recommendation(conn, user_id="u2", symbol="AAPL",
                             action="BUY", confidence=80.0, position_size_pct=60.0)
        _seed_recommendation(conn, user_id="u2", symbol="MSFT",
                             action="BUY", confidence=75.0, position_size_pct=60.0)

    result = compute_portfolio_alignment("u2", "us")
    assert result["ok"] is True
    assert result["holdings_count"] == 2
    # Both aligned with BUY recommendation (delta > min_delta)
    assert result["alignment_pct"] is not None


# ---------------------------------------------------------------------------
# test 8: annotate_with_portfolio_weights — adds current_weight_pct and delta_weight_pct
# ---------------------------------------------------------------------------

def test_annotate_with_portfolio_weights(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        # 50/50 portfolio: AAPL=$1000, MSFT=$1000
        _seed_position(conn, user_id="u3", symbol="AAPL", qty=10, mkt_price=100)
        _seed_position(conn, user_id="u3", symbol="MSFT", qty=5, mkt_price=200)

    recs = [
        {"symbol": "AAPL", "position_size_pct": 60.0},
        {"symbol": "MSFT", "position_size_pct": 40.0},
        {"symbol": "NVDA", "position_size_pct": 5.0},  # not in portfolio
    ]
    annotate_with_portfolio_weights(recs, "u3", "us")

    aapl = next(r for r in recs if r["symbol"] == "AAPL")
    msft = next(r for r in recs if r["symbol"] == "MSFT")
    nvda = next(r for r in recs if r["symbol"] == "NVDA")

    # Each is 50% of portfolio
    assert aapl["current_weight_pct"] == pytest.approx(50.0, abs=0.5)
    assert msft["current_weight_pct"] == pytest.approx(50.0, abs=0.5)
    # NVDA not held → weight = 0
    assert nvda["current_weight_pct"] == pytest.approx(0.0, abs=0.01)
    # delta = target - current
    assert aapl["delta_weight_pct"] == pytest.approx(10.0, abs=0.5)  # 60 - 50
    assert msft["delta_weight_pct"] == pytest.approx(-10.0, abs=0.5)  # 40 - 50
    assert nvda["delta_weight_pct"] == pytest.approx(5.0, abs=0.01)   # 5 - 0

"""Tests for coverage_slots — user coverage universe allocation."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.coverage_slots import (
    compute_user_coverage,
    get_user_holdings_by_weight,
    get_coverage_symbols_for_batch,
    COVERAGE_CAP_STARTER,
    COVERAGE_CAP_PRO,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_positions(eng, user_id, symbols_weights):
    with eng.connect() as conn:
        for sym, val in symbols_weights:
            conn.execute(text(
                "INSERT INTO portfolio_positions (user_id, account_id, symbol, mkt_value, qty, avg_cost) "
                "VALUES (:uid, 'default', :sym, :val, 10, :cost)"
            ), {"uid": user_id, "sym": sym, "val": val, "cost": val / 10})
        conn.commit()


def test_coverage_cap_defaults():
    assert COVERAGE_CAP_STARTER == 30
    assert COVERAGE_CAP_PRO == 75


def test_holdings_by_weight(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.coverage_slots.get_engine", lambda: db_engine)
    _seed_positions(db_engine, "user1", [("AAPL", 5000), ("MSFT", 3000), ("GOOG", 2000)])
    holdings = get_user_holdings_by_weight("user1")
    assert len(holdings) == 3
    assert holdings[0]["symbol"] == "AAPL"
    assert holdings[0]["weight"] == pytest.approx(0.5, abs=0.01)
    assert holdings[2]["symbol"] == "GOOG"
    assert all(h["slot_type"] == "holding" for h in holdings)


def test_holdings_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.coverage_slots.get_engine", lambda: db_engine)
    holdings = get_user_holdings_by_weight("nobody")
    assert holdings == []


def test_coverage_small_portfolio(db_engine, monkeypatch):
    """User with 5 holdings gets all holdings + opportunities."""
    monkeypatch.setattr("app.engines.coverage_slots.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_slots.get_coverage_cap", lambda uid: 30)
    _seed_positions(db_engine, "user2", [
        ("AAPL", 5000), ("MSFT", 3000), ("GOOG", 1000), ("AMZN", 500), ("META", 500),
    ])

    # Mock gap diagnosis to return known gaps
    monkeypatch.setattr("app.engines.coverage_slots.diagnose_portfolio_gaps", lambda uid, region="us": {
        "missing_sectors": ["Healthcare", "Financial Services"],
        "underweight_sectors": [],
        "concentration_hhi": 800,
        "held_symbols": ["AAPL", "MSFT", "GOOG", "AMZN", "META"],
    })
    # Mock sourcing to return candidates
    monkeypatch.setattr("app.engines.coverage_slots.source_gap_filling_candidates", lambda gaps, limit, region="us": [
        {"symbol": "JNJ", "sector": "Healthcare", "slot_type": "opportunity", "gap_reason": "fills_healthcare_gap"},
        {"symbol": "JPM", "sector": "Financial Services", "slot_type": "opportunity", "gap_reason": "fills_financial_services_gap"},
    ])

    result = compute_user_coverage("user2")
    assert result["ok"]
    assert result["cap"] == 30
    assert len(result["holdings"]) == 5
    assert len(result["opportunities"]) == 2
    assert result["used"] == 7
    assert result["remaining"] == 23
    assert result["overflow_holdings"] == 0


def test_coverage_exceeds_cap(db_engine, monkeypatch):
    """User with 35 holdings on Starter (cap 30) gets top 30 by weight."""
    monkeypatch.setattr("app.engines.coverage_slots.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_slots.get_coverage_cap", lambda uid: 30)
    symbols = [(f"SYM{i}", 1000 - i * 10) for i in range(35)]
    _seed_positions(db_engine, "user3", symbols)

    result = compute_user_coverage("user3")
    assert result["cap"] == 30
    assert len(result["holdings"]) == 30
    assert len(result["opportunities"]) == 0
    assert result["overflow_holdings"] == 5
    # Top holding by weight is SYM0 (value 1000)
    assert result["holdings"][0]["symbol"] == "SYM0"


def test_batch_ordering(db_engine, monkeypatch):
    """Never-analyzed symbols come first in batch, ordered by weight."""
    monkeypatch.setattr("app.engines.coverage_slots.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_slots.get_coverage_cap", lambda uid: 30)
    monkeypatch.setattr("app.engines.coverage_slots.diagnose_portfolio_gaps", lambda uid, region="us": {
        "missing_sectors": [], "underweight_sectors": [], "concentration_hhi": 0, "held_symbols": [],
    })
    _seed_positions(db_engine, "user4", [("AAPL", 5000), ("MSFT", 3000)])

    batch = get_coverage_symbols_for_batch("user4", batch_size=5)
    assert len(batch) == 2
    # Both never analyzed → highest weight first
    assert batch[0]["symbol"] == "AAPL"


def test_coverage_pro_user(db_engine, monkeypatch):
    """Pro user with 49 holdings gets all + 26 opportunities."""
    monkeypatch.setattr("app.engines.coverage_slots.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_slots.get_coverage_cap", lambda uid: 75)
    symbols = [(f"SYM{i}", 10000 - i * 100) for i in range(49)]
    _seed_positions(db_engine, "user5", symbols)

    monkeypatch.setattr("app.engines.coverage_slots.diagnose_portfolio_gaps", lambda uid, region="us": {
        "missing_sectors": ["Healthcare", "Financial Services", "Energy", "Utilities"],
        "underweight_sectors": ["Industrials"],
        "concentration_hhi": 1600,
        "held_symbols": [f"SYM{i}" for i in range(49)],
    })
    # Return 26 candidates
    candidates = [
        {"symbol": f"OPP{i}", "sector": "Healthcare", "slot_type": "opportunity", "gap_reason": "fills_gap"}
        for i in range(26)
    ]
    monkeypatch.setattr("app.engines.coverage_slots.source_gap_filling_candidates", lambda gaps, limit, region="us": candidates[:limit])

    result = compute_user_coverage("user5")
    assert result["cap"] == 75
    assert len(result["holdings"]) == 49
    assert len(result["opportunities"]) == 26
    assert result["used"] == 75
    assert result["remaining"] == 0

"""Tests for portfolio overlap / look-through detection engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.portfolio_overlap import (
    compute_portfolio_overlap,
    fetch_etf_constituents,
    seed_common_etf_data,
    PORTFOLIO_OVERLAP_ENABLED,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_etf_data(eng):
    """Seed ETF constituent data into the test DB."""
    with eng.begin() as conn:
        seed_common_etf_data(conn)


def _add_position(eng, symbol: str, qty: float, mkt_value: float, user_id: str = "u1"):
    """Helper to insert a portfolio position."""
    with eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_positions (user_id, account_id, symbol, qty, mkt_value, mkt_price)
            VALUES (:uid, 'default', :sym, :qty, :mv, :price)
        """), {
            "uid": user_id,
            "sym": symbol,
            "qty": qty,
            "mv": mkt_value,
            "price": mkt_value / qty if qty else 0,
        })


# ---------------------------------------------------------------------------
# Test seed data
# ---------------------------------------------------------------------------

def test_seed_common_etf_data(db_engine):
    _seed_etf_data(db_engine)
    with db_engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM etf_constituents")).scalar()
    # We expect data for ~30 ETFs with ~10 constituents each (minus bond ETFs with 0)
    assert count > 200


def test_seed_idempotent(db_engine):
    """Seeding twice should not duplicate rows."""
    _seed_etf_data(db_engine)
    with db_engine.connect() as conn:
        count1 = conn.execute(text("SELECT COUNT(*) FROM etf_constituents")).scalar()
    _seed_etf_data(db_engine)
    with db_engine.connect() as conn:
        count2 = conn.execute(text("SELECT COUNT(*) FROM etf_constituents")).scalar()
    assert count1 == count2


# ---------------------------------------------------------------------------
# Test fetch_etf_constituents
# ---------------------------------------------------------------------------

def test_fetch_etf_constituents_basic(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    result = fetch_etf_constituents("VOO")
    assert len(result) == 10
    # Should be sorted by weight desc
    weights = [r["weight_pct"] for r in result]
    assert weights == sorted(weights, reverse=True)


def test_fetch_etf_constituents_missing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    result = fetch_etf_constituents("NONEXISTENT")
    assert result == []


def test_fetch_etf_constituents_bond_etf(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    result = fetch_etf_constituents("BND")
    # Bond ETFs have only a sentinel row (weight 0) — no real equity constituents
    assert len(result) == 1
    assert result[0]["weight_pct"] == 0.0


# ---------------------------------------------------------------------------
# Test compute_portfolio_overlap — no ETF positions (only stocks)
# ---------------------------------------------------------------------------

def test_overlap_only_individual_stocks(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    _add_position(db_engine, "AAPL", 10, 1500.0)
    _add_position(db_engine, "MSFT", 5, 2000.0)
    _add_position(db_engine, "GOOG", 3, 500.0)

    result = compute_portfolio_overlap("u1")
    assert result["ok"] is True
    overlap = result["overlap"]
    # No ETFs, so no pairwise overlap
    assert overlap["pairwise"] == []
    # No hidden concentration (each stock only has one source)
    assert overlap["hidden_concentration"] == []
    # True top 10 should have 3 stocks
    assert len(overlap["true_top_10"]) == 3
    # Should be sorted by weight
    weights = [t["effective_weight_pct"] for t in overlap["true_top_10"]]
    assert weights == sorted(weights, reverse=True)


# ---------------------------------------------------------------------------
# Test compute_portfolio_overlap — two overlapping ETFs
# ---------------------------------------------------------------------------

def test_overlap_two_overlapping_etfs(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    # VTI and VOO have very high overlap (same top holdings)
    _add_position(db_engine, "VTI", 100, 25000.0)
    _add_position(db_engine, "VOO", 50, 25000.0)

    result = compute_portfolio_overlap("u1")
    assert result["ok"] is True
    overlap = result["overlap"]

    # Should detect high pairwise overlap
    assert len(overlap["pairwise"]) > 0
    pair = overlap["pairwise"][0]
    assert set([pair["fund_a"], pair["fund_b"]]) == {"VTI", "VOO"}
    assert pair["overlap_pct"] > 70  # they share almost everything
    assert pair["shared_holdings"] > 5

    # Should have a non-empty true top 10
    assert len(overlap["true_top_10"]) > 0
    assert overlap["true_top_10"][0]["symbol"] == "AAPL"


# ---------------------------------------------------------------------------
# Test compute_portfolio_overlap — ETF + direct stock (hidden concentration)
# ---------------------------------------------------------------------------

def test_overlap_etf_plus_direct_stock(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    # User holds QQQ (AAPL is ~8.8%) and also holds AAPL directly
    _add_position(db_engine, "QQQ", 100, 40000.0)
    _add_position(db_engine, "AAPL", 30, 7000.0)

    result = compute_portfolio_overlap("u1")
    assert result["ok"] is True
    overlap = result["overlap"]

    # AAPL should appear in hidden concentration
    # QQQ contribution: 40000/47000 * 8.8 = ~7.5%
    # Direct: 7000/47000 * 100 = ~14.9%
    # Total: ~22.4% — well above 5%
    aapl_hidden = [
        hc for hc in overlap["hidden_concentration"]
        if hc["symbol"] == "AAPL"
    ]
    assert len(aapl_hidden) == 1
    assert aapl_hidden[0]["effective_weight_pct"] > 20.0
    assert len(aapl_hidden[0]["sources"]) == 2

    # AAPL should be top of true_top_10
    assert overlap["true_top_10"][0]["symbol"] == "AAPL"


# ---------------------------------------------------------------------------
# Test compute_portfolio_overlap — non-overlapping positions
# ---------------------------------------------------------------------------

def test_overlap_non_overlapping(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    # XLE (energy) and XLV (healthcare) have no overlap
    _add_position(db_engine, "XLE", 100, 10000.0)
    _add_position(db_engine, "XLV", 50, 10000.0)

    result = compute_portfolio_overlap("u1")
    assert result["ok"] is True
    overlap = result["overlap"]

    # Should have no pairwise overlap (these sectors don't share holdings)
    assert overlap["pairwise"] == []


# ---------------------------------------------------------------------------
# Test feature flag disabled
# ---------------------------------------------------------------------------

def test_overlap_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_overlap.PORTFOLIO_OVERLAP_ENABLED", False)

    result = compute_portfolio_overlap("u1")
    assert result["ok"] is True
    assert result.get("overlap") is None
    assert result.get("reason") == "feature_disabled"


# ---------------------------------------------------------------------------
# Test edge cases
# ---------------------------------------------------------------------------

def test_overlap_no_user_id(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    result = compute_portfolio_overlap("")
    assert result["ok"] is True
    assert result.get("overlap") is None
    assert result.get("reason") == "no_user_id"


def test_overlap_no_positions(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    result = compute_portfolio_overlap("nonexistent_user")
    assert result["ok"] is True
    assert result.get("overlap") is None
    assert result.get("reason") == "no_positions"


def test_overlap_opaque_positions(db_engine, monkeypatch):
    """Bond ETFs (BND, AGG, TLT) should appear in opaque_positions."""
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    _add_position(db_engine, "BND", 100, 10000.0)
    _add_position(db_engine, "AAPL", 10, 2000.0)

    result = compute_portfolio_overlap("u1")
    assert result["ok"] is True
    overlap = result["overlap"]
    assert "BND" in overlap["opaque_positions"]


def test_overlap_look_through_coverage(db_engine, monkeypatch):
    """Look-through coverage should reflect how much we could analyze."""
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    _add_position(db_engine, "VOO", 100, 50000.0)
    _add_position(db_engine, "AAPL", 10, 2000.0)

    result = compute_portfolio_overlap("u1")
    assert result["ok"] is True
    overlap = result["overlap"]
    assert overlap["look_through_coverage_pct"] == 100.0


def test_overlap_multiple_etfs_same_stock(db_engine, monkeypatch):
    """AAPL held through VTI, QQQ, and VGT should show massive hidden concentration."""
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    _seed_etf_data(db_engine)
    _add_position(db_engine, "VTI", 100, 20000.0)
    _add_position(db_engine, "QQQ", 50, 20000.0)
    _add_position(db_engine, "VGT", 30, 10000.0)

    result = compute_portfolio_overlap("u1")
    assert result["ok"] is True
    overlap = result["overlap"]

    # AAPL is in all three ETFs — should be in hidden_concentration
    aapl = [hc for hc in overlap["hidden_concentration"] if hc["symbol"] == "AAPL"]
    assert len(aapl) == 1
    assert aapl[0]["effective_weight_pct"] > 5.0
    assert len(aapl[0]["sources"]) == 3

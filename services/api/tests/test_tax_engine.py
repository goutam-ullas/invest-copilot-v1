# tests/test_tax_engine.py
"""Tests for the tax intelligence engine."""
from __future__ import annotations

import pytest
from datetime import date
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture
def seeded_db(db_engine):
    """Seed portfolio_lots with buy/sell transactions for testing."""
    with db_engine.connect() as conn:
        # Insert buy lots for AAPL
        conn.execute(text("""
            INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, source, remaining_qty)
            VALUES
            ('buy1', 'u1', 'main', 'AAPL', 'buy', 10, 100.0, '2025-01-15', 'manual', 10),
            ('buy2', 'u1', 'main', 'AAPL', 'buy', 5,  150.0, '2025-06-01', 'manual', 5),
            ('buy3', 'u1', 'main', 'AAPL', 'buy', 8,  120.0, '2026-02-01', 'manual', 8)
        """))
        # Insert a position for AAPL with current price
        conn.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value)
            VALUES ('main', 'AAPL', 'u1', 23, 120.0, 180.0, 4140.0)
        """))
        # Insert buy lots for TSLA (at a loss)
        conn.execute(text("""
            INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, source, remaining_qty)
            VALUES
            ('tbuy1', 'u1', 'main', 'TSLA', 'buy', 10, 250.0, '2025-03-01', 'manual', 10)
        """))
        conn.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value)
            VALUES ('main', 'TSLA', 'u1', 10, 250.0, 180.0, 1800.0)
        """))
        conn.commit()
    return db_engine


def test_compute_unrealized_gains_empty(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
    from app.engines.tax_engine import compute_unrealized_gains
    result = compute_unrealized_gains("nonexistent_user")
    assert result["ok"] is True
    assert result["positions"] == []
    assert result["summary"]["total_unrealized"] == 0.0


def test_compute_unrealized_gains_with_lots(seeded_db, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: seeded_db)
    from app.engines.tax_engine import compute_unrealized_gains
    result = compute_unrealized_gains("u1")
    assert result["ok"] is True
    positions = result["positions"]
    # Should have lots for AAPL (3 buys) + TSLA (1 buy)
    assert len(positions) == 4
    # AAPL lots should show gains (mkt_price=180 vs buy prices 100/150/120)
    aapl_lots = [p for p in positions if p["symbol"] == "AAPL"]
    assert len(aapl_lots) == 3
    for lot in aapl_lots:
        assert lot["total_gain"] > 0  # All AAPL buys below 180
    # TSLA should show loss (mkt_price=180 vs buy price 250)
    tsla_lots = [p for p in positions if p["symbol"] == "TSLA"]
    assert len(tsla_lots) == 1
    assert tsla_lots[0]["total_gain"] < 0


def test_compute_unrealized_gains_short_long_classification(seeded_db, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: seeded_db)
    from app.engines.tax_engine import compute_unrealized_gains
    result = compute_unrealized_gains("u1")
    positions = result["positions"]
    # buy1 (2025-01-15) should be long-term (> 366 days from today 2026-04-03)
    buy1 = [p for p in positions if p["lot_id"] == "buy1"][0]
    assert buy1["term"] == "long"
    # buy3 (2026-02-01) should be short-term (< 366 days from today)
    buy3 = [p for p in positions if p["lot_id"] == "buy3"][0]
    assert buy3["term"] == "short"
    assert buy3["days_to_long_term"] > 0


def test_match_lots_on_sell_fifo(seeded_db, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: seeded_db)
    from app.engines.tax_engine import match_lots_on_sell
    # Sell 12 shares of AAPL at $190
    result = match_lots_on_sell(
        user_id="u1", account_id="main", symbol="AAPL",
        sell_lot_id="sell1", sell_qty=12, sell_price=190.0,
        sell_date="2026-04-03", method="fifo",
    )
    assert result["ok"] is True
    assert result["matched"] == 2  # buy1 (10 shares) + buy2 (2 shares)
    assert result["realized"] > 0
    assert result["unmatched_qty"] < 0.001

    # Check realized_gains table
    with seeded_db.connect() as conn:
        rows = conn.execute(text(
            "SELECT * FROM realized_gains WHERE user_id = 'u1' ORDER BY buy_date"
        )).fetchall()
    assert len(rows) == 2
    # First match: buy1 (10 shares at $100) → gain = (190-100)*10 = $900
    r0 = dict(rows[0]._mapping)
    assert r0["buy_lot_id"] == "buy1"
    assert r0["qty_matched"] == 10
    assert r0["gain_loss"] == 900.0
    assert r0["term"] == "long"
    # Second match: buy2 (2 shares at $150) → gain = (190-150)*2 = $80
    r1 = dict(rows[1]._mapping)
    assert r1["buy_lot_id"] == "buy2"
    assert r1["qty_matched"] == 2
    assert r1["gain_loss"] == 80.0

    # Check remaining_qty updated on buy lots
    with seeded_db.connect() as conn:
        buy1_rem = conn.execute(text(
            "SELECT remaining_qty FROM portfolio_lots WHERE lot_id = 'buy1'"
        )).scalar()
        buy2_rem = conn.execute(text(
            "SELECT remaining_qty FROM portfolio_lots WHERE lot_id = 'buy2'"
        )).scalar()
    assert buy1_rem == 0  # fully consumed
    assert buy2_rem == 3  # 5 - 2 = 3 remaining


def test_match_lots_on_sell_lifo(seeded_db, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: seeded_db)
    from app.engines.tax_engine import match_lots_on_sell
    # Sell 5 shares LIFO → should match buy3 first (most recent)
    result = match_lots_on_sell(
        user_id="u1", account_id="main", symbol="AAPL",
        sell_lot_id="sell2", sell_qty=5, sell_price=190.0,
        sell_date="2026-04-03", method="lifo",
    )
    assert result["ok"] is True
    assert result["matched"] == 1  # buy3 has 8, only need 5
    # gain = (190-120)*5 = 350
    assert result["realized"] == 350.0


def test_compute_realized_gains(seeded_db, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: seeded_db)
    from app.engines.tax_engine import match_lots_on_sell, compute_realized_gains
    # Create a sell first
    match_lots_on_sell(
        user_id="u1", account_id="main", symbol="AAPL",
        sell_lot_id="sell_rg", sell_qty=5, sell_price=190.0,
        sell_date="2026-04-03",
    )
    result = compute_realized_gains("u1", year=2026)
    assert result["ok"] is True
    assert result["year"] == 2026
    assert len(result["entries"]) > 0
    assert result["summary"]["total"] > 0


def test_estimate_tax_liability_us(seeded_db, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: seeded_db)
    from app.engines.tax_engine import estimate_tax_liability, match_lots_on_sell
    # Create some realized gains
    match_lots_on_sell(
        user_id="u1", account_id="main", symbol="AAPL",
        sell_lot_id="sell_tax", sell_qty=10, sell_price=190.0,
        sell_date="2026-04-03",
    )
    result = estimate_tax_liability("u1")
    assert result["ok"] is True
    assert result["jurisdiction"] == "US"
    assert result["estimated_total_tax"] > 0
    assert "rates_used" in result


def test_find_harvest_candidates(seeded_db, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: seeded_db)
    from app.engines.tax_engine import find_harvest_candidates
    result = find_harvest_candidates("u1")
    assert result["ok"] is True
    # TSLA is at a loss (bought at 250, now at 180) = -$700 loss
    assert result["count"] >= 1
    tsla = [c for c in result["candidates"] if c["symbol"] == "TSLA"]
    assert len(tsla) == 1
    assert tsla[0]["unrealized_loss"] < 0
    assert tsla[0]["estimated_tax_savings"] > 0


def test_tax_config_crud(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
    from app.engines.tax_engine import get_tax_config, save_tax_config
    # Default config
    cfg = get_tax_config("u_new")
    assert cfg["jurisdiction"] == "US"
    assert cfg["ltcg_rate"] == 0.15
    # Save custom config
    result = save_tax_config("u_new", {
        "jurisdiction": "US",
        "filing_status": "married_joint",
        "federal_bracket": 0.32,
        "state_rate": 0.093,
        "ltcg_rate": 0.20,
        "niit_applies": True,
    })
    assert result["ok"] is True
    # Read back
    cfg2 = get_tax_config("u_new")
    assert cfg2["filing_status"] == "married_joint"
    assert cfg2["federal_bracket"] == 0.32
    assert cfg2["state_rate"] == 0.093
    assert cfg2["ltcg_rate"] == 0.20


def test_detect_wash_sales(seeded_db, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: seeded_db)
    from app.engines.tax_engine import match_lots_on_sell, detect_wash_sales
    # Sell TSLA at a loss
    with seeded_db.connect() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, source, remaining_qty)
            VALUES ('tsell1', 'u1', 'main', 'TSLA', 'sell', 5, 180.0, '2026-03-15', 'manual', 0)
        """))
        conn.commit()
    match_lots_on_sell(
        user_id="u1", account_id="main", symbol="TSLA",
        sell_lot_id="tsell1", sell_qty=5, sell_price=180.0,
        sell_date="2026-03-15",
    )
    # Now add a replacement buy within 30 days
    with seeded_db.connect() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, source, remaining_qty)
            VALUES ('tbuy2', 'u1', 'main', 'TSLA', 'buy', 5, 175.0, '2026-03-20', 'manual', 5)
        """))
        conn.commit()
    # Detect wash sales
    result = detect_wash_sales("u1")
    assert result["ok"] is True
    assert result["count"] >= 1
    ws = result["wash_sales"]
    assert any(w["symbol"] == "TSLA" for w in ws)


def test_disabled_engine(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.tax_engine.TAX_ENGINE_ENABLED", False)
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
    from app.engines.tax_engine import compute_unrealized_gains, find_harvest_candidates
    r1 = compute_unrealized_gains("u1")
    assert r1["ok"] is True
    assert r1.get("skipped") is True
    r2 = find_harvest_candidates("u1")
    assert r2["ok"] is True
    assert r2.get("skipped") is True


# ---------------------------------------------------------------------------
# UK CGT — Section 104 Pooling Tests
# ---------------------------------------------------------------------------


@pytest.fixture
def uk_seeded_db(db_engine):
    """Seed lots for UK CGT testing with multiple buys and sells."""
    with db_engine.connect() as conn:
        # Buy AAPL: 10 @ 100, then 20 @ 150 → pool: 30 shares, cost £4000, avg £133.33
        conn.execute(text("""
            INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, source, remaining_qty)
            VALUES
            ('uk_buy1', 'uk1', 'main', 'AAPL', 'buy', 10, 100.0, '2025-05-01', 'manual', 10),
            ('uk_buy2', 'uk1', 'main', 'AAPL', 'buy', 20, 150.0, '2025-07-01', 'manual', 20)
        """))
        # Sell 15 @ 180 on 2025-10-01 (within Apr 6 2025 - Apr 5 2026 tax year)
        conn.execute(text("""
            INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, source, remaining_qty)
            VALUES ('uk_sell1', 'uk1', 'main', 'AAPL', 'sell', 15, 180.0, '2025-10-01', 'manual', 0)
        """))
        # Position for current mkt_price
        conn.execute(text("""
            INSERT INTO portfolio_positions (account_id, symbol, user_id, qty, avg_cost, mkt_price, mkt_value)
            VALUES ('main', 'AAPL', 'uk1', 15, 133.33, 180.0, 2700.0)
        """))
        conn.commit()
    return db_engine


def test_section_104_pools(uk_seeded_db, monkeypatch):
    """Section 104 pool computes weighted average cost correctly."""
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: uk_seeded_db)
    from app.engines.tax_engine import compute_section_104_pools
    result = compute_section_104_pools("uk1")
    assert result["ok"] is True
    pools = result["pools"]
    assert "AAPL" in pools
    pool = pools["AAPL"]
    # After buy 10@100 + buy 20@150, then sell 15:
    # Pool before sell: 30 shares, cost=10*100+20*150=4000, avg=133.33
    # Sell 15: removes 15/30 * 4000 = 2000 from pool
    # Pool after: 15 shares, cost=2000, avg=133.33
    assert pool["qty"] == 15
    assert abs(pool["avg_cost"] - 133.3333) < 1  # ~133.33


def test_compute_uk_cgt(uk_seeded_db, monkeypatch):
    """UK CGT computes gains, exempt amount, and tax correctly."""
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: uk_seeded_db)
    from app.engines.tax_engine import compute_uk_cgt, save_tax_config
    # Set UK tax config
    save_tax_config("uk1", {
        "jurisdiction": "UK",
        "uk_basic_rate": 0.10,
        "uk_higher_rate": 0.20,
        "uk_annual_exempt": 3000,
    })
    result = compute_uk_cgt("uk1", tax_year=2025)
    assert result["ok"] is True
    assert result["jurisdiction"] == "UK"
    assert result["tax_year"] == "2025/26"
    # Sold 15 AAPL @ 180, pool cost ~133.33 → gain ~15*(180-133.33)=~700
    assert result["total_gains"] > 0
    assert result["disposal_count"] == 1
    # Net gains - exempt = taxable
    assert result["annual_exempt_amount"] == 3000


def test_bed_and_breakfast_detection(uk_seeded_db, monkeypatch):
    """Detects 30-day bed-and-breakfasting rule violation."""
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: uk_seeded_db)
    from app.engines.tax_engine import compute_uk_cgt, save_tax_config
    # Add a repurchase within 30 days of the sell
    with uk_seeded_db.connect() as conn:
        conn.execute(text("""
            INSERT INTO portfolio_lots (lot_id, user_id, account_id, symbol, action, qty, price, trade_date, source, remaining_qty)
            VALUES ('uk_rebuy', 'uk1', 'main', 'AAPL', 'buy', 10, 185.0, '2025-10-15', 'manual', 10)
        """))
        conn.commit()

    save_tax_config("uk1", {"jurisdiction": "UK", "uk_annual_exempt": 3000})
    result = compute_uk_cgt("uk1", tax_year=2025)
    assert result["ok"] is True
    # Should detect bed-and-breakfasting warning
    assert len(result["bed_and_breakfast_warnings"]) >= 1
    bnb = result["bed_and_breakfast_warnings"][0]
    assert bnb["symbol"] == "AAPL"


def test_section_104_empty_user(db_engine, monkeypatch):
    """Section 104 pools returns empty for user with no lots."""
    monkeypatch.setattr("app.engines.tax_engine.get_engine", lambda: db_engine)
    from app.engines.tax_engine import compute_section_104_pools
    result = compute_section_104_pools("nonexistent")
    assert result["ok"] is True
    assert result["pools"] == {}

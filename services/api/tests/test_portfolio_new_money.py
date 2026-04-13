"""Tests for the new-money allocator engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.portfolio_new_money import compute_new_money_allocation


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # screen_results is created by the screener, not migrations
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                sector TEXT,
                market_cap REAL,
                div_yield REAL,
                pe_fwd REAL,
                ps_fwd REAL,
                ev_ebitda REAL,
                roe REAL,
                ebitda_margin REAL,
                rev_cagr_3y REAL,
                mom_12m REAL,
                vol_1y REAL,
                drawdown_1y REAL,
                score_value REAL,
                score_growth REAL,
                score_quality REAL,
                score_momentum REAL,
                score_risk REAL,
                score_total REAL,
                rank INTEGER,
                run_ts TEXT,
                user_id TEXT,
                price REAL
            )
        """))
    return eng


@pytest.fixture
def patch_engines(db_engine, monkeypatch):
    """Patch get_engine in all sub-engines that portfolio_new_money calls."""
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_metrics.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    # Also patch rebalance since xray may call enrich_holdings
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    return db_engine


def _seed_positions(conn, positions, user_id="u1"):
    """Seed portfolio_positions with proper column names."""
    for p in positions:
        mkt_value = p["qty"] * p["mkt_price"]
        conn.execute(text("""
            INSERT INTO portfolio_positions (symbol, qty, mkt_value, mkt_price, avg_cost, account_id, user_id)
            VALUES (:sym, :qty, :mv, :price, :cost, :acct, :uid)
        """), {
            "sym": p["symbol"], "qty": p["qty"], "mv": mkt_value,
            "price": p["mkt_price"], "cost": p["avg_cost"],
            "acct": p.get("account_id", "primary"), "uid": user_id,
        })


def _seed_screen_results(conn, symbols_sectors):
    """Seed screen_results for sector data."""
    for sym, sector in symbols_sectors.items():
        conn.execute(text("""
            INSERT OR IGNORE INTO screen_results (
                symbol, region, sector, market_cap, div_yield,
                pe_fwd, ps_fwd, ev_ebitda, roe, ebitda_margin,
                rev_cagr_3y, mom_12m, vol_1y, drawdown_1y,
                score_value, score_growth, score_quality, score_momentum, score_risk,
                run_ts, rank, score_total
            ) VALUES (
                :sym, 'us', :sector, 100000000000, 1.5,
                25, 5, 15, 20, 30,
                10, 15, 20, -15,
                50, 50, 50, 50, 50,
                CURRENT_TIMESTAMP, 1, 50
            )
        """), {"sym": sym, "sector": sector})


def _seed_portfolio(eng, user_id="u1", positions=None):
    """Seed portfolio positions and screen_results for sector data."""
    if positions is None:
        positions = [
            {"symbol": "AAPL", "qty": 100, "avg_cost": 150.0, "mkt_price": 195.0},
            {"symbol": "MSFT", "qty": 50, "avg_cost": 300.0, "mkt_price": 420.0},
            {"symbol": "GOOGL", "qty": 30, "avg_cost": 140.0, "mkt_price": 175.0},
        ]
    sectors = {
        "AAPL": "Technology", "MSFT": "Technology", "GOOGL": "Communication Services",
        "JPM": "Financial Services", "JNJ": "Healthcare", "XOM": "Energy",
        "PG": "Consumer Defensive", "UNH": "Healthcare", "NVDA": "Technology",
    }
    with eng.connect() as conn:
        _seed_positions(conn, positions, user_id)
        syms_sectors = {p["symbol"]: sectors.get(p["symbol"], "Technology") for p in positions}
        _seed_screen_results(conn, syms_sectors)
        conn.commit()


def _seed_concentrated_portfolio(eng, user_id="u1"):
    """One stock = 80% of portfolio."""
    positions = [
        {"symbol": "AAPL", "qty": 800, "avg_cost": 150.0, "mkt_price": 200.0},
        {"symbol": "MSFT", "qty": 10, "avg_cost": 300.0, "mkt_price": 400.0},
        {"symbol": "GOOGL", "qty": 10, "avg_cost": 140.0, "mkt_price": 175.0},
    ]
    _seed_portfolio(eng, user_id, positions)


# ─── Tests ────────────────────────────────────────────────────────────────────


def test_feature_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.portfolio_new_money.NEW_MONEY_ALLOCATOR_ENABLED", False)
    result = compute_new_money_allocation(user_id="u1", amount=5000)
    assert result["ok"] is True
    assert result.get("reason") == "feature_disabled"


def test_zero_amount(db_engine):
    result = compute_new_money_allocation(user_id="u1", amount=0)
    assert result["ok"] is False
    assert "positive" in result.get("error", "").lower()


def test_negative_amount(db_engine):
    result = compute_new_money_allocation(user_id="u1", amount=-1000)
    assert result["ok"] is False


def test_no_user_id(db_engine):
    result = compute_new_money_allocation(user_id="", amount=5000)
    assert result["ok"] is True
    assert result.get("reason") == "no_user_id"


def test_empty_portfolio(patch_engines):
    """Empty portfolio should recommend broad market + international."""
    result = compute_new_money_allocation(user_id="u1", amount=10000)
    assert result["ok"] is True
    allocs = result.get("allocations", [])
    assert len(allocs) >= 1
    categories = [a["category"] for a in allocs]
    assert "Broad Market" in categories


def test_concentrated_portfolio(patch_engines):
    """Concentrated portfolio should recommend dilution."""
    _seed_concentrated_portfolio(patch_engines)

    result = compute_new_money_allocation(user_id="u1", amount=5000)
    assert result["ok"] is True
    allocs = result.get("allocations", [])
    assert len(allocs) >= 1

    total_allocated = sum(a["amount"] for a in allocs)
    assert total_allocated > 0
    assert abs(total_allocated - 5000) < 1.0


def test_allocation_amounts_sum_to_input(patch_engines):
    """All allocation amounts should sum to the input amount."""
    _seed_portfolio(patch_engines)

    result = compute_new_money_allocation(user_id="u1", amount=10000)
    assert result["ok"] is True
    allocs = result.get("allocations", [])
    if allocs:
        total = sum(a["amount"] for a in allocs)
        assert abs(total - 10000) < 1.0


def test_allocation_has_required_fields(patch_engines):
    """Each allocation should have all required fields."""
    _seed_portfolio(patch_engines)

    result = compute_new_money_allocation(user_id="u1", amount=5000)
    assert result["ok"] is True
    for alloc in result.get("allocations", []):
        assert "category" in alloc
        assert "suggested_vehicle" in alloc
        assert "amount" in alloc
        assert "pct_of_new_money" in alloc
        assert "rationale" in alloc
        assert "impact" in alloc
        assert "tradeoff" in alloc
        assert "assumption" in alloc


def test_small_amount(patch_engines):
    """Small amounts should still produce valid allocations."""
    _seed_portfolio(patch_engines)

    result = compute_new_money_allocation(user_id="u1", amount=500)
    assert result["ok"] is True
    allocs = result.get("allocations", [])
    assert len(allocs) >= 1
    for alloc in allocs:
        assert alloc["amount"] > 0


def test_large_amount(patch_engines):
    """Large amounts should produce multiple allocations."""
    _seed_portfolio(patch_engines)

    result = compute_new_money_allocation(user_id="u1", amount=50000)
    assert result["ok"] is True
    allocs = result.get("allocations", [])
    assert len(allocs) >= 1
    assert len(allocs) <= 4


def test_summary_present(patch_engines):
    """Summary should contain portfolio context."""
    _seed_portfolio(patch_engines)

    result = compute_new_money_allocation(user_id="u1", amount=5000)
    assert result["ok"] is True
    summary = result.get("summary")
    assert summary is not None
    assert "total_value" in summary
    assert "new_money" in summary


def test_no_stock_picks(patch_engines):
    """Allocations should recommend asset classes/sectors, not individual stocks."""
    _seed_portfolio(patch_engines)

    result = compute_new_money_allocation(user_id="u1", amount=5000)
    assert result["ok"] is True
    for alloc in result.get("allocations", []):
        vehicle = alloc["suggested_vehicle"]
        assert "ETF" in vehicle or "sector" in vehicle or "equity" in vehicle.lower() or "bond" in vehicle.lower(), \
            f"Vehicle should be an asset class, got: {vehicle}"


def test_pct_of_new_money_sums_close_to_100(patch_engines):
    """Percentages should sum to approximately 100%."""
    _seed_portfolio(patch_engines)

    result = compute_new_money_allocation(user_id="u1", amount=10000)
    assert result["ok"] is True
    allocs = result.get("allocations", [])
    if allocs:
        total_pct = sum(a["pct_of_new_money"] for a in allocs)
        assert abs(total_pct - 100) < 2.0, f"Percentages sum to {total_pct}, expected ~100"


def test_etf_metadata_present_on_empty_portfolio():
    """Empty portfolio recommendations should include ETF metadata."""
    result = compute_new_money_allocation(user_id="", amount=10000)
    # Empty user → empty portfolio recommendation
    allocs = result.get("allocations", [])
    if allocs:
        # At least the first allocation should have ETF metadata
        meta_alloc = next((a for a in allocs if a.get("etf_metadata")), None)
        assert meta_alloc is not None, "At least one allocation should have etf_metadata"
        meta = meta_alloc["etf_metadata"]
        assert "ticker" in meta
        assert "expense_ratio" in meta
        assert "dividend_yield" in meta
        assert "risk_level" in meta
        assert meta["expense_ratio"] > 0
        assert meta["dividend_yield"] > 0


def test_etf_metadata_has_correct_values():
    """ETF metadata values should match known data."""
    from app.engines.portfolio_new_money import _enrich_allocation_with_etf_metadata
    alloc = {"suggested_vehicle": "Broad US equity ETF (e.g., VTI, VOO, SPY)"}
    _enrich_allocation_with_etf_metadata(alloc)
    assert "etf_metadata" in alloc
    assert alloc["etf_metadata"]["ticker"] == "VTI"
    assert alloc["etf_metadata"]["expense_ratio"] == 0.03
    assert alloc["etf_metadata"]["dividend_yield"] == 1.3

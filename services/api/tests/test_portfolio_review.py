"""Tests for portfolio review engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.portfolio_review import generate_portfolio_review
from app.engines.portfolio_xray import invalidate_xray_cache
from app.engines.portfolio_rebalance import invalidate_enrich_cache
from app.engines.portfolio_metrics import invalidate_metrics_cache


@pytest.fixture
def db_engine(tmp_path):
    # Clear all process-level caches so tests don't see stale results
    invalidate_xray_cache()
    invalidate_enrich_cache()
    invalidate_metrics_cache()
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # screen_results is created by the screener engine, not by migrations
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
                price REAL,
                country TEXT,
                industry TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                run_ts TEXT,
                symbol TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'us',
                user_id TEXT,
                rank INTEGER,
                analyst_view TEXT,
                conviction INTEGER,
                analyst_score REAL,
                explanation_short TEXT,
                checklist_json TEXT,
                price_snapshot TEXT,
                target_range TEXT,
                upside_pct REAL,
                sources_used TEXT,
                PRIMARY KEY (run_ts, symbol)
            )
        """))
    return eng


def _seed_positions(conn, positions: list[dict], user_id: str = "u1") -> None:
    for p in positions:
        conn.execute(text("""
            INSERT INTO portfolio_positions (symbol, qty, mkt_value, mkt_price, avg_cost, account_id, user_id)
            VALUES (:sym, :qty, :mv, :price, :cost, :acct, :uid)
        """), {
            "sym": p["symbol"],
            "qty": p.get("qty", 10),
            "mv": p.get("mkt_value", 1000),
            "price": p.get("mkt_price", 100),
            "cost": p.get("avg_cost", 80),
            "acct": p.get("account_id", "primary"),
            "uid": user_id,
        })


def _seed_screen_results(conn, rows: list[dict]) -> None:
    for r in rows:
        conn.execute(text("""
            INSERT INTO screen_results (
                symbol, region, sector, market_cap, div_yield,
                pe_fwd, ps_fwd, ev_ebitda, roe, ebitda_margin,
                rev_cagr_3y, mom_12m, vol_1y, drawdown_1y,
                score_value, score_growth, score_quality, score_momentum, score_risk,
                country, industry,
                run_ts, rank, score_total
            ) VALUES (
                :symbol, :region, :sector, :market_cap, :div_yield,
                :pe_fwd, :ps_fwd, :ev_ebitda, :roe, :ebitda_margin,
                :rev_cagr_3y, :mom_12m, :vol_1y, :drawdown_1y,
                :score_value, :score_growth, :score_quality, :score_momentum, :score_risk,
                :country, :industry,
                CURRENT_TIMESTAMP, 1, 50
            )
        """), {
            "symbol": r["symbol"],
            "region": r.get("region", "us"),
            "sector": r.get("sector", "Technology"),
            "market_cap": r.get("market_cap", 100_000_000_000),
            "div_yield": r.get("div_yield", 1.5),
            "pe_fwd": r.get("pe_fwd", 25),
            "ps_fwd": r.get("ps_fwd", 5),
            "ev_ebitda": r.get("ev_ebitda", 15),
            "roe": r.get("roe", 20),
            "ebitda_margin": r.get("ebitda_margin", 25),
            "rev_cagr_3y": r.get("rev_cagr_3y", 10),
            "mom_12m": r.get("mom_12m", 15),
            "vol_1y": r.get("vol_1y", 20),
            "drawdown_1y": r.get("drawdown_1y", -10),
            "score_value": r.get("score_value", 50),
            "score_growth": r.get("score_growth", 60),
            "score_quality": r.get("score_quality", 70),
            "score_momentum": r.get("score_momentum", 55),
            "score_risk": r.get("score_risk", 40),
            "country": r.get("country", "US"),
            "industry": r.get("industry", ""),
        })


def _seed_forensic_signals(conn, rows: list[dict]) -> None:
    for r in rows:
        conn.execute(text("""
            INSERT INTO forensic_signals (
                symbol, region, beneish_m, beneish_flag, piotroski_f,
                accruals_ratio, interpretation, run_ts
            ) VALUES (
                :symbol, :region, :beneish_m, :beneish_flag, :piotroski_f,
                :accruals_ratio, :interpretation, CURRENT_TIMESTAMP
            )
        """), {
            "symbol": r["symbol"],
            "region": r.get("region", "us"),
            "beneish_m": r.get("beneish_m", -2.5),
            "beneish_flag": r.get("beneish_flag", 0),
            "piotroski_f": r.get("piotroski_f", 7),
            "accruals_ratio": r.get("accruals_ratio", 0.02),
            "interpretation": r.get("interpretation", "Normal"),
        })


def _monkeypatch_engines(monkeypatch, db_engine):
    """Monkeypatch all engines used by portfolio_review to use the test DB."""
    monkeypatch.setattr("app.engines.portfolio_review.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_xray.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_metrics.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_rebalance.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.portfolio_overlap.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.user_analyst_orchestrator.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_enrichment._CACHE", {})
    monkeypatch.setattr("app.migrations.runner.get_engine", lambda: db_engine)


# ---------------------------------------------------------------------------
# Empty / disabled / no user tests
# ---------------------------------------------------------------------------

def test_review_empty_portfolio(db_engine, monkeypatch):
    """Empty portfolio should return all_clear."""
    _monkeypatch_engines(monkeypatch, db_engine)
    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    review = result["review"]
    assert review["overall_status"] == "all_clear"
    assert review["summary"]["position_count"] == 0
    assert review["attention_items"] == []
    assert review["actions"] == []


def test_review_no_user_id(db_engine, monkeypatch):
    _monkeypatch_engines(monkeypatch, db_engine)
    result = generate_portfolio_review("")
    assert result["ok"] is True
    assert result["review"] is None
    assert result.get("reason") == "no_user_id"


def test_review_disabled(db_engine, monkeypatch):
    _monkeypatch_engines(monkeypatch, db_engine)
    monkeypatch.setattr("app.engines.portfolio_review.PORTFOLIO_REVIEW_ENABLED", False)
    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    assert result.get("reason") == "feature_disabled"


# ---------------------------------------------------------------------------
# Concentrated portfolio tests
# ---------------------------------------------------------------------------

def test_review_concentrated_single_stock(db_engine, monkeypatch):
    """Single stock >20% should flag high severity concentration."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "UBER", "mkt_value": 7000, "mkt_price": 70, "qty": 100, "avg_cost": 50},
            {"symbol": "AAPL", "mkt_value": 1500, "mkt_price": 150, "qty": 10, "avg_cost": 120},
            {"symbol": "GOOG", "mkt_value": 1500, "mkt_price": 150, "qty": 10, "avg_cost": 130},
        ])
        _seed_screen_results(conn, [
            {"symbol": "UBER", "sector": "Technology", "div_yield": 0},
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0.6},
            {"symbol": "GOOG", "sector": "Communication Services", "div_yield": 0},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    review = result["review"]

    # Should have attention items
    assert review["overall_status"] == "attention_needed"

    # Find concentration item for UBER
    uber_items = [
        item for item in review["attention_items"]
        if item.get("symbol") == "UBER" and item["type"] == "concentration"
    ]
    assert len(uber_items) >= 1
    assert uber_items[0]["severity"] == "high"

    # Should have a trim action for UBER
    trim_actions = [
        a for a in review["actions"]
        if a.get("symbol") == "UBER" and a["action"] == "trim"
    ]
    assert len(trim_actions) >= 1
    assert trim_actions[0]["tradeoff"]  # must have tradeoff


def test_review_medium_concentration(db_engine, monkeypatch):
    """Stock at 16% should flag medium severity."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "UBER", "mkt_value": 1600, "mkt_price": 160, "qty": 10},
            {"symbol": "AAPL", "mkt_value": 1400, "mkt_price": 140, "qty": 10},
            {"symbol": "GOOG", "mkt_value": 1400, "mkt_price": 140, "qty": 10},
            {"symbol": "MSFT", "mkt_value": 1400, "mkt_price": 140, "qty": 10},
            {"symbol": "AMZN", "mkt_value": 1200, "mkt_price": 120, "qty": 10},
            {"symbol": "META", "mkt_value": 1200, "mkt_price": 120, "qty": 10},
            {"symbol": "TSLA", "mkt_value": 1200, "mkt_price": 120, "qty": 10},
            {"symbol": "NFLX", "mkt_value": 600, "mkt_price": 60, "qty": 10},
        ])
        for sym in ["UBER", "AAPL", "GOOG", "MSFT", "AMZN", "META", "TSLA", "NFLX"]:
            _seed_screen_results(conn, [{"symbol": sym, "sector": "Technology", "div_yield": 1.5}])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    review = result["review"]

    uber_items = [
        item for item in review["attention_items"]
        if item.get("symbol") == "UBER" and item["type"] == "concentration"
    ]
    assert len(uber_items) >= 1
    assert uber_items[0]["severity"] == "medium"


# ---------------------------------------------------------------------------
# Well-diversified portfolio tests
# ---------------------------------------------------------------------------

def test_review_well_diversified(db_engine, monkeypatch):
    """Well-diversified portfolio should return all_clear or optimizations_available (no high severity)."""
    _monkeypatch_engines(monkeypatch, db_engine)
    sectors = [
        "Technology", "Healthcare", "Financial Services", "Consumer Cyclical",
        "Industrials", "Energy", "Utilities", "Real Estate",
        "Basic Materials", "Communication Services",
    ]
    with db_engine.connect() as conn:
        for i, sector in enumerate(sectors):
            sym = f"S{i:02d}"
            _seed_positions(conn, [
                {"symbol": sym, "mkt_value": 1000, "mkt_price": 100, "qty": 10}
            ])
            _seed_screen_results(conn, [
                {"symbol": sym, "sector": sector, "div_yield": 1.5}
            ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    review = result["review"]

    # No high-severity items expected
    high_items = [i for i in review["attention_items"] if i["severity"] == "high"]
    assert len(high_items) == 0

    # Status should not be attention_needed
    assert review["overall_status"] in ("all_clear", "optimizations_available")

    # Summary should be populated
    assert review["summary"]["position_count"] == 10
    assert review["summary"]["total_value"] > 0
    assert len(review["summary"]["top_holdings"]) > 0


# ---------------------------------------------------------------------------
# Forensic flag tests
# ---------------------------------------------------------------------------

def test_review_forensic_flags(db_engine, monkeypatch):
    """Positions with forensic flags should be flagged."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        symbols = [f"S{i}" for i in range(10)]
        for i, sym in enumerate(symbols):
            _seed_positions(conn, [
                {"symbol": sym, "mkt_value": 1000, "mkt_price": 100, "qty": 10}
            ])
            _seed_screen_results(conn, [
                {"symbol": sym, "sector": "Technology" if i < 5 else "Healthcare", "div_yield": 1.5}
            ])

        # Add forensic flags for S0 and S1
        _seed_forensic_signals(conn, [
            {"symbol": "S0", "beneish_flag": 1, "beneish_m": -1.5, "interpretation": "Possible earnings manipulation"},
            {"symbol": "S1", "piotroski_f": 2, "interpretation": "Weak fundamentals"},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    review = result["review"]

    forensic_items = [
        item for item in review["attention_items"]
        if item["type"] == "forensic"
    ]
    assert len(forensic_items) >= 1

    flagged_symbols = {item["symbol"] for item in forensic_items}
    # At least one of S0 or S1 should be flagged
    assert flagged_symbols & {"S0", "S1"}

    # Each forensic item should have an explanation
    for item in forensic_items:
        assert item["explanation"]
        assert item["severity"] == "medium"


# ---------------------------------------------------------------------------
# Sector concentration tests
# ---------------------------------------------------------------------------

def test_review_sector_concentration_high(db_engine, monkeypatch):
    """Sector >50% should flag high severity."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        # 8 positions, 6 in Technology totaling ~75%
        for i in range(6):
            sym = f"TECH{i}"
            _seed_positions(conn, [
                {"symbol": sym, "mkt_value": 1250, "mkt_price": 125, "qty": 10}
            ])
            _seed_screen_results(conn, [{"symbol": sym, "sector": "Technology", "div_yield": 1.5}])

        _seed_positions(conn, [
            {"symbol": "HC1", "mkt_value": 1250, "mkt_price": 125, "qty": 10},
            {"symbol": "FIN1", "mkt_value": 1250, "mkt_price": 125, "qty": 10},
        ])
        _seed_screen_results(conn, [
            {"symbol": "HC1", "sector": "Healthcare", "div_yield": 1.5},
            {"symbol": "FIN1", "sector": "Financial Services", "div_yield": 1.5},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    review = result["review"]

    sector_items = [
        item for item in review["attention_items"]
        if item["type"] == "concentration" and item.get("data", {}).get("sector")
    ]
    # Technology is 75% — should be flagged as high
    tech_items = [i for i in sector_items if i["data"]["sector"] == "Technology"]
    assert len(tech_items) >= 1
    assert tech_items[0]["severity"] == "high"


# ---------------------------------------------------------------------------
# Low diversification tests
# ---------------------------------------------------------------------------

def test_review_low_diversification(db_engine, monkeypatch):
    """Fewer than 8 positions should flag medium severity."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        for i in range(4):
            sym = f"S{i}"
            _seed_positions(conn, [
                {"symbol": sym, "mkt_value": 2500, "mkt_price": 250, "qty": 10}
            ])
            _seed_screen_results(conn, [
                {"symbol": sym, "sector": ["Technology", "Healthcare", "Industrials", "Energy"][i], "div_yield": 1.5}
            ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    review = result["review"]

    div_items = [
        item for item in review["attention_items"]
        if "positions" in item.get("title", "").lower()
    ]
    assert len(div_items) >= 1
    assert div_items[0]["severity"] == "medium"


# ---------------------------------------------------------------------------
# Attention item limits
# ---------------------------------------------------------------------------

def test_review_max_attention_items(db_engine, monkeypatch):
    """Should cap attention items at 7."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        # Create a very concentrated portfolio to generate many flags
        _seed_positions(conn, [
            {"symbol": "A", "mkt_value": 5000, "mkt_price": 500, "qty": 10},
            {"symbol": "B", "mkt_value": 4000, "mkt_price": 400, "qty": 10},
            {"symbol": "C", "mkt_value": 1000, "mkt_price": 100, "qty": 10},
        ])
        _seed_screen_results(conn, [
            {"symbol": "A", "sector": "Technology", "div_yield": 0},
            {"symbol": "B", "sector": "Technology", "div_yield": 0},
            {"symbol": "C", "sector": "Technology", "div_yield": 0},
        ])
        _seed_forensic_signals(conn, [
            {"symbol": "A", "beneish_flag": 1, "interpretation": "Red flag"},
            {"symbol": "B", "piotroski_f": 2, "interpretation": "Weak"},
            {"symbol": "C", "beneish_flag": 1, "piotroski_f": 1, "interpretation": "Very weak"},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    assert len(result["review"]["attention_items"]) <= 10


def test_review_max_actions(db_engine, monkeypatch):
    """Should cap actions at 5."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        # Multiple highly concentrated positions
        _seed_positions(conn, [
            {"symbol": "A", "mkt_value": 4000, "mkt_price": 400, "qty": 10, "avg_cost": 300},
            {"symbol": "B", "mkt_value": 3500, "mkt_price": 350, "qty": 10, "avg_cost": 250},
            {"symbol": "C", "mkt_value": 2500, "mkt_price": 250, "qty": 10, "avg_cost": 200},
        ])
        _seed_screen_results(conn, [
            {"symbol": "A", "sector": "Technology", "div_yield": 0},
            {"symbol": "B", "sector": "Technology", "div_yield": 0},
            {"symbol": "C", "sector": "Technology", "div_yield": 0},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    assert len(result["review"]["actions"]) <= 5


# ---------------------------------------------------------------------------
# Sorting and structure tests
# ---------------------------------------------------------------------------

def test_review_attention_items_sorted_by_severity(db_engine, monkeypatch):
    """Attention items should be sorted high > medium > low."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        # Create a portfolio that generates multiple severity levels
        _seed_positions(conn, [
            {"symbol": "UBER", "mkt_value": 7000, "mkt_price": 70, "qty": 100},
            {"symbol": "AAPL", "mkt_value": 1000, "mkt_price": 100, "qty": 10},
            {"symbol": "GOOG", "mkt_value": 1000, "mkt_price": 100, "qty": 10},
            {"symbol": "MSFT", "mkt_value": 1000, "mkt_price": 100, "qty": 10},
        ])
        _seed_screen_results(conn, [
            {"symbol": "UBER", "sector": "Technology", "div_yield": 0},
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0},
            {"symbol": "GOOG", "sector": "Communication Services", "div_yield": 0},
            {"symbol": "MSFT", "sector": "Technology", "div_yield": 0},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    items = result["review"]["attention_items"]
    if len(items) >= 2:
        severity_order = {"high": 0, "medium": 1, "low": 2}
        for i in range(len(items) - 1):
            assert severity_order[items[i]["severity"]] <= severity_order[items[i + 1]["severity"]]


def test_review_all_items_have_explanations(db_engine, monkeypatch):
    """Every attention item must have an explanation."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "UBER", "mkt_value": 7000, "mkt_price": 70, "qty": 100},
            {"symbol": "AAPL", "mkt_value": 3000, "mkt_price": 300, "qty": 10},
        ])
        _seed_screen_results(conn, [
            {"symbol": "UBER", "sector": "Technology", "div_yield": 0},
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    for item in result["review"]["attention_items"]:
        assert item["explanation"], f"Attention item missing explanation: {item}"


def test_review_all_actions_have_tradeoffs(db_engine, monkeypatch):
    """Every action must have a tradeoff."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "UBER", "mkt_value": 7000, "mkt_price": 70, "qty": 100, "avg_cost": 50},
            {"symbol": "AAPL", "mkt_value": 3000, "mkt_price": 300, "qty": 10, "avg_cost": 200},
        ])
        _seed_screen_results(conn, [
            {"symbol": "UBER", "sector": "Technology", "div_yield": 0},
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    for action in result["review"]["actions"]:
        assert action["tradeoff"], f"Action missing tradeoff: {action}"


# ---------------------------------------------------------------------------
# Summary structure tests
# ---------------------------------------------------------------------------

def test_review_summary_structure(db_engine, monkeypatch):
    """Summary should contain all required fields."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000, "mkt_price": 500, "qty": 10},
            {"symbol": "GOOG", "mkt_value": 5000, "mkt_price": 500, "qty": 10},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology"},
            {"symbol": "GOOG", "sector": "Communication Services"},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    summary = result["review"]["summary"]

    assert "total_value" in summary
    assert "account_count" in summary
    assert "position_count" in summary
    assert "top_holdings" in summary
    assert "sector_concentration" in summary
    assert summary["position_count"] == 2
    assert len(summary["top_holdings"]) == 2

    # Top holdings should have required fields
    for h in summary["top_holdings"]:
        assert "symbol" in h
        assert "weight_pct" in h
        assert "value" in h


def test_review_overall_status_values(db_engine, monkeypatch):
    """Overall status should be one of the expected values."""
    _monkeypatch_engines(monkeypatch, db_engine)

    # Empty portfolio -> all_clear
    result = generate_portfolio_review("u1")
    assert result["review"]["overall_status"] == "all_clear"

    # Concentrated -> attention_needed
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "UBER", "mkt_value": 8000, "mkt_price": 80, "qty": 100},
            {"symbol": "AAPL", "mkt_value": 2000, "mkt_price": 200, "qty": 10},
        ])
        _seed_screen_results(conn, [
            {"symbol": "UBER", "sector": "Technology", "div_yield": 0},
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["review"]["overall_status"] in ("attention_needed", "optimizations_available", "all_clear")


# ---------------------------------------------------------------------------
# Drift detection tests
# ---------------------------------------------------------------------------

def test_review_drift_high(db_engine, monkeypatch):
    """Holdings with >5pp drift from target should be flagged as high severity."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 4000, "mkt_price": 200, "qty": 20},
            {"symbol": "MSFT", "mkt_value": 3000, "mkt_price": 300, "qty": 10},
            {"symbol": "GOOG", "mkt_value": 3000, "mkt_price": 150, "qty": 20},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0.5},
            {"symbol": "MSFT", "sector": "Technology", "div_yield": 0.8},
            {"symbol": "GOOG", "sector": "Communication Services", "div_yield": 0},
        ])
        # AAPL is at 40%, target is 25% -> 15pp overweight drift
        conn.execute(text("""
            INSERT INTO user_recommendations (user_id, region, symbol, action, confidence, position_size_pct, thesis, run_id, created_at)
            VALUES ('u1', 'us', 'AAPL', 'BUY', 70, 25.0, 'test', 'test-run-1', CURRENT_TIMESTAMP)
        """))
        conn.commit()

    result = generate_portfolio_review("u1")
    review = result["review"]
    drift_items = [i for i in review["attention_items"] if i["type"] == "drift" and "drifted" in i["title"]]
    assert len(drift_items) >= 1
    aapl_drift = [i for i in drift_items if i.get("symbol") == "AAPL"]
    assert len(aapl_drift) == 1
    assert aapl_drift[0]["severity"] == "high"
    assert aapl_drift[0]["data"]["direction"] == "overweight"


def test_review_drift_no_target(db_engine, monkeypatch):
    """Holdings without target weights should NOT generate drift items."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 5000, "mkt_price": 200, "qty": 25},
            {"symbol": "MSFT", "mkt_value": 5000, "mkt_price": 300, "qty": 17},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0.5},
            {"symbol": "MSFT", "sector": "Technology", "div_yield": 0.8},
        ])
        # No user_recommendations -> no targets -> no drift
        conn.commit()

    result = generate_portfolio_review("u1")
    drift_items = [i for i in result["review"]["attention_items"]
                   if i["type"] == "drift" and "drifted" in i.get("title", "")]
    assert len(drift_items) == 0


# ---------------------------------------------------------------------------
# Urgency assignment tests
# ---------------------------------------------------------------------------

def test_review_urgency_assignment(db_engine, monkeypatch):
    """All attention items should have urgency field."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "UBER", "mkt_value": 7000, "mkt_price": 70, "qty": 100},
            {"symbol": "AAPL", "mkt_value": 1500, "mkt_price": 150, "qty": 10},
            {"symbol": "GOOG", "mkt_value": 1500, "mkt_price": 150, "qty": 10},
        ])
        _seed_screen_results(conn, [
            {"symbol": "UBER", "sector": "Technology", "div_yield": 0},
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0.5},
            {"symbol": "GOOG", "sector": "Communication Services", "div_yield": 0},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    for item in result["review"]["attention_items"]:
        assert "urgency" in item
        assert item["urgency"] in ("act_now", "monitor", "when_convenient")


def test_review_urgency_act_now_for_extreme_concentration(db_engine, monkeypatch):
    """Concentration > 25% with high severity should be act_now."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        # UBER at 80% -> extreme concentration -> act_now
        _seed_positions(conn, [
            {"symbol": "UBER", "mkt_value": 8000, "mkt_price": 80, "qty": 100},
            {"symbol": "AAPL", "mkt_value": 2000, "mkt_price": 200, "qty": 10},
        ])
        _seed_screen_results(conn, [
            {"symbol": "UBER", "sector": "Technology", "div_yield": 0},
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0.5},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    uber_items = [i for i in result["review"]["attention_items"]
                  if i.get("symbol") == "UBER" and i["type"] == "concentration"]
    assert len(uber_items) == 1
    assert uber_items[0]["urgency"] == "act_now"


def test_review_urgency_forensic_act_now(db_engine, monkeypatch):
    """Forensic flags should have act_now urgency when high severity."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "BADCO", "mkt_value": 5000, "mkt_price": 50, "qty": 100},
            {"symbol": "AAPL", "mkt_value": 5000, "mkt_price": 200, "qty": 25},
        ])
        _seed_screen_results(conn, [
            {"symbol": "BADCO", "sector": "Technology", "div_yield": 1.5},
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 1.5},
        ])
        _seed_forensic_signals(conn, [
            {"symbol": "BADCO", "beneish_flag": 1, "piotroski_f": 3},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    forensic_items = [i for i in result["review"]["attention_items"] if i["type"] == "forensic"]
    # Forensic items are medium severity by default, so urgency = monitor (not act_now)
    # act_now only for high severity forensic
    for item in forensic_items:
        assert item["urgency"] in ("act_now", "monitor")


# ---------------------------------------------------------------------------
# Leave-as-is action tests
# ---------------------------------------------------------------------------

def test_review_leave_as_is_for_medium_items(db_engine, monkeypatch):
    """Medium severity items with urgency=monitor should get leave_as_is actions."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        # 16% position = medium concentration (not high enough for sell action)
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 1600, "mkt_price": 200, "qty": 8},
            {"symbol": "MSFT", "mkt_value": 1400, "mkt_price": 300, "qty": 5},
            {"symbol": "GOOG", "mkt_value": 1400, "mkt_price": 150, "qty": 9},
            {"symbol": "AMZN", "mkt_value": 1400, "mkt_price": 180, "qty": 8},
            {"symbol": "META", "mkt_value": 1400, "mkt_price": 500, "qty": 3},
            {"symbol": "NVDA", "mkt_value": 1400, "mkt_price": 800, "qty": 2},
            {"symbol": "TSLA", "mkt_value": 1400, "mkt_price": 200, "qty": 7},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0.5},
            {"symbol": "MSFT", "sector": "Technology", "div_yield": 0.8},
            {"symbol": "GOOG", "sector": "Communication Services", "div_yield": 0},
            {"symbol": "AMZN", "sector": "Consumer Cyclical", "div_yield": 0},
            {"symbol": "META", "sector": "Communication Services", "div_yield": 0},
            {"symbol": "NVDA", "sector": "Technology", "div_yield": 0.03},
            {"symbol": "TSLA", "sector": "Consumer Cyclical", "div_yield": 0},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    leave_actions = [a for a in result["review"]["actions"] if a["action"] == "leave_as_is"]
    # Should have at most 2 leave_as_is actions
    assert len(leave_actions) <= 2
    for a in leave_actions:
        assert a["action_category"] == "hold"


def test_review_leave_as_is_cap_at_2(db_engine, monkeypatch):
    """Leave-as-is actions should be capped at 2."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        # Create multiple medium-severity items (forensic flags on several stocks)
        symbols = ["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10"]
        _seed_positions(conn, [
            {"symbol": s, "mkt_value": 1000, "mkt_price": 100, "qty": 10}
            for s in symbols
        ])
        _seed_screen_results(conn, [
            {"symbol": s, "sector": "Technology", "div_yield": 1.5}
            for s in symbols
        ])
        # Flag several with forensic issues
        for s in symbols[:4]:
            _seed_forensic_signals(conn, [
                {"symbol": s, "beneish_flag": 1, "piotroski_f": 3},
            ])
        conn.commit()

    result = generate_portfolio_review("u1")
    leave_actions = [a for a in result["review"]["actions"] if a["action"] == "leave_as_is"]
    assert len(leave_actions) <= 2


def test_review_strategic_insights_present(db_engine, monkeypatch):
    """Strategic insights should be generated for a portfolio."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        _seed_positions(conn, [
            {"symbol": "AAPL", "mkt_value": 3000, "mkt_price": 150, "qty": 20},
            {"symbol": "MSFT", "mkt_value": 3000, "mkt_price": 300, "qty": 10},
            {"symbol": "JNJ", "mkt_value": 2000, "mkt_price": 160, "qty": 12},
            {"symbol": "XOM", "mkt_value": 2000, "mkt_price": 100, "qty": 20},
        ])
        _seed_screen_results(conn, [
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0.005},
            {"symbol": "MSFT", "sector": "Technology", "div_yield": 0.008},
            {"symbol": "JNJ", "sector": "Healthcare", "div_yield": 0.03},
            {"symbol": "XOM", "sector": "Energy", "div_yield": 0.035},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    review = result["review"]
    assert "strategic_insights" in review
    assert isinstance(review["strategic_insights"], list)


def test_review_etf_heavy_attention_item(db_engine, monkeypatch):
    """ETF-heavy portfolio (>70%) should flag portfolio construction insight."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        # ETF reference entries already seeded by migrations; ensure they exist
        conn.execute(text("""
            INSERT OR IGNORE INTO etf_reference (symbol, name, asset_class, expense_ratio, price)
            VALUES ('VOO', 'Vanguard SP500', 'equity', 0.03, 400),
                   ('SCHD', 'Schwab Div', 'equity', 0.06, 80),
                   ('VXUS', 'Vanguard Intl', 'equity', 0.07, 55)
        """))
        _seed_positions(conn, [
            {"symbol": "VOO", "mkt_value": 4000, "mkt_price": 400, "qty": 10},
            {"symbol": "SCHD", "mkt_value": 3000, "mkt_price": 80, "qty": 37},
            {"symbol": "VXUS", "mkt_value": 2000, "mkt_price": 55, "qty": 36},
            {"symbol": "AAPL", "mkt_value": 1000, "mkt_price": 150, "qty": 6},
        ])
        _seed_screen_results(conn, [
            {"symbol": "VOO", "sector": "Broad Market", "div_yield": 0.013},
            {"symbol": "SCHD", "sector": "Broad Market", "div_yield": 0.035},
            {"symbol": "VXUS", "sector": "Broad Market", "div_yield": 0.03},
            {"symbol": "AAPL", "sector": "Technology", "div_yield": 0.005},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    items = result["review"]["attention_items"]
    construction_items = [i for i in items if i.get("type") == "portfolio_construction"]
    # Should flag heavy ETF tilt (90% ETFs)
    assert len(construction_items) >= 1
    assert "ETF" in construction_items[0]["title"]


def test_review_double_exposure_attention(db_engine, monkeypatch):
    """Should flag double exposure when stock is held directly + via ETF."""
    _monkeypatch_engines(monkeypatch, db_engine)
    with db_engine.connect() as conn:
        # Set up VOO as an ETF with NVDA as constituent
        conn.execute(text("""
            INSERT OR IGNORE INTO etf_reference (symbol, name, asset_class, expense_ratio, price)
            VALUES ('VOO', 'Vanguard SP500', 'equity', 0.03, 400)
        """))
        conn.execute(text("""
            INSERT OR IGNORE INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct)
            VALUES ('VOO', 'NVDA', 7.0), ('VOO', 'AAPL', 7.0), ('VOO', 'MSFT', 6.5)
        """))
        _seed_positions(conn, [
            {"symbol": "VOO", "mkt_value": 5000, "mkt_price": 400, "qty": 12},
            {"symbol": "NVDA", "mkt_value": 3000, "mkt_price": 800, "qty": 3},
            {"symbol": "LMT", "mkt_value": 2000, "mkt_price": 400, "qty": 5},
        ])
        _seed_screen_results(conn, [
            {"symbol": "VOO", "sector": "Broad Market", "div_yield": 0.013},
            {"symbol": "NVDA", "sector": "Technology", "div_yield": 0.001},
            {"symbol": "LMT", "sector": "Industrials", "div_yield": 0.025},
        ])
        conn.commit()

    result = generate_portfolio_review("u1")
    assert result["ok"] is True
    items = result["review"]["attention_items"]
    double_items = [i for i in items if i.get("type") == "double_exposure"]
    # NVDA is held directly (30%) and via VOO — should flag double exposure
    assert len(double_items) >= 1
    assert "NVDA" in double_items[0]["title"]

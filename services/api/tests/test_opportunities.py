"""Tests for the unified opportunities engine."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # Create legacy tables not in migrations
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_research (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, name TEXT, user_id TEXT, region TEXT DEFAULT 'us',
                run_ts TEXT, analyst_view TEXT, conviction REAL,
                summary TEXT, why_now TEXT, thesis TEXT, risks TEXT,
                key_risks_json TEXT, probability_bull REAL, primary_risk TEXT,
                key_disagreements TEXT, checklist_json TEXT, model_version TEXT,
                upside_pct REAL, target_range_json TEXT, signals_json TEXT,
                price_signals_json TEXT, valuation_gap_json TEXT,
                evidence_ids_json TEXT, evidence_quotes_json TEXT,
                sell_side_json TEXT, consensus_comparison_json TEXT,
                price_snapshot_json TEXT, sector TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS analyst_rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT, user_id TEXT, region TEXT DEFAULT 'us',
                run_ts TEXT, analyst_view TEXT, conviction REAL,
                upside_pct REAL, target_range_json TEXT
            )
        """))
        conn.commit()
    return eng


def _seed_analyst_data(eng, symbols=None):
    """Seed analyst_research + analyst_rankings with POSITIVE ideas."""
    symbols = symbols or ["AAPL", "MSFT", "GOOG"]
    with eng.connect() as conn:
        for sym in symbols:
            conn.execute(text("""
                INSERT INTO analyst_research
                    (symbol, name, user_id, region, run_ts, analyst_view, conviction,
                     summary, why_now, thesis, risks, key_risks_json,
                     probability_bull, primary_risk, key_disagreements,
                     checklist_json, model_version)
                VALUES
                    (:sym, :name, 'default', 'us', datetime('now'), 'POSITIVE', 75,
                     'Strong growth', 'Earnings beat', 'Bull thesis', 'Overvaluation',
                     '["risk1"]', 0.72, 'Rate hikes', '["rates","valuation"]',
                     '{"adversarial_debate_used": true}', 'test')
            """), {"sym": sym, "name": f"{sym} Inc"})
            conn.execute(text("""
                INSERT INTO analyst_rankings
                    (symbol, user_id, region, run_ts, analyst_view, conviction,
                     upside_pct, target_range_json)
                VALUES
                    (:sym, 'default', 'us', datetime('now'), 'POSITIVE', 75,
                     25.0, '{"low": 100, "mid": 125, "high": 150}')
            """), {"sym": sym})
        conn.commit()


def _seed_universe_scores(eng, symbols=None):
    """Seed universe_scores with POSITIVE wide-pool entries."""
    symbols = symbols or [("NVDA", 82), ("AMD", 71), ("TSLA", 68), ("META", 65)]
    with eng.connect() as conn:
        for sym, score in symbols:
            conn.execute(text("""
                INSERT INTO universe_scores
                    (symbol, region, run_ts, view, score_composite, conviction,
                     upside_pct, sector, industry, market_cap, pe_fwd, fcf_yield,
                     growth_rate, vol_1y)
                VALUES
                    (:sym, 'us', datetime('now'), 'POSITIVE', :score, :conv,
                     15.0, 'Technology', 'Semiconductors', 500000000000, 25.0, 0.04,
                     0.20, 0.30)
            """), {"sym": sym, "score": score, "conv": score - 10})
        conn.commit()


def _seed_portfolio(eng, symbols=None):
    """Seed portfolio_positions."""
    symbols = symbols or [("AAPL", 50000, "Technology"), ("JPM", 30000, "Financials")]
    with eng.connect() as conn:
        for sym, mkt_val, sector in symbols:
            conn.execute(text("""
                INSERT INTO portfolio_positions
                    (user_id, account_id, symbol, qty, avg_cost, mkt_value, region)
                VALUES ('default', 'primary', :sym, 100, :cost, :val, 'us')
            """), {"sym": sym, "cost": mkt_val / 100, "val": mkt_val})
        conn.commit()


# ── Tests ──────────────────────────────────────────────────────────────────


def test_import():
    from app.engines.opportunities import get_unified_opportunities
    assert callable(get_unified_opportunities)


def test_empty_pools(db_engine, monkeypatch):
    """No data → returns empty opportunities."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=10)
    assert result["ok"] is True
    assert result["opportunities"] == []


def _mock_deep_pool(symbols):
    """Create mock deep pool ideas (bypasses analyst.py PostgreSQL queries)."""
    return [
        {"symbol": s, "name": f"{s} Inc", "conviction": 75, "upside_pct": 25,
         "summary": "Strong growth", "why_now": "Earnings beat", "view": "POSITIVE",
         "sector": "Technology", "probability_bull": 0.72, "primary_risk": "Rate hikes",
         "debate_used": True, "last_updated": "2026-04-10T00:00:00Z",
         "_source": "analyst_pipeline", "_data_depth": "deep"}
        for s in symbols
    ]


def test_deep_pool_only(db_engine, monkeypatch):
    """LA-blessed deep pool returns ideas. Wide quant pool no longer
    contributes (removed 2026-04-17)."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.opportunities._load_deep_pool",
                        lambda uid, region: _mock_deep_pool(["AAPL", "MSFT", "GOOG"]))
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=10)
    assert result["ok"] is True
    opps = result["opportunities"]
    assert len(opps) == 3
    for o in opps:
        assert o.get("data_depth") == "deep"
        assert o.get("source") == "lead_analyst"
        assert o.get("opportunity_score") is not None
        assert o.get("channel") is not None


def test_quant_only_no_longer_surfaces(db_engine, monkeypatch):
    """Universe_scores POSITIVE without an LA verdict produces NO opportunities.

    This is the BMY/APO/COF case from production: quant rated POSITIVE,
    LA either NEUTRAL or no verdict, widget should hide them entirely.
    """
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.opportunities._load_deep_pool",
                        lambda uid, region: [])
    _seed_universe_scores(db_engine)  # NVDA, AMD, TSLA, META all POSITIVE per quant
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=10)
    assert result["ok"] is True
    assert result["opportunities"] == []
    assert result["meta"].get("reason") == "no_lead_analyst_positive"


def test_la_blessed_with_quant_enrichment_available(db_engine, monkeypatch):
    """When BOTH have a symbol, LA wins (only one source now). Quant data is
    no longer merged in as a separate candidate."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.opportunities._load_deep_pool",
                        lambda uid, region: _mock_deep_pool(["NVDA"]))
    _seed_universe_scores(db_engine, [("NVDA", 85), ("AMD", 70)])
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=10)
    opps = result["opportunities"]
    syms = {o["symbol"] for o in opps}
    assert "NVDA" in syms       # LA-blessed → in
    assert "AMD" not in syms    # quant only → out (no LA row)


def test_held_symbols_excluded(db_engine, monkeypatch):
    """Held symbols should be excluded from opportunities."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.opportunities._load_deep_pool",
                        lambda uid, region: _mock_deep_pool(["AAPL", "MSFT"]))
    _seed_portfolio(db_engine, [("AAPL", 50000, "Technology")])
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=10)
    opps = result["opportunities"]
    syms = [o["symbol"] for o in opps]
    assert "AAPL" not in syms  # held → excluded
    assert "MSFT" in syms  # not held → included


def test_scoring_components(db_engine, monkeypatch):
    """Verify scoring produces reasonable values."""
    from app.engines.opportunities import _score_opportunity, _clamp
    candidate = {
        "symbol": "TEST",
        "conviction": 80,
        "upside_pct": 30,
        "data_depth": "deep",
        "sector": "Healthcare",
        "held": False,
        "last_updated": None,
    }
    portfolio = {
        "held_symbols": set(),
        "held_sectors": {"Technology": 0.50},
        "missing_sectors": ["Healthcare"],
        "underweight_sectors": [],
        "concentration_hhi": 2000,
        "has_portfolio": True,
    }
    alignment = {"TEST": 0.8}
    score = _score_opportunity(candidate, portfolio, alignment)
    assert 50 < score < 100  # high conviction + fills gap + deep → high score


def test_channel_assignment():
    """Verify channel assignment logic. After 2026-04-17 simplification,
    every candidate is LA-blessed; depth check removed."""
    from app.engines.opportunities import _assign_channel
    portfolio = {"missing_sectors": ["Healthcare"], "held_sectors": {}}

    # High conviction (any depth — depth check retired)
    c1 = {"conviction": 75, "debate_used": True,
           "probability_bull": 0.72, "portfolio_fit_score": 30, "_short_interest_pct": 0}
    ch1, _ = _assign_channel(c1, portfolio)
    assert ch1 == "high_conviction"

    # Portfolio fit (high fit_score, conviction below high_conviction threshold)
    c2 = {"conviction": 55, "debate_used": False,
           "probability_bull": None, "portfolio_fit_score": 50,
           "_short_interest_pct": 0, "portfolio_tags": ["Fills Healthcare gap"]}
    ch2, _ = _assign_channel(c2, portfolio)
    assert ch2 == "portfolio_fit"


def test_portfolio_tags():
    """Verify portfolio tag computation."""
    from app.engines.opportunities import _compute_portfolio_tags
    portfolio = {
        "missing_sectors": ["Healthcare"],
        "underweight_sectors": ["Energy"],
        "held_sectors": {"Technology": 0.45},
        "concentration_hhi": 2000,
    }
    # Fills gap
    c1 = {"sector": "Healthcare"}
    tags1 = _compute_portfolio_tags(c1, portfolio)
    assert any("Healthcare" in t for t in tags1)

    # Overweight sector but strong conviction
    c2 = {"sector": "Technology"}
    tags2 = _compute_portfolio_tags(c2, portfolio)
    assert any("Technology" in t for t in tags2)

    # Reduces concentration
    c3 = {"sector": "Utilities"}
    tags3 = _compute_portfolio_tags(c3, portfolio)
    assert any("concentration" in t.lower() for t in tags3)


def test_disabled_flag(db_engine, monkeypatch):
    """When OPPORTUNITIES_ENABLED=0, returns empty."""
    monkeypatch.setattr("app.engines.opportunities.OPPORTUNITIES_ENABLED", False)
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default")
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_limit_respected(db_engine, monkeypatch):
    """Limit parameter caps results.

    Note (2026-04-17): wide_pool no longer surfaces; quant POSITIVE alone
    yields 0 opportunities. Test now asserts the limit is honored when
    deep pool produces enough rows.
    """
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)
    monkeypatch.setattr(
        "app.engines.opportunities._load_deep_pool",
        lambda uid, region: _mock_deep_pool([f"SYM{i}" for i in range(15)]),
    )
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=5)
    assert len(result["opportunities"]) <= 5


# ---------------------------------------------------------------------------
# Strict Lead Analyst gating — added 2026-04-17
# (replaces the old wide-pool merge behaviour)
# ---------------------------------------------------------------------------


def _seed_analyst_research_row(eng, *, symbol, view, model_version, days_old=0,
                                conviction=60.0, user_id="default"):
    """Insert a single analyst_research row with explicit version + age.
    Uses both `view` and `analyst_view` columns for compat with the test
    schema (which mirrors the legacy pre-rename shape)."""
    from datetime import datetime, timedelta, timezone
    ts = (datetime.now(timezone.utc) - timedelta(days=days_old)).isoformat()
    with eng.begin() as conn:
        # Determine which column the test fixture exposes for view.
        cols = [r[1] for r in conn.execute(text(
            "PRAGMA table_info(analyst_research)"
        )).fetchall()]
        has_view = "view" in cols
        has_analyst_view = "analyst_view" in cols
        if not has_view:
            conn.execute(text("ALTER TABLE analyst_research ADD COLUMN view TEXT"))
        view_col_pair = "view = :view"
        cols_list = ["symbol", "user_id", "region", "run_ts",
                     "conviction", "model_version", "view"]
        vals_list = [":sym", ":uid", "'us'", ":ts", ":conv", ":mv", ":view"]
        if has_analyst_view:
            cols_list.append("analyst_view")
            vals_list.append(":view")
        conn.execute(
            text(f"INSERT INTO analyst_research ({', '.join(cols_list)}) "
                 f"VALUES ({', '.join(vals_list)})"),
            {"sym": symbol, "uid": user_id, "ts": ts,
             "conv": conviction, "mv": model_version, "view": view},
        )


def test_excludes_quant_positive_la_neutral(db_engine, monkeypatch):
    """Real bug from prod: BMY POSITIVE in universe_scores but NEUTRAL per
    today's Lead Analyst → must NOT surface in opportunities."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)
    _seed_universe_scores(db_engine, [("BMY", 82)])
    _seed_analyst_research_row(db_engine, symbol="BMY", view="NEUTRAL",
                                model_version="lead_analyst:v1", conviction=55)
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=20)
    syms = {o["symbol"] for o in result["opportunities"]}
    assert "BMY" not in syms


def test_excludes_legacy_analyst_v5(db_engine, monkeypatch):
    """Real bug from prod: APO/COF have 'analyst.py:v5' POSITIVE rows from
    days ago with thesis 'Data-readiness gate failed' → must be excluded."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)
    _seed_analyst_research_row(db_engine, symbol="APO", view="POSITIVE",
                                model_version="analyst.py:v5", days_old=2,
                                conviction=15)
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=20)
    syms = {o["symbol"] for o in result["opportunities"]}
    assert "APO" not in syms


def test_excludes_stale_lead_analyst(db_engine, monkeypatch):
    """LA POSITIVE row 8 days old (beyond 7-day cutoff) → excluded."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)
    _seed_analyst_research_row(db_engine, symbol="STALE", view="POSITIVE",
                                model_version="lead_analyst:v1", days_old=8,
                                conviction=70)
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=20)
    syms = {o["symbol"] for o in result["opportunities"]}
    assert "STALE" not in syms


def test_includes_fresh_lead_analyst_positive(db_engine, monkeypatch):
    """Happy path: LA POSITIVE today with v1 → surfaces in opportunities."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)
    _seed_analyst_research_row(db_engine, symbol="FRESH", view="POSITIVE",
                                model_version="lead_analyst:v1", days_old=0,
                                conviction=72)
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=20)
    syms = {o["symbol"] for o in result["opportunities"]}
    assert "FRESH" in syms
    fresh = next(o for o in result["opportunities"] if o["symbol"] == "FRESH")
    assert fresh["source"] == "lead_analyst"


def test_excludes_lead_analyst_v2_after_unification(db_engine, monkeypatch):
    """After 2026-04-17 unification, 'lead_analyst:v2' is no longer canonical;
    the strict equality filter excludes it. The backfill script migrates
    historical v2 rows to v1, so this should never surface in prod."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analyst.get_engine", lambda: db_engine)
    _seed_analyst_research_row(db_engine, symbol="V2SYM", view="POSITIVE",
                                model_version="lead_analyst:v2", days_old=1,
                                conviction=70)
    from app.engines.opportunities import get_unified_opportunities
    result = get_unified_opportunities(user_id="default", region="us", limit=20)
    syms = {o["symbol"] for o in result["opportunities"]}
    assert "V2SYM" not in syms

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
    """Phase 7.23g — LA-pure score: conviction + expected_return + fit +
    recency + depth. No screener factor inputs. Signature no longer
    accepts methodology_alignment."""
    from app.engines.opportunities import _score_opportunity
    candidate = {
        "symbol": "TEST",
        "conviction": 80,
        "upside_pct": 0.30,  # fraction, per Phase 7.22 contract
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
    score = _score_opportunity(candidate, portfolio)
    # High conviction (80) + strong expected return (30%) + fills gap + deep
    # → should land well above 50 / below 100.
    assert 50 < score < 100


def test_scoring_ignores_screener_factor_scores(db_engine):
    """Phase 7.23g regression guard — two candidates with identical LA
    fields but wildly different screener factor scores should produce
    IDENTICAL opportunity_score. The screener leak (W_METHODOLOGY=0.15)
    was removed; any regression that re-introduces it will break here.
    """
    from app.engines.opportunities import _score_opportunity
    portfolio = {
        "held_symbols": set(),
        "held_sectors": {},
        "missing_sectors": [],
        "underweight_sectors": [],
        "concentration_hhi": 0,
        "has_portfolio": False,
    }
    la_fields = {
        "conviction": 70,
        "upside_pct": 0.20,
        "data_depth": "deep",
        "sector": "Technology",
        "last_updated": None,
    }
    # Same LA fields, but A has screener growth=90 and B has screener growth=10.
    # If the old contamination returns, these would differ materially.
    cand_a = {**la_fields, "symbol": "A", "score_growth": 90.0}
    cand_b = {**la_fields, "symbol": "B", "score_growth": 10.0}
    score_a = _score_opportunity(cand_a, portfolio)
    score_b = _score_opportunity(cand_b, portfolio)
    assert score_a == score_b, (
        f"screener factor scores leaked into ranking: A={score_a} vs B={score_b}"
    )


def test_channel_assignment():
    """Phase 7.23g channel taxonomy: highest_upside / portfolio_fit /
    goal_alignment / contrarian. No momentum. No high_conviction."""
    from app.engines.opportunities import _assign_channel
    portfolio = {"missing_sectors": ["Healthcare"], "held_sectors": {}}

    # 1. Goal alignment — wins over everything else when aligned=True.
    c_goal = {"conviction": 55, "upside_pct": 0.15,
              "portfolio_fit_score": 10, "_short_interest_pct": 0}
    goal_aligned = {"aligned": True, "score": 0.82,
                    "rationale": "Aligns with your growth methodology"}
    ch_g, reason_g = _assign_channel(c_goal, portfolio, goal_alignment=goal_aligned)
    assert ch_g == "goal_alignment"
    assert "growth" in reason_g.lower()

    # 2. Portfolio fit — wins when fit_score>=40 and no goal alignment.
    c_fit = {"conviction": 55, "upside_pct": 0.10,
             "portfolio_fit_score": 50, "_short_interest_pct": 0,
             "portfolio_tags": ["Fills Healthcare gap"]}
    ch_f, _ = _assign_channel(c_fit, portfolio, goal_alignment=None)
    assert ch_f == "portfolio_fit"

    # 3. Contrarian — POSITIVE despite bearish signal, no sharper bucket.
    c_con = {"conviction": 65, "upside_pct": 0.20,
             "portfolio_fit_score": 10, "_short_interest_pct": 12.0}
    ch_c, reason_c = _assign_channel(c_con, portfolio, goal_alignment=None)
    assert ch_c == "contrarian"
    assert "short interest" in reason_c.lower()

    # 4. Highest upside — DEFAULT bucket for everything else.
    c_up = {"conviction": 70, "upside_pct": 0.25,
            "portfolio_fit_score": 10, "_short_interest_pct": 0}
    ch_u, reason_u = _assign_channel(c_up, portfolio, goal_alignment=None)
    assert ch_u == "highest_upside"
    assert "upside" in reason_u.lower()


def test_momentum_channel_retired():
    """Phase 7.23g — momentum bucket removed. Phase 7.46 — a row with low
    conviction (50) and weak upside (8%) that previously would have
    surfaced in either 'momentum' (retired) or 'highest_upside' (silent
    fallback) now fails both highest_upside floors and is dropped entirely
    (_assign_channel returns None). The momentum bucket is still gone."""
    from app.engines.opportunities import _assign_channel
    portfolio = {"missing_sectors": [], "held_sectors": {}}
    c = {
        "conviction": 50,
        "upside_pct": 0.08,
        "portfolio_fit_score": 10,
        "_short_interest_pct": 0,
        "signals": {"price_momentum_signal": {"label": "strong"}},
    }
    result = _assign_channel(c, portfolio, goal_alignment=None)
    assert result is None  # dropped: fails both conviction and return floors


# ── Phase 7.46: highest_upside floors ──────────────────────────────────────

def test_highest_upside_conviction_floor_drops_lcid_pattern():
    """Phase 7.46 — the motivating fix. LCID-pattern candidate (conviction=42,
    upside=60%) must NOT surface in highest_upside. The unused constant
    `_HIGHEST_UPSIDE_CONV_FLOOR = 55.0` is now enforced."""
    from app.engines.opportunities import _assign_channel
    portfolio = {"missing_sectors": [], "held_sectors": {}}
    c = {
        "conviction": 42, "upside_pct": 0.60,
        "portfolio_fit_score": 10, "_short_interest_pct": 0,
    }
    assert _assign_channel(c, portfolio) is None


def test_highest_upside_return_floor_drops_thin_upside():
    """Phase 7.46 — high conviction (70) with thin upside (8%) fails the
    return floor. A pick that isn't worth surfacing as 'highest upside'
    shouldn't get there just because conviction is strong. If it fits
    elsewhere (goal_alignment, portfolio_fit, contrarian) it still surfaces
    there; this test explicitly proves the highest_upside default is gated."""
    from app.engines.opportunities import _assign_channel
    portfolio = {"missing_sectors": [], "held_sectors": {}}
    c = {
        "conviction": 70, "upside_pct": 0.08,
        "portfolio_fit_score": 10, "_short_interest_pct": 0,
    }
    assert _assign_channel(c, portfolio) is None


def test_highest_upside_qualifies_at_boundary():
    """Phase 7.46 — a candidate exactly at the floor (conviction=55,
    upside=10%) must pass. Off-by-one regression guard."""
    from app.engines.opportunities import _assign_channel
    portfolio = {"missing_sectors": [], "held_sectors": {}}
    c = {
        "conviction": 55, "upside_pct": 0.10,
        "portfolio_fit_score": 10, "_short_interest_pct": 0,
    }
    result = _assign_channel(c, portfolio)
    assert result is not None
    ch, _reason = result
    assert ch == "highest_upside"


def test_highest_upside_comfortable_qualifier():
    """Phase 7.46 — clearly-qualifying pick (conviction=70, upside=25%)
    surfaces as highest_upside with expected reason text."""
    from app.engines.opportunities import _assign_channel
    portfolio = {"missing_sectors": [], "held_sectors": {}}
    c = {
        "conviction": 70, "upside_pct": 0.25,
        "portfolio_fit_score": 10, "_short_interest_pct": 0,
    }
    result = _assign_channel(c, portfolio)
    assert result is not None
    ch, reason = result
    assert ch == "highest_upside"
    assert "upside" in reason.lower()
    assert "conviction 70" in reason


def test_scoring_weights_sum_to_one_and_favor_conviction():
    """Phase 7.46 — invariant: the five score weights must sum to 1.0
    and W_CONVICTION >= W_EXPECTED_RETURN. If a future change rebalances
    toward upside magnitude again, this test will block it."""
    from app.engines.opportunities import (
        W_CONVICTION, W_EXPECTED_RETURN, W_FIT, W_RECENCY, W_DEPTH,
    )
    total = W_CONVICTION + W_EXPECTED_RETURN + W_FIT + W_RECENCY + W_DEPTH
    assert abs(total - 1.0) < 1e-9, f"weights sum to {total}, expected 1.0"
    assert W_CONVICTION >= W_EXPECTED_RETURN, (
        f"conviction weight ({W_CONVICTION}) must be >= expected return ({W_EXPECTED_RETURN}); "
        "this is the Phase 7.46 invariant"
    )


def test_rebalance_drops_lcid_pattern_below_strong_pick():
    """Phase 7.46 motivating regression — the LCID case. Before the rebalance,
    a conviction=42 / upside=60% pick scored 64 and outranked a conviction=70
    / upside=20% pick at 59. After the weight shift (W_CONVICTION 0.40→0.50,
    W_EXPECTED_RETURN 0.30→0.20), the strong-conviction pick ranks higher
    even though the weak pick has 3× the upside magnitude."""
    from app.engines.opportunities import _score_opportunity
    portfolio = {
        "held_symbols": set(), "held_sectors": {}, "missing_sectors": [],
        "underweight_sectors": [], "concentration_hhi": 0, "has_portfolio": False,
    }
    lcid_pattern = {"conviction": 42, "upside_pct": 0.60, "data_depth": "deep",
                    "last_updated": None, "sector": "Technology"}
    strong_pick = {"conviction": 70, "upside_pct": 0.20, "data_depth": "deep",
                   "last_updated": None, "sector": "Technology"}
    # (Both pass _score_opportunity unconditionally — the channel-level
    # drop happens in _assign_channel. This test isolates the scoring shift.)
    assert _score_opportunity(strong_pick, portfolio) > _score_opportunity(lcid_pattern, portfolio)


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


# ---------------------------------------------------------------------------
# Phase 7.47-followup-3 — live upside refresh
# ---------------------------------------------------------------------------

def test_refresh_live_prices_recomputes_upside(db_engine, monkeypatch):
    """If live price moved since the analysis ran, opportunity cards must
    show upside relative to the live price (matching what the symbol page
    shows), not the stale snapshot. Verifies the NVDA scenario the user
    flagged: analyzed at $182, target $298 → stored upside +63.7%; live
    price $208 → recomputed upside +43.3%."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    from app.engines.opportunities import _refresh_live_prices_and_upside

    # Seed a recent close for NVDA at the live price.
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO market_price_daily (symbol, region, ts, close, volume)
            VALUES ('NVDA', 'us', date('now'), 208.0, 50000000)
        """))

    candidates = {
        "NVDA": {
            "symbol": "NVDA",
            "upside_pct": 0.637,                        # stale: analysis @ $182
            "target_range": {"target_base": 298.0},
        },
        # Sanity: a candidate without target_base must be left untouched.
        "NOTARGET": {
            "symbol": "NOTARGET",
            "upside_pct": 0.20,
            "target_range": {},
        },
    }
    updated = _refresh_live_prices_and_upside(candidates, region="us")
    assert updated == 1
    nvda = candidates["NVDA"]
    # New upside ≈ (298 - 208) / 208 = 0.4327
    assert abs(nvda["upside_pct"] - 0.4327) < 0.005
    # Original snapshot preserved
    assert abs(nvda["upside_pct_at_analysis"] - 0.637) < 0.001
    assert nvda["live_price"] == 208.0
    # Untouched candidate
    assert candidates["NOTARGET"]["upside_pct"] == 0.20
    assert "live_price" not in candidates["NOTARGET"]


def test_refresh_skips_when_no_market_data(db_engine, monkeypatch):
    """Symbols absent from market_price_daily keep their stored upside."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    from app.engines.opportunities import _refresh_live_prices_and_upside

    candidates = {
        "GHOST": {
            "symbol": "GHOST",
            "upside_pct": 0.30,
            "target_range": {"target_base": 100.0},
        },
    }
    updated = _refresh_live_prices_and_upside(candidates, region="us")
    assert updated == 0
    assert candidates["GHOST"]["upside_pct"] == 0.30
    assert "upside_pct_at_analysis" not in candidates["GHOST"]


def test_refresh_handles_zero_target_base(db_engine, monkeypatch):
    """Negative or zero target_base must not produce nonsense upside."""
    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    from app.engines.opportunities import _refresh_live_prices_and_upside

    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO market_price_daily (symbol, region, ts, close, volume)
            VALUES ('ZEROTARG', 'us', date('now'), 50.0, 1000)
        """))
    candidates = {
        "ZEROTARG": {
            "symbol": "ZEROTARG",
            "upside_pct": 0.10,
            "target_range": {"target_base": 0.0},
        },
    }
    updated = _refresh_live_prices_and_upside(candidates, region="us")
    assert updated == 0
    assert candidates["ZEROTARG"]["upside_pct"] == 0.10


def test_refresh_live_upside_prefers_expected_over_base(db_engine, monkeypatch):
    """P0 (2026-06-02): the live-price refresh must anchor on the
    probability-weighted `expected` price, not `target_base`.

    When the bear scenario carries weight (expected < base), basing the card
    header on target_base overstated upside vs the symbol page, the scorecard,
    and the 'probability-weighted' tooltip + channel labels — the exact
    inconsistency surfaced in the CHTR chat review. The refresh must now match
    the analysis-time anchor: `headline = expected if expected is not None
    else target_base`.
    """
    from app.engines.opportunities import _refresh_live_prices_and_upside

    monkeypatch.setattr("app.engines.opportunities.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        for sym in ("AAA", "BBB"):
            conn.execute(text(
                "INSERT INTO market_price_daily (symbol, region, ts, close) "
                "VALUES (:s, 'us', '2026-06-02T00:00:00+00:00', 100.0)"
            ), {"s": sym})
        conn.commit()

    candidates = {
        # expected (120) diverges from base (150): header must anchor on expected
        "AAA": {"upside_pct": 0.50,
                "target_range": {"expected": 120.0, "target_base": 150.0}},
        # no expected → graceful fall back to base (140)
        "BBB": {"upside_pct": 0.99, "target_range": {"target_base": 140.0}},
    }
    n = _refresh_live_prices_and_upside(candidates)
    assert n == 2

    # AAA: anchored on expected (+20%), NOT base (+50%)
    assert candidates["AAA"]["upside_pct"] == pytest.approx(0.20)
    assert candidates["AAA"]["upside_pct"] != pytest.approx(0.50)
    assert candidates["AAA"]["upside_pct_at_analysis"] == 0.50  # snapshot preserved
    assert candidates["AAA"]["live_price"] == 100.0

    # BBB: falls back to base when expected absent (+40%)
    assert candidates["BBB"]["upside_pct"] == pytest.approx(0.40)

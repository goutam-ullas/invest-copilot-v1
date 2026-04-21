"""Phase 7.18a — integration tests for `eval_data_freshness` rewritten
against the canonical covered universe + `data_freshness` table.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text


pytestmark = pytest.mark.integration


@pytest.fixture
def patched_engine(db_engine, monkeypatch):
    """`db_engine` patches `app.db.get_engine` but covered_universe and
    integration_eval imported get_engine via `from ..db import get_engine`,
    so they hold a snapshot. Patch their module-local names too."""
    from app.engines import covered_universe as cu_mod
    from app.evals import integration_eval as ie_mod
    monkeypatch.setattr(cu_mod, "get_engine", lambda: db_engine)
    monkeypatch.setattr(ie_mod, "get_engine", lambda: db_engine)
    return db_engine


# ---------------------------------------------------------------------------
# Helpers — seed Pro user holdings + opportunity scores + data_freshness rows
# ---------------------------------------------------------------------------

def _seed_pro_user(conn, user_id: str = "u_pro_1") -> str:
    conn.execute(text("""
        INSERT INTO user_subscriptions (user_id, plan_tier, status)
        VALUES (:uid, 'pro', 'active')
    """), {"uid": user_id})
    return user_id


def _seed_holdings(conn, user_id: str, symbols: list[str]) -> None:
    for sym in symbols:
        conn.execute(text("""
            INSERT INTO portfolio_positions (symbol, user_id, account_id, qty)
            VALUES (:sym, :uid, 'a1', 10)
        """), {"sym": sym, "uid": user_id})


def _seed_opportunities(conn, symbols: list[str], run_ts: str | None = None) -> None:
    """Seed universe_scores so get_covered_universe returns these as opps."""
    if run_ts is None:
        run_ts = datetime.now(timezone.utc).isoformat()
    for i, sym in enumerate(symbols):
        conn.execute(text("""
            INSERT INTO universe_scores (symbol, region, run_ts, score_composite)
            VALUES (:sym, 'us', :ts, :score)
        """), {"sym": sym, "ts": run_ts, "score": 100 - i})


def _seed_data_freshness(conn, symbol: str, source: str,
                          last_refreshed: datetime | None,
                          consecutive_failures: int = 0) -> None:
    lr = last_refreshed.isoformat() if last_refreshed else None
    conn.execute(text("""
        INSERT INTO data_freshness
          (symbol, source, region, last_refreshed, consecutive_failures)
        VALUES (:sym, :src, 'us', :lr, :cf)
    """), {"sym": symbol, "src": source, "lr": lr, "cf": consecutive_failures})


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_empty_universe_returns_no_active_coverage(patched_engine):
    """Empty held + opps + recently_researched → benefit-of-doubt result."""
    from app.evals.integration_eval import eval_data_freshness
    out = eval_data_freshness()
    assert out["ok"] is True
    assert out["metrics"]["reason"] == "no_active_coverage"
    assert out["metrics"]["n_held"] == 0
    assert out["metrics"]["n_opportunities"] == 0


def test_held_below_floor_skipped_with_benefit_of_doubt(patched_engine):
    db_engine = patched_engine
    """n_held=5 (< _HELD_FLOOR=10) → early_stage_floor_skipped, gate passes."""
    now = datetime.now(timezone.utc)
    with db_engine.begin() as c:
        uid = _seed_pro_user(c)
        held_syms = ["AAPL", "MSFT", "GOOG", "AMZN", "TSLA"]
        _seed_holdings(c, uid, held_syms)
        # Even though all held symbols have NO data_freshness rows (would be
        # 'starving' → fail), the floor gives benefit of doubt.

    from app.evals.integration_eval import eval_data_freshness
    out = eval_data_freshness()
    assert out["ok"] is True
    assert out["passed"] is True  # benefit of doubt
    assert out["metrics"]["n_held"] == 5
    assert out["metrics"]["early_stage_floor_skipped"] is True


def test_held_at_floor_with_all_fresh_passes(patched_engine):
    db_engine = patched_engine
    """n_held=10 + all critical sources fresh → gate passes."""
    now = datetime.now(timezone.utc)
    fresh_ts = now - timedelta(hours=1)
    held_syms = [f"H{i}" for i in range(10)]

    with db_engine.begin() as c:
        uid = _seed_pro_user(c)
        _seed_holdings(c, uid, held_syms)
        for sym in held_syms:
            _seed_data_freshness(c, sym, "market_price_daily", fresh_ts)
            _seed_data_freshness(c, sym, "consensus_estimates", fresh_ts)
            _seed_data_freshness(c, sym, "forensic_signals", fresh_ts)
            _seed_data_freshness(c, sym, "insider_signals", fresh_ts)
            _seed_data_freshness(c, sym, "filing_sentiment", fresh_ts)

    from app.evals.integration_eval import eval_data_freshness
    out = eval_data_freshness()
    assert out["ok"] is True
    assert out["passed"] is True
    assert out["metrics"]["n_held"] == 10
    assert out["metrics"]["early_stage_floor_skipped"] is False
    assert out["metrics"]["held_critical_fresh_pct"] == 1.0
    assert out["metrics"]["held_overall_score"] == 1.0


def test_held_critical_stale_below_threshold_fails(patched_engine):
    db_engine = patched_engine
    """2 of 10 held symbols have stale market_price → held_critical=0.8 → fail."""
    now = datetime.now(timezone.utc)
    fresh_ts = now - timedelta(hours=1)
    stale_ts = now - timedelta(hours=72)  # past 6h held threshold for market_price
    held_syms = [f"H{i}" for i in range(10)]

    with db_engine.begin() as c:
        uid = _seed_pro_user(c)
        _seed_holdings(c, uid, held_syms)
        for i, sym in enumerate(held_syms):
            mp_ts = stale_ts if i < 2 else fresh_ts  # 2 stale, 8 fresh
            _seed_data_freshness(c, sym, "market_price_daily", mp_ts)
            _seed_data_freshness(c, sym, "consensus_estimates", fresh_ts)
            _seed_data_freshness(c, sym, "forensic_signals", fresh_ts)
            _seed_data_freshness(c, sym, "insider_signals", fresh_ts)
            _seed_data_freshness(c, sym, "filing_sentiment", fresh_ts)

    from app.evals.integration_eval import eval_data_freshness
    out = eval_data_freshness()
    assert out["ok"] is True
    # held_critical_fresh_pct = (8 fresh + 8 fresh consensus = 16) /
    # (10 + 10 = 20) — but per-symbol scoring averages: each of 2 stale
    # symbols has critical_pct=0.5 (1/2), each of 8 fresh symbols has 1.0
    # avg = (2*0.5 + 8*1.0) / 10 = 0.90
    assert out["metrics"]["held_critical_fresh_pct"] == 0.9
    assert out["passed"] is False  # 0.90 < 0.95


def test_failing_symbols_surface_in_failures(patched_engine):
    db_engine = patched_engine
    """Symbol with consecutive_failures >= 5 classified 'failing' + listed."""
    now = datetime.now(timezone.utc)
    fresh_ts = now - timedelta(hours=1)
    held_syms = [f"H{i}" for i in range(10)]

    with db_engine.begin() as c:
        uid = _seed_pro_user(c)
        _seed_holdings(c, uid, held_syms)
        for sym in held_syms:
            _seed_data_freshness(c, sym, "market_price_daily", fresh_ts)
            _seed_data_freshness(c, sym, "consensus_estimates", fresh_ts)
            _seed_data_freshness(c, sym, "forensic_signals", fresh_ts)
            _seed_data_freshness(c, sym, "insider_signals", fresh_ts)
            _seed_data_freshness(c, sym, "filing_sentiment", fresh_ts)

        # Mark H0's market_price as failing (overrides fresh classification)
        c.execute(text("""
            UPDATE data_freshness
            SET consecutive_failures = 7
            WHERE symbol = 'H0' AND source = 'market_price_daily'
        """))

    from app.evals.integration_eval import eval_data_freshness
    out = eval_data_freshness()
    assert out["ok"] is True
    # H0 failing on market_price should be in failures + per_source counters
    failing_syms = out["metrics"]["per_source"]["market_price_daily"]["held_failing_symbols"]
    assert "H0" in failing_syms
    assert any("H0" in f and "market_price_daily" in f and "failing" in f
               for f in out["failures"])


def test_opportunities_separate_metrics(patched_engine):
    db_engine = patched_engine
    """Opportunities tracked separately from held; soft-warn only."""
    now = datetime.now(timezone.utc)
    fresh_ts = now - timedelta(hours=1)
    stale_ts = now - timedelta(hours=72)
    held_syms = [f"H{i}" for i in range(10)]
    opp_syms = [f"O{i}" for i in range(20)]

    with db_engine.begin() as c:
        uid = _seed_pro_user(c)
        _seed_holdings(c, uid, held_syms)
        _seed_opportunities(c, opp_syms)
        # All held: fresh
        for sym in held_syms:
            for src in ("market_price_daily", "consensus_estimates",
                         "forensic_signals", "insider_signals", "filing_sentiment"):
                _seed_data_freshness(c, sym, src, fresh_ts)
        # All opps: stale market_price (past 24h opp threshold)
        for sym in opp_syms:
            _seed_data_freshness(c, sym, "market_price_daily", stale_ts)
            _seed_data_freshness(c, sym, "consensus_estimates", fresh_ts)
            _seed_data_freshness(c, sym, "forensic_signals", fresh_ts)
            _seed_data_freshness(c, sym, "insider_signals", fresh_ts)
            _seed_data_freshness(c, sym, "filing_sentiment", fresh_ts)

    from app.evals.integration_eval import eval_data_freshness
    out = eval_data_freshness()
    assert out["ok"] is True
    assert out["metrics"]["n_held"] == 10
    assert out["metrics"]["n_opportunities"] == 20
    # held: 100% critical fresh → passes
    assert out["metrics"]["held_critical_fresh_pct"] == 1.0
    # opps: market_price stale across all → critical_pct = 0.5 per symbol = 0.5 avg
    assert out["metrics"]["opportunities_critical_fresh_pct"] == 0.5
    # Gate ignores opp staleness — passes anyway
    assert out["passed"] is True

"""Phase 7.18f — tests for the retired-symbol soft-exclude in
`get_covered_universe`. Heuristic:

  consecutive_failures >= 10 on BOTH market_price_daily AND consensus_estimates
  AND (last_refreshed IS NULL OR last_refreshed < now - 30d)
  → drop from `opportunities` and `recently_researched`.
  Held symbols are NEVER excluded (user intent overrides).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text


pytestmark = pytest.mark.integration


@pytest.fixture
def patched_engine(db_engine, monkeypatch):
    from app.engines import covered_universe as cu_mod
    monkeypatch.setattr(cu_mod, "get_engine", lambda: db_engine)
    return db_engine


def _seed_pro(conn, uid="u_pro"):
    conn.execute(text("INSERT INTO user_subscriptions (user_id, plan_tier, status) "
                       "VALUES (:u, 'pro', 'active')"), {"u": uid})
    return uid


def _seed_holding(conn, uid, sym):
    conn.execute(text("INSERT INTO portfolio_positions (symbol, user_id, account_id, qty) "
                       "VALUES (:s, :u, 'a1', 10)"), {"s": sym, "u": uid})


_RUN_TS = datetime.now(timezone.utc).isoformat()


def _seed_opp(conn, sym, score=50.0, ts: str | None = None):
    """Seed a universe_scores row. Uses a SHARED run_ts by default — the
    `get_covered_universe` opps query filters to MAX(run_ts), so multiple
    seeds with different timestamps would only return the latest."""
    conn.execute(text("INSERT INTO universe_scores (symbol, region, run_ts, score_composite) "
                       "VALUES (:s, 'us', :ts, :sc)"), {"s": sym, "ts": ts or _RUN_TS, "sc": score})


def _seed_failing_critical(conn, sym, *, both_sources: bool, days_stale: int = 60):
    """Seed data_freshness rows with consecutive_failures=10 on critical sources."""
    old = (datetime.now(timezone.utc) - timedelta(days=days_stale)).isoformat()
    sources = ["market_price_daily"]
    if both_sources:
        sources.append("consensus_estimates")
    for src in sources:
        conn.execute(text("""
            INSERT INTO data_freshness
              (symbol, source, region, last_refreshed, consecutive_failures)
            VALUES (:s, :src, 'us', :lr, 10)
        """), {"s": sym, "src": src, "lr": old})


def test_symbol_failing_both_critical_sources_excluded_from_opps(patched_engine):
    """consecutive_failures>=10 on price + consensus + 60d stale → excluded."""
    with patched_engine.begin() as c:
        _seed_opp(c, "AAPL", 90)
        _seed_opp(c, "DEAD_SYM", 80)
        _seed_failing_critical(c, "DEAD_SYM", both_sources=True)

    from app.engines.covered_universe import get_covered_universe
    cu = get_covered_universe()
    assert "AAPL" in cu["opportunities"]
    assert "DEAD_SYM" not in cu["opportunities"]
    assert cu["n_retired_excluded"] == 1


def test_held_symbol_not_excluded_even_when_failing(patched_engine):
    """A symbol failing both critical sources but ALSO Pro-held stays in held."""
    with patched_engine.begin() as c:
        uid = _seed_pro(c)
        _seed_holding(c, uid, "DEAD_SYM")
        _seed_opp(c, "DEAD_SYM", 80)  # also in opps
        _seed_failing_critical(c, "DEAD_SYM", both_sources=True)

    from app.engines.covered_universe import get_covered_universe
    cu = get_covered_universe()
    # Held: kept (user intent overrides)
    assert "DEAD_SYM" in cu["held"]
    # Opportunities: excluded
    assert "DEAD_SYM" not in cu["opportunities"]


def test_symbol_failing_only_one_critical_source_not_excluded(patched_engine):
    """Failing only price (not consensus) → transient, NOT excluded."""
    with patched_engine.begin() as c:
        _seed_opp(c, "FLAKY_SYM", 70)
        _seed_failing_critical(c, "FLAKY_SYM", both_sources=False)  # price only

    from app.engines.covered_universe import get_covered_universe
    cu = get_covered_universe()
    assert "FLAKY_SYM" in cu["opportunities"]
    assert cu["n_retired_excluded"] == 0

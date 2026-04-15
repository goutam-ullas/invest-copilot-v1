"""Tests for analysis_eligibility.py — symbol eligibility for Lead Analyst analysis."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _seed_pro_user(conn, user_id="user1"):
    """Seed a Pro user with subscription."""
    conn.execute(text(
        "INSERT OR IGNORE INTO user_subscriptions (user_id, plan_tier, status) "
        "VALUES (:uid, 'pro', 'active')"
    ), {"uid": user_id})


def _seed_holdings(conn, user_id, symbols):
    """Seed portfolio positions."""
    for sym in symbols:
        conn.execute(text(
            "INSERT INTO portfolio_positions "
            "(user_id, account_id, symbol, qty, mkt_value, region) "
            "VALUES (:uid, 'acct1', :sym, 10, 1000, 'us')"
        ), {"uid": user_id, "sym": sym})


def _seed_universe_scores(conn, symbols_scores, region="us"):
    """Seed universe_scores with (symbol, composite_score) pairs."""
    for sym, score in symbols_scores:
        conn.execute(text(
            "INSERT INTO universe_scores "
            "(symbol, region, run_ts, score_composite, view) "
            "VALUES (:sym, :region, '2026-04-15', :score, 'NEUTRAL')"
        ), {"sym": sym, "region": region, "score": score})


# ---------------------------------------------------------------------------
# get_analysis_eligible_symbols
# ---------------------------------------------------------------------------

def test_pro_holdings_eligible(db_engine, monkeypatch):
    """Pro user holdings should be in the eligible set."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_pro_user(conn, "pro1")
        _seed_holdings(conn, "pro1", ["AAPL", "MSFT", "GOOG"])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = get_analysis_eligible_symbols(region="us")
    assert {"AAPL", "MSFT", "GOOG"} <= eligible


def test_starter_holdings_not_eligible(db_engine, monkeypatch):
    """Starter user holdings should NOT be in the eligible set."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('starter1', 'starter', 'active')"
        ))
        _seed_holdings(conn, "starter1", ["TSLA"])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = get_analysis_eligible_symbols(region="us")
    assert "TSLA" not in eligible


def test_top_n_screener_eligible(db_engine, monkeypatch):
    """Top N symbols by composite score should be eligible."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    symbols = [(f"SYM{i}", 100 - i) for i in range(10)]
    with db_engine.begin() as conn:
        _seed_universe_scores(conn, symbols)

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = get_analysis_eligible_symbols(region="us", top_n=5)
    # Top 5 by score: SYM0(100), SYM1(99), SYM2(98), SYM3(97), SYM4(96)
    assert {"SYM0", "SYM1", "SYM2", "SYM3", "SYM4"} <= eligible
    # SYM9 (score 91) should NOT be in top 5
    assert "SYM9" not in eligible


def test_union_of_pro_and_screener(db_engine, monkeypatch):
    """Eligible set is union of Pro holdings + top N screener."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_pro_user(conn, "pro1")
        _seed_holdings(conn, "pro1", ["RARE"])  # Not in screener
        _seed_universe_scores(conn, [("POPULAR", 99)])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = get_analysis_eligible_symbols(region="us")
    assert "RARE" in eligible  # From Pro holdings
    assert "POPULAR" in eligible  # From screener


def test_empty_returns_empty_set(db_engine, monkeypatch):
    """Empty DB should return empty set."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = get_analysis_eligible_symbols(region="us")
    assert eligible == set()


# ---------------------------------------------------------------------------
# get_symbols_needing_analysis
# ---------------------------------------------------------------------------

def test_all_eligible_need_analysis_when_no_freshness(db_engine, monkeypatch):
    """When no freshness records exist, all eligible symbols need analysis."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_pro_user(conn, "pro1")
        _seed_holdings(conn, "pro1", ["AAPL", "MSFT"])

    from app.engines.analysis_eligibility import get_symbols_needing_analysis
    needing = get_symbols_needing_analysis(region="us")
    assert set(needing) == {"AAPL", "MSFT"}


def test_fresh_symbols_skipped(db_engine, monkeypatch):
    """Symbols with recent lead_analyst freshness should be skipped."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    from datetime import datetime, timezone
    now_iso = datetime.now(timezone.utc).isoformat()
    with db_engine.begin() as conn:
        _seed_pro_user(conn, "pro1")
        _seed_holdings(conn, "pro1", ["AAPL", "MSFT"])
        # Mark AAPL as freshly analyzed (with timezone-aware ISO timestamp)
        conn.execute(text(
            "INSERT INTO data_freshness (symbol, source, region, last_refreshed) "
            "VALUES ('AAPL', 'lead_analyst', 'us', :ts)"
        ), {"ts": now_iso})

    from app.engines.analysis_eligibility import get_symbols_needing_analysis
    needing = get_symbols_needing_analysis(region="us")
    assert "MSFT" in needing
    assert "AAPL" not in needing


def test_stale_symbols_included(db_engine, monkeypatch):
    """Symbols with old freshness (>14 days) should be included."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    from datetime import datetime, timezone, timedelta
    stale_ts = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    with db_engine.begin() as conn:
        _seed_pro_user(conn, "pro1")
        _seed_holdings(conn, "pro1", ["AAPL"])
        # Mark AAPL as analyzed 30 days ago (stale)
        conn.execute(text(
            "INSERT INTO data_freshness (symbol, source, region, last_refreshed) "
            "VALUES ('AAPL', 'lead_analyst', 'us', :ts)"
        ), {"ts": stale_ts})

    from app.engines.analysis_eligibility import get_symbols_needing_analysis
    needing = get_symbols_needing_analysis(region="us")
    assert "AAPL" in needing


def test_needing_analysis_returns_sorted(db_engine, monkeypatch):
    """Results should be sorted for deterministic ordering."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.symbol_priority.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_pro_user(conn, "pro1")
        _seed_holdings(conn, "pro1", ["ZZZY", "AAAA", "MMMM"])

    from app.engines.analysis_eligibility import get_symbols_needing_analysis
    needing = get_symbols_needing_analysis(region="us")
    assert needing == sorted(needing)


# ---------------------------------------------------------------------------
# Freshness source registration
# ---------------------------------------------------------------------------

def test_lead_analyst_freshness_source_registered():
    """lead_analyst should be in FRESHNESS_HOURS."""
    from app.engines.symbol_priority import FRESHNESS_HOURS
    assert "lead_analyst" in FRESHNESS_HOURS
    assert FRESHNESS_HOURS["lead_analyst"] == 336  # 14 days


# ---------------------------------------------------------------------------
# Plan tier edge cases
# ---------------------------------------------------------------------------

def test_investor_tier_treated_as_pro(db_engine, monkeypatch):
    """Legacy 'investor' tier should be treated same as 'pro' for eligibility."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('inv1', 'investor', 'active')"
        ))
        _seed_holdings(conn, "inv1", ["RARE_INV"])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = get_analysis_eligible_symbols(region="us")
    assert "RARE_INV" in eligible


def test_inactive_pro_not_eligible(db_engine, monkeypatch):
    """Pro user with cancelled subscription should NOT have holdings eligible."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) "
            "VALUES ('cancelled1', 'pro', 'cancelled')"
        ))
        _seed_holdings(conn, "cancelled1", ["CANCEL_SYM"])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = get_analysis_eligible_symbols(region="us")
    assert "CANCEL_SYM" not in eligible

# services/api/tests/test_covered_universe.py
"""Phase 7.16a — tests for get_covered_universe() canonical helper."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines import covered_universe as cu


def _create_tables(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS portfolio_positions (
          account_id TEXT, symbol TEXT NOT NULL, user_id TEXT,
          qty REAL, PRIMARY KEY (account_id, symbol)
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS user_subscriptions (
          user_id TEXT PRIMARY KEY, plan_tier TEXT, status TEXT
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS universe_scores (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          symbol TEXT NOT NULL, region TEXT DEFAULT 'us',
          run_ts TEXT, score_composite REAL
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS coverage_universe (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          user_id TEXT, symbol TEXT NOT NULL, region TEXT DEFAULT 'us',
          tier TEXT, expires_at TEXT, removed_at TEXT
        )
    """))


@pytest.fixture
def eng(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        _create_tables(conn)
    monkeypatch.setattr(cu, "get_engine", lambda: engine)
    return engine


def _seed_pro_holding(conn, user_id: str, symbol: str) -> None:
    conn.execute(text("""
        INSERT INTO portfolio_positions (account_id, symbol, user_id, qty)
        VALUES (:acc, :s, :uid, 10)
    """), {"acc": f"{user_id}-{symbol}", "s": symbol, "uid": user_id})


def _seed_subscription(conn, user_id: str, tier: str = "pro", status: str = "active") -> None:
    conn.execute(text("""
        INSERT OR REPLACE INTO user_subscriptions (user_id, plan_tier, status)
        VALUES (:uid, :tier, :st)
    """), {"uid": user_id, "tier": tier, "st": status})


def _seed_universe_score(conn, symbol: str, run_ts: str, score: float) -> None:
    conn.execute(text("""
        INSERT INTO universe_scores (symbol, region, run_ts, score_composite)
        VALUES (:s, 'us', :ts, :sc)
    """), {"s": symbol, "ts": run_ts, "sc": score})


def _seed_recently_researched(conn, symbol: str, days_until_expiry: int = 7) -> None:
    exp = (datetime.now(timezone.utc) + timedelta(days=days_until_expiry)).isoformat()
    conn.execute(text("""
        INSERT INTO coverage_universe (symbol, region, tier, expires_at, removed_at)
        VALUES (:s, 'us', 'recently_researched', :exp, NULL)
    """), {"s": symbol, "exp": exp})


class TestHeld:
    def test_empty_returns_empty_held(self, eng):
        r = cu.get_covered_universe()
        assert r["held"] == []
        assert r["n_held"] == 0

    def test_pro_active_counts(self, eng):
        with eng.begin() as conn:
            _seed_subscription(conn, "u1", "pro", "active")
            _seed_pro_holding(conn, "u1", "AAPL")
            _seed_pro_holding(conn, "u1", "MSFT")
        r = cu.get_covered_universe()
        assert sorted(r["held"]) == ["AAPL", "MSFT"]

    def test_free_tier_excluded(self, eng):
        with eng.begin() as conn:
            _seed_subscription(conn, "u1", "free", "active")
            _seed_pro_holding(conn, "u1", "AAPL")
        r = cu.get_covered_universe()
        assert r["held"] == []

    def test_inactive_pro_excluded(self, eng):
        with eng.begin() as conn:
            _seed_subscription(conn, "u1", "pro", "canceled")
            _seed_pro_holding(conn, "u1", "AAPL")
        r = cu.get_covered_universe()
        assert r["held"] == []

    def test_trialing_pro_included(self, eng):
        with eng.begin() as conn:
            _seed_subscription(conn, "u1", "pro", "trialing")
            _seed_pro_holding(conn, "u1", "AAPL")
        r = cu.get_covered_universe()
        assert r["held"] == ["AAPL"]

    def test_dedup_across_users(self, eng):
        with eng.begin() as conn:
            _seed_subscription(conn, "u1", "pro", "active")
            _seed_subscription(conn, "u2", "pro", "active")
            _seed_pro_holding(conn, "u1", "AAPL")
            _seed_pro_holding(conn, "u2", "AAPL")
        r = cu.get_covered_universe()
        assert r["held"] == ["AAPL"]
        assert r["n_held"] == 1

    def test_held_is_unbounded(self, eng):
        """Critical: held count is NOT capped by any top_n."""
        with eng.begin() as conn:
            _seed_subscription(conn, "u1", "pro", "active")
            for i in range(500):
                _seed_pro_holding(conn, "u1", f"S{i:04d}")
        r = cu.get_covered_universe(opportunities_top_n=10)
        assert r["n_held"] == 500


class TestOpportunities:
    def test_latest_run_only(self, eng):
        with eng.begin() as conn:
            # Older run
            _seed_universe_score(conn, "OLD", "2026-01-01T00:00:00+00:00", 99.0)
            # Latest run — only these should appear
            _seed_universe_score(conn, "AAPL", "2026-04-20T00:00:00+00:00", 90.0)
            _seed_universe_score(conn, "MSFT", "2026-04-20T00:00:00+00:00", 85.0)
        r = cu.get_covered_universe()
        assert r["opportunities"] == ["AAPL", "MSFT"]
        assert r["run_ts"] == "2026-04-20T00:00:00+00:00"

    def test_ordered_by_score_desc(self, eng):
        with eng.begin() as conn:
            ts = "2026-04-20T00:00:00+00:00"
            _seed_universe_score(conn, "LOW", ts, 10.0)
            _seed_universe_score(conn, "HIGH", ts, 90.0)
            _seed_universe_score(conn, "MID", ts, 50.0)
        r = cu.get_covered_universe()
        assert r["opportunities"] == ["HIGH", "MID", "LOW"]

    def test_respects_top_n(self, eng):
        with eng.begin() as conn:
            ts = "2026-04-20T00:00:00+00:00"
            for i in range(10):
                _seed_universe_score(conn, f"S{i:02d}", ts, 100 - i)
        r = cu.get_covered_universe(opportunities_top_n=3)
        assert len(r["opportunities"]) == 3
        assert r["opportunities"][0] == "S00"  # highest score first


class TestRecentlyResearched:
    def test_expired_rows_excluded(self, eng):
        with eng.begin() as conn:
            _seed_recently_researched(conn, "FRESH", days_until_expiry=5)
            _seed_recently_researched(conn, "EXPIRED", days_until_expiry=-1)
        r = cu.get_covered_universe()
        assert r["recently_researched"] == ["FRESH"]

    def test_removed_rows_excluded(self, eng):
        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO coverage_universe (symbol, region, tier, expires_at, removed_at)
                VALUES ('RMV', 'us', 'recently_researched',
                        :exp, :rmv)
            """), {
                "exp": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat(),
                "rmv": datetime.now(timezone.utc).isoformat(),
            })
        r = cu.get_covered_universe()
        assert r["recently_researched"] == []


class TestUnion:
    def test_all_is_deduped_union(self, eng):
        with eng.begin() as conn:
            _seed_subscription(conn, "u1", "pro", "active")
            _seed_pro_holding(conn, "u1", "AAPL")
            _seed_universe_score(conn, "AAPL", "2026-04-20T00:00:00+00:00", 90.0)
            _seed_universe_score(conn, "TSLA", "2026-04-20T00:00:00+00:00", 85.0)
            _seed_recently_researched(conn, "NVDA", days_until_expiry=5)
        r = cu.get_covered_universe()
        assert r["all"] == ["AAPL", "NVDA", "TSLA"]
        assert r["n_held"] == 1
        assert r["n_opportunities"] == 2
        assert r["n_recently_researched"] == 1
        assert r["n_overlap_held_opps"] == 1  # AAPL

    def test_empty_universe_returns_empty(self, eng):
        r = cu.get_covered_universe()
        assert r["all"] == []
        assert r["n_held"] == 0
        assert r["n_opportunities"] == 0
        assert r["n_recently_researched"] == 0


class TestAnalysisEligibilityWrapper:
    def test_wrapper_returns_flat_all_list(self, eng, monkeypatch):
        """get_analysis_eligible_symbols is now a wrapper; returns .all."""
        from app.engines import analysis_eligibility
        # Wrapper uses its own top_n (50) — seed accordingly
        with eng.begin() as conn:
            _seed_subscription(conn, "u1", "pro", "active")
            _seed_pro_holding(conn, "u1", "AAPL")
            _seed_universe_score(conn, "TSLA", "2026-04-20T00:00:00+00:00", 90.0)
        monkeypatch.setattr(cu, "get_engine", lambda: eng)
        result = analysis_eligibility.get_analysis_eligible_symbols()
        assert result == ["AAPL", "TSLA"]

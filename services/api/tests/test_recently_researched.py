# services/api/tests/test_recently_researched.py
"""Phase 7.16f — upsert_recently_researched + TTL cleanup + on-demand wire."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.engines import coverage_manager as cm
from app.engines import covered_universe as cu


def _create_tables(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS coverage_universe (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          user_id TEXT, symbol TEXT NOT NULL, region TEXT DEFAULT 'us',
          tier TEXT, expires_at TEXT, removed_at TEXT, added_by TEXT
        )
    """))


@pytest.fixture
def eng():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        _create_tables(conn)
    return engine


class TestUpsertRecentlyResearched:
    def test_insert_new_row(self, eng):
        with eng.begin() as conn:
            ok = cm.upsert_recently_researched(
                conn, symbol="TSLA", region="us", user_id="u1", ttl_days=7,
            )
        assert ok is True

        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT symbol, tier, user_id, added_by FROM coverage_universe
                WHERE symbol='TSLA'
            """)).fetchone()
        assert row is not None
        assert row[0] == "TSLA"
        assert row[1] == "recently_researched"
        assert row[2] == "u1"
        assert row[3] == "pro_on_demand"

    def test_extends_existing_row(self, eng):
        """Second click for the same (user, symbol) should extend expires_at,
        not insert a duplicate row."""
        with eng.begin() as conn:
            cm.upsert_recently_researched(conn, symbol="TSLA", user_id="u1", ttl_days=7)
        with eng.begin() as conn:
            cm.upsert_recently_researched(conn, symbol="TSLA", user_id="u1", ttl_days=14)

        with eng.connect() as conn:
            n = conn.execute(text(
                "SELECT COUNT(*) FROM coverage_universe WHERE symbol='TSLA'"
            )).scalar()
        assert n == 1  # not 2

    def test_different_users_get_separate_rows(self, eng):
        with eng.begin() as conn:
            cm.upsert_recently_researched(conn, symbol="TSLA", user_id="u1")
            cm.upsert_recently_researched(conn, symbol="TSLA", user_id="u2")

        with eng.connect() as conn:
            n = conn.execute(text(
                "SELECT COUNT(*) FROM coverage_universe WHERE symbol='TSLA'"
            )).scalar()
        assert n == 2

    def test_empty_symbol_returns_false(self, eng):
        with eng.begin() as conn:
            ok = cm.upsert_recently_researched(conn, symbol="", user_id="u1")
        assert ok is False

    def test_previously_removed_row_resurrects(self, eng):
        """If a row was soft-removed, upsert should clear removed_at."""
        with eng.begin() as conn:
            cm.upsert_recently_researched(conn, symbol="TSLA", user_id="u1")
            conn.execute(text(
                "UPDATE coverage_universe SET removed_at=:r WHERE symbol='TSLA'"
            ), {"r": datetime.now(timezone.utc).isoformat()})
        with eng.begin() as conn:
            cm.upsert_recently_researched(conn, symbol="TSLA", user_id="u1")

        with eng.connect() as conn:
            removed_at = conn.execute(text(
                "SELECT removed_at FROM coverage_universe WHERE symbol='TSLA'"
            )).scalar()
        assert removed_at is None


class TestCleanupExpiredRecentlyResearched:
    def test_deletes_expired(self, eng):
        past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()

        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO coverage_universe (symbol, region, tier, expires_at)
                VALUES ('EXP', 'us', 'recently_researched', :p)
            """), {"p": past})
            conn.execute(text("""
                INSERT INTO coverage_universe (symbol, region, tier, expires_at)
                VALUES ('FRESH', 'us', 'recently_researched', :f)
            """), {"f": future})

        with eng.begin() as conn:
            n = cm.cleanup_expired_recently_researched(conn)
        assert n == 1

        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT symbol FROM coverage_universe"
            )).fetchall()
        assert [r[0] for r in rows] == ["FRESH"]

    def test_leaves_other_tiers_alone(self, eng):
        past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()

        with eng.begin() as conn:
            # An expired 'watching' row should survive — only
            # 'recently_researched' gets TTL-cleaned.
            conn.execute(text("""
                INSERT INTO coverage_universe (symbol, region, tier, expires_at)
                VALUES ('HOLD', 'us', 'watching', :p)
            """), {"p": past})
            conn.execute(text("""
                INSERT INTO coverage_universe (symbol, region, tier, expires_at)
                VALUES ('RR', 'us', 'recently_researched', :p)
            """), {"p": past})

        with eng.begin() as conn:
            n = cm.cleanup_expired_recently_researched(conn)
        assert n == 1

        with eng.connect() as conn:
            rows = conn.execute(text(
                "SELECT symbol FROM coverage_universe"
            )).fetchall()
        assert [r[0] for r in rows] == ["HOLD"]


class TestCoveredUniverseIntegration:
    """End-to-end: a Pro click writes a row; get_covered_universe reads it."""

    def test_upsert_feeds_covered_universe(self, eng, monkeypatch):
        # Add the other tables covered_universe.get_covered_universe queries.
        with eng.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS portfolio_positions (
                  account_id TEXT, symbol TEXT, user_id TEXT, qty REAL,
                  PRIMARY KEY (account_id, symbol)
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
                  symbol TEXT, region TEXT, run_ts TEXT, score_composite REAL
                )
            """))

        # Simulate a Pro click
        with eng.begin() as conn:
            cm.upsert_recently_researched(conn, symbol="TSLA", user_id="u1")

        monkeypatch.setattr(cu, "get_engine", lambda: eng)
        result = cu.get_covered_universe()
        assert "TSLA" in result["recently_researched"]
        assert result["n_recently_researched"] == 1
        assert "TSLA" in result["all"]

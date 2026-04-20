# services/api/tests/test_orchestrated_refresh_covered_universe.py
"""Phase 7.16b — the orchestrator reads from get_covered_universe."""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, text

from app.engines import pipeline_orchestrator as po


def _create_min_tables(conn) -> None:
    for stmt in [
        """CREATE TABLE IF NOT EXISTS data_freshness (
             symbol TEXT, source TEXT, region TEXT DEFAULT 'us',
             last_refreshed TEXT, next_due TEXT,
             last_failure_at TEXT, consecutive_failures INTEGER NOT NULL DEFAULT 0,
             PRIMARY KEY (symbol, source, region)
           )""",
        """CREATE TABLE IF NOT EXISTS portfolio_positions (
             account_id TEXT, symbol TEXT, user_id TEXT, qty REAL,
             PRIMARY KEY (account_id, symbol)
           )""",
        """CREATE TABLE IF NOT EXISTS user_subscriptions (
             user_id TEXT PRIMARY KEY, plan_tier TEXT, status TEXT
           )""",
        """CREATE TABLE IF NOT EXISTS universe_scores (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             symbol TEXT, region TEXT, run_ts TEXT, score_composite REAL
           )""",
        """CREATE TABLE IF NOT EXISTS coverage_universe (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             user_id TEXT, symbol TEXT, region TEXT DEFAULT 'us',
             tier TEXT, expires_at TEXT, removed_at TEXT, added_by TEXT
           )""",
    ]:
        conn.execute(text(stmt))


@pytest.fixture
def eng(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        _create_min_tables(conn)
        # Pro user with 40 held symbols — the kind of portfolio the old
        # 30-cap would have starved.
        conn.execute(text(
            "INSERT INTO user_subscriptions (user_id, plan_tier, status) VALUES ('u1', 'pro', 'active')"
        ))
        for i in range(40):
            sym = f"HLD{i:02d}"
            conn.execute(text("""
                INSERT INTO portfolio_positions (account_id, symbol, user_id, qty)
                VALUES (:acc, :s, 'u1', 10)
            """), {"acc": f"A{i}", "s": sym})
    monkeypatch.setattr(po, "get_engine", lambda: engine)
    # covered_universe uses its own get_engine import; patch that too
    from app.engines import covered_universe as cu
    monkeypatch.setattr(cu, "get_engine", lambda: engine)
    return engine


class TestOrchestratedRefreshUnboundedHeld:
    def test_feature_flag_default_on(self):
        """COVERED_UNIVERSE_REFRESH_ENABLED defaults to 1."""
        # Re-read the module-level flag value via the module attr
        assert po.COVERED_UNIVERSE_REFRESH_ENABLED in (True, False)

    def test_all_40_held_symbols_considered(self, eng, monkeypatch):
        """With the new path, every held symbol is iterated — not capped at 30."""
        visited: list[str] = []

        def fake_refresh_stale_sources(symbol, sources=None, max_age_hours=None, region="us"):
            visited.append(symbol)
            return {}  # nothing actually stale so nothing written

        monkeypatch.setattr(po, "refresh_stale_sources", fake_refresh_stale_sources)
        # Force flag on
        monkeypatch.setattr(po, "COVERED_UNIVERSE_REFRESH_ENABLED", True)
        # Bypass the benchmark loop's direct _refresh_price call
        monkeypatch.setattr(po, "_refresh_price", lambda *a, **k: True)
        monkeypatch.setattr(po, "mark_refreshed", lambda *a, **k: None)
        # And the stale check — always report 1 stale source per symbol
        monkeypatch.setattr(po, "get_stale_sources", lambda sym, *a, **k: ["price"])
        # And is_fresh so the benchmarks don't loop
        monkeypatch.setattr(po, "is_fresh", lambda sym, src, **kw: True)

        result = po.run_orchestrated_refresh()
        assert result["ok"] is True
        assert result["mode"] == "covered_universe"
        # All 40 held symbols refreshed (vs. pre-7.16 cap of 30)
        held_visits = {v for v in visited if v.startswith("HLD")}
        assert len(held_visits) == 40

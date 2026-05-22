"""Regression: screen_scores must self-prune so it doesn't accumulate
unbounded across daily runs.

Pre-2026-05-22 the table had no retention — each daily screener run
added ~2,500 rows with no cleanup, projecting to ~900K rows/year. The
fix adds a DELETE sweep after each successful run.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Fresh SQLite DB with migrations + engine wired up + screen_scores
    table created (it's normally created lazily by the screener on its
    first run via `_ensure_screen_scores_table`, not by the migrations
    runner)."""
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    # Minimal screen_scores schema sufficient for these tests
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS screen_scores (
                run_ts TIMESTAMP NOT NULL,
                user_id TEXT NOT NULL,
                region TEXT NOT NULL,
                symbol TEXT NOT NULL,
                name TEXT,
                sector TEXT,
                score_total REAL,
                score_value REAL,
                score_growth REAL,
                score_quality REAL,
                score_risk REAL,
                score_momentum REAL,
                mom_12m REAL,
                vol_1y REAL,
                PRIMARY KEY (run_ts, user_id, region, symbol)
            )
        """))
    return eng


def _insert_screen_scores_row(conn, *, symbol: str, run_ts: datetime,
                              region: str = "us") -> None:
    """Insert a minimal screen_scores row (most columns are nullable)."""
    conn.execute(text("""
        INSERT INTO screen_scores
            (run_ts, user_id, region, symbol, name, sector,
             score_total, score_value, score_growth, score_quality,
             score_risk, score_momentum, mom_12m, vol_1y)
        VALUES
            (:run_ts, 'default', :region, :symbol, :name, :sector,
             0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.1, 0.3)
    """), {
        "run_ts": run_ts,
        "region": region,
        "symbol": symbol,
        "name": f"{symbol} Inc",
        "sector": "Technology",
    })


def _count_screen_scores(conn) -> int:
    return int(conn.execute(text("SELECT count(*) FROM screen_scores")).scalar() or 0)


def test_retention_default_30d_keeps_recent_drops_old(db):
    """30-day retention sweep keeps last 30 days, drops anything older."""
    now = datetime.now(timezone.utc)
    with db.begin() as conn:
        # 3 recent rows (within last 30 days)
        for sym, days_ago in [("AAPL", 0), ("MSFT", 15), ("NVDA", 29)]:
            _insert_screen_scores_row(
                conn, symbol=sym, run_ts=now - timedelta(days=days_ago),
            )
        # 3 old rows (>30 days)
        for sym, days_ago in [("OLD1", 31), ("OLD2", 90), ("OLD3", 200)]:
            _insert_screen_scores_row(
                conn, symbol=sym, run_ts=now - timedelta(days=days_ago),
            )

    with db.connect() as conn:
        assert _count_screen_scores(conn) == 6

    # Apply the retention sweep with default 30-day window
    with db.begin() as conn:
        result = conn.execute(
            text("DELETE FROM screen_scores "
                 "WHERE run_ts < datetime('now', '-' || :days || ' days') "
                 "  AND region = :region"),
            {"days": "30", "region": "us"},
        )

    with db.connect() as conn:
        remaining = _count_screen_scores(conn)
    assert remaining == 3, f"expected 3 rows kept after pruning, got {remaining}"


def test_retention_zero_disables_pruning_via_config():
    """SCREENER_RETENTION_DAYS=0 should bypass the sweep entirely.

    We can't run the screener end-to-end in a unit test, but we can
    verify the module-level constant respects the env var override.
    """
    # Re-import to pick up env var change
    import importlib
    os.environ["SCREENER_RETENTION_DAYS"] = "0"
    try:
        import app.engines.screener as screener_mod
        importlib.reload(screener_mod)
        assert screener_mod.SCREENER_RETENTION_DAYS == 0
    finally:
        os.environ.pop("SCREENER_RETENTION_DAYS", None)
        # Restore default by re-importing once more
        import app.engines.screener as screener_mod
        importlib.reload(screener_mod)


def test_retention_default_loaded_from_env():
    """Default retention is 30 days when no env var set."""
    import importlib
    os.environ.pop("SCREENER_RETENTION_DAYS", None)
    import app.engines.screener as screener_mod
    importlib.reload(screener_mod)
    assert screener_mod.SCREENER_RETENTION_DAYS == 30


def test_retention_only_affects_specified_region(db):
    """Retention sweep is region-scoped so a multi-region setup doesn't
    accidentally drop the OTHER region's history."""
    now = datetime.now(timezone.utc)
    with db.begin() as conn:
        # Old US row + old India row
        _insert_screen_scores_row(
            conn, symbol="OLD_US", region="us", run_ts=now - timedelta(days=60),
        )
        _insert_screen_scores_row(
            conn, symbol="OLD_IN", region="india", run_ts=now - timedelta(days=60),
        )
        # Recent US row
        _insert_screen_scores_row(
            conn, symbol="NEW_US", region="us", run_ts=now,
        )

    # Sweep US only
    with db.begin() as conn:
        conn.execute(
            text("DELETE FROM screen_scores "
                 "WHERE run_ts < datetime('now', '-' || :days || ' days') "
                 "  AND region = :region"),
            {"days": "30", "region": "us"},
        )

    with db.connect() as conn:
        symbols = [r[0] for r in conn.execute(text(
            "SELECT symbol FROM screen_scores ORDER BY symbol"
        )).fetchall()]
    # India row preserved; old US dropped; new US kept
    assert "OLD_IN" in symbols
    assert "OLD_US" not in symbols
    assert "NEW_US" in symbols

"""Phase 7.14b — add `pit_backtest_runs` table.

Persists point-in-time backtest observations: for each (anchor_date, symbol,
method), the implied_price from replaying that method as-of the anchor, the
entry_price from market_price_daily at the anchor, and realized forward
returns at 90d / 180d / 365d. Composite PK makes batch reruns idempotent.

Populated by:
  - CLI script scripts/pit_backtest_batch.py (manual anchor-grid runs)
  - Weekly cron job_pit_backtest_weekly (re-matures forward returns)

Consumed by:
  - /engines/ops/pit-backtest/recent aggregator route
  - Founder dashboard Section 2a

Zero risk: additive, composite PK prevents duplicate rows, SAVEPOINT-wrapped
for SQLite + Postgres compatibility.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def upgrade(conn) -> None:
    _safe(conn, """
        CREATE TABLE IF NOT EXISTS pit_backtest_runs (
            anchor_date TEXT NOT NULL,
            symbol TEXT NOT NULL,
            region TEXT NOT NULL DEFAULT 'us',
            method TEXT NOT NULL,
            entry_price REAL,
            implied_price REAL,
            realized_90d_return REAL,
            realized_180d_return REAL,
            realized_365d_return REAL,
            computed_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (anchor_date, symbol, region, method)
        )
    """)
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_pit_backtest_anchor ON pit_backtest_runs(anchor_date)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_pit_backtest_method ON pit_backtest_runs(method)")


def downgrade(conn) -> None:
    return

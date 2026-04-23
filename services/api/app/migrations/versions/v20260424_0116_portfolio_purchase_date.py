"""
Migration 0116: Add `purchase_date` to portfolio_positions.

Phase 7.33 — every ingestion path (CSV upload, manual add, broker
sync) historically dropped the purchase date on the floor. Without a
date, `splits_engine.adjust_price_for_splits` can't tell whether a
stored `avg_cost` is pre- or post-split — so it refuses to adjust
(the safe choice: better to show a fake loss than turn a real loss
into a fake gain). Track D in the plan provides a UX for users to
backfill this retroactively.

Column is nullable; legacy rows stay null and the enrichment falls
back to the raw `avg_cost` for those positions until a user confirms
a date via the pre-split adjust UX.

Idempotent: column add is wrapped in try/except so re-running the
migration on a DB that already has the column is a no-op.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    date_type = "TEXT" if is_sqlite else "DATE"
    _safe(conn, f"ALTER TABLE portfolio_positions ADD COLUMN purchase_date {date_type}")


def downgrade(conn) -> None:
    # Postgres: ALTER TABLE portfolio_positions DROP COLUMN purchase_date;
    # SQLite (pre-3.35): no native DROP COLUMN — skip.
    _safe(conn, "ALTER TABLE portfolio_positions DROP COLUMN purchase_date")

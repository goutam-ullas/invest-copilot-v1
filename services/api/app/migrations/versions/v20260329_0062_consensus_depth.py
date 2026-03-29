# app/migrations/versions/v20260329_0062_consensus_depth.py
"""Add rating_snapshots table for tracking analyst rating changes over time."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS rating_snapshots (
          id            INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol        TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          snapshot_date TEXT NOT NULL,
          buy_count     INTEGER,
          hold_count    INTEGER,
          sell_count    INTEGER,
          strong_buy    INTEGER,
          strong_sell   INTEGER,
          source        TEXT DEFAULT 'finnhub',
          fetched_at    {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_rating_snap_sym_date "
            "ON rating_snapshots(symbol, snapshot_date)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_rating_snap_sym "
            "ON rating_snapshots(symbol, snapshot_date)"
        ))
    else:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_rating_snap_sym_date "
            "ON rating_snapshots(symbol, snapshot_date)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_rating_snap_sym "
            "ON rating_snapshots(symbol, snapshot_date DESC)"
        ))

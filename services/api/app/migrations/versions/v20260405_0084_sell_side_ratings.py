"""Create sell_side_ratings table for persisting analyst recommendation counts."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS sell_side_ratings (
          id              INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol          TEXT NOT NULL,
          region          TEXT NOT NULL DEFAULT 'us',
          buy_count       INTEGER,
          hold_count      INTEGER,
          sell_count       INTEGER,
          strong_buy_count INTEGER,
          strong_sell_count INTEGER,
          consensus_rating REAL,
          target_mean      REAL,
          target_low       REAL,
          target_high      REAL,
          source           TEXT DEFAULT 'finnhub',
          run_ts           {ts_type},
          fetched_at       {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sell_side_ratings_sym "
            "ON sell_side_ratings(symbol, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sell_side_ratings_sym "
            "ON sell_side_ratings(symbol, region, run_ts DESC)"
        ))

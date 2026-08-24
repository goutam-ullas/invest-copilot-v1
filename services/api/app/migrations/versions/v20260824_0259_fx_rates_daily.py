"""Daily FX history.

The existing `fx_rates` table holds one spot rate per pair. That is enough to
value a foreign holding today and useless for taxing one, because a gain in
your tax currency is the disposal-date value minus the *acquisition-date*
cost — two different rates, often years apart. Converting both ends at today's
rate produces a number that looks converted and is wrong, which is worse than
declining to convert at all.

So: rates by day, and a disposal that cannot find its acquisition-date rate is
named rather than guessed.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fx_rates_daily (
          pair       TEXT NOT NULL,
          as_of      DATE NOT NULL,
          rate       DOUBLE PRECISION NOT NULL,
          source     TEXT,
          created_at {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (pair, as_of)
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_fx_rates_daily_pair_date "
        "ON fx_rates_daily(pair, as_of)"
    ))

"""The three records Consulted Decisions needs.

`portfolio_position_snapshot` — a dated row per holding per sync. We store
current positions only, so a trade is invisible to us: the user sells half a
position and nothing in the database ever knew. Diffing consecutive snapshots
makes the sharpest reliance signal we have — did they check with us before they
acted — observable at zero cost to the user.

`user_occasion` — a decision moment on a held name. Written when something
material happens, resolved when the user does something about it. Occasions are
the unit the metric counts, so they carry the exposure at the time they were
surfaced rather than at read time: a position sold after the fact should not
retroactively shrink the moment it caused.

`consulted_decisions_daily` — the nightly rollup. Kept as its own row per user
per day so the series survives changes to how it is computed, and so a bad
definition can be re-derived rather than silently rewritten.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    js = "TEXT" if is_sqlite else "JSONB"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS portfolio_position_snapshot (
          id            INTEGER PRIMARY KEY {pk},
          user_id       TEXT NOT NULL,
          symbol        TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          snapshot_date TEXT NOT NULL,
          qty           REAL,
          mkt_value     REAL,
          portfolio_value REAL,
          created_at    {ts} DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_pos_snapshot "
        "ON portfolio_position_snapshot(user_id, symbol, region, snapshot_date)"))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS user_occasion (
          id            INTEGER PRIMARY KEY {pk},
          user_id       TEXT NOT NULL,
          symbol        TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          kind          TEXT NOT NULL,
          dedupe_key    TEXT NOT NULL,
          headline      TEXT,
          detail_json   {js},
          exposure_pct  REAL,
          materiality   REAL,
          surfaced_at   {ts} DEFAULT {now},
          opened_at     {ts},
          resolved_at   {ts},
          resolved_how  TEXT
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_user_occasion_dedupe "
        "ON user_occasion(user_id, symbol, region, dedupe_key)"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_user_occasion_open "
        "ON user_occasion(user_id, resolved_at)"))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS consulted_decisions_daily (
          id                INTEGER PRIMARY KEY {pk},
          user_id           TEXT NOT NULL,
          snapshot_date     TEXT NOT NULL,
          moments           INTEGER DEFAULT 0,
          consulted         INTEGER DEFAULT 0,
          dollars_total     REAL DEFAULT 0,
          dollars_consulted REAL DEFAULT 0,
          score             REAL,
          detail_json       {js},
          created_at        {ts} DEFAULT {now}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_consulted_daily "
        "ON consulted_decisions_daily(user_id, snapshot_date)"))

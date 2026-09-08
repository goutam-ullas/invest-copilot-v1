# app/migrations/versions/v20260908_0279_watch_series.py
"""Watch series and driver watches (non-filing inputs, tiers 2 and 3): a named
series with a source and dated prints, and a watch on a driver made of
conditions over series and over cross-entity claims. A series never becomes
a driver; it becomes a condition."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = f"INTEGER PRIMARY KEY {'AUTOINCREMENT' if is_sqlite else 'GENERATED ALWAYS AS IDENTITY'}"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS watch_series (
          series_id   TEXT PRIMARY KEY,
          label       TEXT NOT NULL,
          tier        INTEGER NOT NULL,
          source_name TEXT NOT NULL,
          source_url  TEXT,
          unit        TEXT,
          cadence     TEXT,
          fetch_kind  TEXT,
          fetch_ref   TEXT,
          created_at  {ts_type} DEFAULT {now_expr}
        )"""))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS watch_series_prints (
          id         {pk},
          series_id  TEXT NOT NULL,
          period     TEXT NOT NULL,
          value      REAL NOT NULL,
          source_ref TEXT,
          recorded_by TEXT,
          fetched_at {ts_type} DEFAULT {now_expr},
          UNIQUE (series_id, period)
        )"""))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_watches (
          id              {pk},
          symbol          TEXT NOT NULL,
          region          TEXT NOT NULL DEFAULT 'us',
          driver_id       TEXT NOT NULL,
          label           TEXT NOT NULL,
          conditions_json {json_type} NOT NULL,
          created_by      TEXT,
          created_at      {ts_type} DEFAULT {now_expr},
          UNIQUE (symbol, region, driver_id, label)
        )"""))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_wsp_series ON watch_series_prints(series_id, period)"))

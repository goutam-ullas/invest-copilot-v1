# app/migrations/versions/v20260911_0282_driver_read_ledger.py
"""The read ledger: one row per read date and driver, appended on every
consult and never edited. What the price needed, the trend, the last print,
the spot, and a digest over those; the next print scores it later in its
own columns. Replaces the verdict ledger on /ledger (the product shows no
verdict, so a verdict record was the record of something else)."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = f"INTEGER PRIMARY KEY {'AUTOINCREMENT' if is_sqlite else 'GENERATED ALWAYS AS IDENTITY'}"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_read_ledger (
          id                 {pk},
          symbol             TEXT NOT NULL,
          region             TEXT NOT NULL DEFAULT 'us',
          read_at            TEXT NOT NULL,
          structure_version  INTEGER,
          driver_id          TEXT NOT NULL,
          driver_label       TEXT,
          unit               TEXT,
          kind               TEXT,
          price_needs        REAL NOT NULL,
          trend              REAL,
          last_print         REAL,
          last_print_period  TEXT,
          spot               REAL,
          digest             TEXT NOT NULL,
          next_print         REAL,
          next_print_period  TEXT,
          next_print_source  TEXT,
          outcome            TEXT,
          scored_at          {ts_type},
          created_at         {ts_type} DEFAULT {now_expr},
          UNIQUE (symbol, region, read_at, driver_id)
        )"""))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_drl_pending ON driver_read_ledger(symbol, region, outcome)"))

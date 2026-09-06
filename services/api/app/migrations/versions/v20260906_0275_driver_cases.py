"""Seam C v2: the case on driver deltas (driver-model plan, Phase 6).

One row per (symbol, case_id). The case_id digests what the prose is about:
the structure version, each driver's price-implied and trend values rounded
to the point, the common growth delta, and the evidence leans. A tick that
does not move those does not expire the case; a structure change or a moved
price-implied value does. Stored whole: one model utterance.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    js = "TEXT" if is_sqlite else "JSONB"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_cases (
          id                 {pk},
          symbol             TEXT NOT NULL,
          region             TEXT NOT NULL DEFAULT 'us',
          case_id            TEXT NOT NULL,
          structure_version  INTEGER NOT NULL,
          payload            {js} NOT NULL,
          model              TEXT,
          guard_log          {js},
          created_at         {ts} DEFAULT {now}
        )
    """))
    _safe(conn, "CREATE UNIQUE INDEX IF NOT EXISTS ux_driver_cases_key ON driver_cases(symbol, region, case_id)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_driver_cases_sym ON driver_cases(symbol, region, created_at)")

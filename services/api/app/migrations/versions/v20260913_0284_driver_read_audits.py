# app/migrations/versions/v20260913_0284_driver_read_audits.py
"""The read audit: deterministic checks per consult, one row per structure version per day."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_read_audits (
          symbol             TEXT NOT NULL,
          region             TEXT NOT NULL DEFAULT 'us',
          structure_version  INTEGER NOT NULL,
          audit_day          TEXT NOT NULL,
          n_high             INTEGER DEFAULT 0,
          n_medium           INTEGER DEFAULT 0,
          flags_json         {json_type},
          checks_json        {json_type},
          audited_at         {ts_type},
          created_at         {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (symbol, region, structure_version, audit_day)
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_driver_read_audits_at ON driver_read_audits(region, audited_at)"))

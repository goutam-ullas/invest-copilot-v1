# app/migrations/versions/v20260913_0286_driver_fade_priors.py
"""The growth fade as a base rate: one fitted half-life per starting-rate bin."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_fade_priors (
          bin_lo        REAL NOT NULL,
          bin_hi        REAL NOT NULL,
          bin_name      TEXT,
          n             INTEGER,
          half_life     REAL,
          medians_json  {json_type},
          long_run      REAL,
          company_years INTEGER,
          names         INTEGER,
          universe      TEXT,
          fitted_at     {ts_type},
          created_at    {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (bin_lo, bin_hi)
        )
    """))

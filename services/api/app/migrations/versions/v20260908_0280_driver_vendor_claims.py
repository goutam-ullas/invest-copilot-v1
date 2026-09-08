# app/migrations/versions/v20260908_0280_driver_vendor_claims.py
"""Vendor claims (non-filing inputs, tier 4): a research-vendor or sell-side
statement a person records with its source, typed as a tier-C claim. Never a
series, never a condition, never a number in the arithmetic."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = f"INTEGER PRIMARY KEY {'AUTOINCREMENT' if is_sqlite else 'GENERATED ALWAYS AS IDENTITY'}"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_vendor_claims (
          id          {pk},
          symbol      TEXT NOT NULL,
          region      TEXT NOT NULL DEFAULT 'us',
          vendor      TEXT NOT NULL,
          kind        TEXT NOT NULL,
          title       TEXT NOT NULL,
          body        TEXT,
          source_url  TEXT NOT NULL,
          dated       TEXT,
          recorded_by TEXT,
          created_at  {ts_type} DEFAULT {now_expr}
        )"""))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_dvc_sym ON driver_vendor_claims(symbol, region, dated)"))

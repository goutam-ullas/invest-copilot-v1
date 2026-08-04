# app/migrations/versions/v20260805_0241_macro_country_tables.py
"""Multi-country macro data spine (Dalio-engine Phase 0).

Two tables:
- macro_country_series: multi-country observational panel (BIS credit/DSR/policy
  rates, US fiscal stack, TIC, COFER). Carries `published_at` — the PIT knowledge
  date (observation date + documented publication lag) — because multi-country
  vintage archives do not exist; every consumer must filter published_at <= anchor.
- macro_reference_series: low-frequency reference/validation panels (JST
  Macrohistory, Laeven-Valencia crises, GPR, EPU). Carries `license` because JST
  is CC BY-NC-SA: internal calibration only, never user-facing.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_country_series (
          id           {pk},
          region       TEXT NOT NULL,
          source       TEXT NOT NULL,
          series_id    TEXT NOT NULL,
          date         {ts_type} NOT NULL,
          value        REAL,
          published_at {ts_type},
          payload_json {json_type},
          source_ref   TEXT,
          created_at   {ts_type} DEFAULT {now_expr},
          updated_at   {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_country_series_scope "
        "ON macro_country_series(region, source, series_id, date)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_country_series_series "
        "ON macro_country_series(source, series_id, date)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_country_series_published "
        "ON macro_country_series(region, published_at)"
    ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_reference_series (
          id           {pk},
          dataset      TEXT NOT NULL,
          country      TEXT NOT NULL,
          series_id    TEXT NOT NULL,
          date         {ts_type} NOT NULL,
          value        REAL,
          payload_json {json_type},
          license      TEXT,
          created_at   {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_reference_series_scope "
        "ON macro_reference_series(dataset, country, series_id, date)"
    ))


def downgrade(conn) -> None:
    # Forward-only in production; kept for tooling symmetry.
    return None

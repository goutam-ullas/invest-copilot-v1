# app/migrations/versions/v20260615_0122_theme_cascade.py
"""
Migration 0122: Create `theme_cascade` and `theme_industry_impact` tables.

Phase 5 of the top-down stack — Sonnet-derived cross-sector themes
(AI capex, electrification, GLP-1, deglobalization, etc.) and the
graph that maps each theme to the industries it touches with hop
distance, direction, and magnitude.

Schema:
- theme_cascade: one row per theme per quarterly run. PK (as_of_date,
  theme_slug). Carries the theme's narrative + sources + LLM cost.
- theme_industry_impact: edge table. PK (as_of_date, theme_slug,
  industry, hop_distance). One theme can have many edges.

Idempotent: CREATE TABLE IF NOT EXISTS + CREATE INDEX IF NOT EXISTS.
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    num_type = "REAL" if is_sqlite else "DOUBLE PRECISION"
    int_type = "INTEGER"
    json_type = "TEXT" if is_sqlite else "JSONB"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS theme_cascade (
          as_of_date          TEXT NOT NULL,
          theme_slug          TEXT NOT NULL,
          theme_name          TEXT NOT NULL,
          theme_description   TEXT,
          maturity            TEXT,
          time_horizon_months {int_type},
          confidence          {num_type},
          sources_json        {json_type},
          sonnet_cost_usd     {num_type},
          sonnet_input_tokens {int_type},
          sonnet_output_tokens {int_type},
          ingested_at         {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (as_of_date, theme_slug)
        )
    """)

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS theme_industry_impact (
          as_of_date    TEXT NOT NULL,
          theme_slug    TEXT NOT NULL,
          industry      TEXT NOT NULL,
          hop_distance  {int_type} NOT NULL,
          direction     TEXT NOT NULL,
          magnitude     {num_type},
          rationale     TEXT,
          PRIMARY KEY (as_of_date, theme_slug, industry, hop_distance)
        )
    """)

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_theme_industry_industry "
        "ON theme_industry_impact(industry, as_of_date DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_theme_cascade_theme "
        "ON theme_cascade(theme_slug, as_of_date DESC)",
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS idx_theme_industry_industry")
    _safe(conn, "DROP INDEX IF EXISTS idx_theme_cascade_theme")
    _safe(conn, "DROP TABLE IF EXISTS theme_industry_impact")
    _safe(conn, "DROP TABLE IF EXISTS theme_cascade")

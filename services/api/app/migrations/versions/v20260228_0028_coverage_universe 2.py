# app/migrations/versions/v20260228_0026_coverage_universe.py
"""
Migration 0026: Create coverage_universe table.

Stores per-user curated coverage lists with three tiers:
  discovery       — on radar, shallow screener analysis
  watching        — partial analysis (consensus + forensic)
  active_coverage — full deep analysis (forward model, thesis, earnings, comps)
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text("SAVEPOINT _sp"))
        conn.execute(text(sql))
        conn.execute(text("RELEASE SAVEPOINT _sp"))
    except Exception:
        try:
            conn.execute(text("ROLLBACK TO SAVEPOINT _sp"))
        except Exception:
            pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS coverage_universe (
            id              INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
            user_id         TEXT NOT NULL,
            symbol          TEXT NOT NULL,
            region          TEXT NOT NULL DEFAULT 'us',
            tier            TEXT NOT NULL DEFAULT 'discovery',
            added_at        {ts_type} DEFAULT {now_expr},
            added_by        TEXT DEFAULT 'user',
            coverage_notes  TEXT,
            removed_at      {ts_type}
        )
    """)

    # Index for per-user active coverage queries
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS ix_coverage_universe_user_region_tier
        ON coverage_universe(user_id, region, tier)
    """)

    # Index for cross-user scheduler queries
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS ix_coverage_universe_symbol_region
        ON coverage_universe(symbol, region)
    """)

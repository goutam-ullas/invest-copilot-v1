"""v20260729_0229 — theme-exposure analyses (comprehension discovery surface).

Persists the productionized theme_engine output: one row per (theme_slug, as_of month)
holding the FULL verified analysis payload (value-chain map, pure-play + non-obvious
second-order names with sized exposure, crowded down-rank, mechanism, falsifiers) plus
the verification-gate results (symbol resolution + mechanism fact-check).

RESEARCH-not-advice. Additive. The engine caches by (theme_slug, as_of) so the surface
serves persisted results and only re-runs the LLM when stale.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    real_type = "REAL" if is_sqlite else "DOUBLE PRECISION"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS theme_exposure_analyses (
          id            INTEGER PRIMARY KEY {pk},
          theme_slug    TEXT NOT NULL,
          theme         TEXT NOT NULL,
          description   TEXT,
          as_of         TEXT NOT NULL,
          model         TEXT,
          one_line_thesis TEXT,
          n_pure        INTEGER DEFAULT 0,
          n_second      INTEGER DEFAULT 0,
          n_surfaced    INTEGER DEFAULT 0,
          n_dropped     INTEGER DEFAULT 0,
          hallucination_rate {real_type},
          mechanism_wrong_rate {real_type},
          payload_json  {json_type},
          created_at    {ts_type} DEFAULT {now_expr}
        )
    """))

    # one canonical analysis per theme per as_of month (upsert target)
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_theme_exposure_slug_asof "
        "ON theme_exposure_analyses(theme_slug, as_of)"
    ))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_theme_exposure_recent "
            "ON theme_exposure_analyses(theme_slug, created_at)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_theme_exposure_recent "
            "ON theme_exposure_analyses(theme_slug, created_at DESC)"
        ))

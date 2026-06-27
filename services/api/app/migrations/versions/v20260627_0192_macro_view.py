# app/migrations/versions/v20260627_0192_macro_view.py
"""Migration 0192 — macro_view (Macro Research Desk Phase 0d).

The desk's HEADLINE output: a Sonnet-authored house macro thesis grounded in the
full substrate (0a regime history + base rates, 0b valuation anchors, 0c
regime-conditional outcomes, plus the live regime + forward consensus +
geopolitics). Its signature element is the VARIANT VIEW — where Dawo's read
differs from the Fed/SPF/CBO consensus — paralleling the per-stock
`variant_perception`.

ONE shared house view per region (region-level, not per-user), refreshed weekly.
Persisted idempotently per (region, asof_date) by
`macro_view.generate_macro_view`. The latest row is the live "Dawo Macro View".

Columns:
  • region              — 'us' etc.
  • asof_date           — ISO date the view was authored for (idempotency key).
  • regime              — the live regime label this view was anchored on.
  • headline            — one punchy line.
  • thesis              — 2-4 sentence house read of the regime.
  • variant_view        — the signature: where Dawo differs from consensus + why.
  • confidence          — 'low' | 'med' | 'high'.
  • key_catalysts       — json list of catalysts to watch.
  • key_risks           — json list of risks.
  • favored_exposures   — json {lean_into: [...], avoid: [...]} grounded in 0c.
  • positioning_summary — one-line positioning read.
  • model_version       — author model id (or 'deterministic_fallback').
  • sections            — json blob of all authored fields (renderer convenience).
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
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_view (
          id                  INTEGER PRIMARY KEY {pk},
          region              TEXT NOT NULL DEFAULT 'us',
          asof_date           TEXT NOT NULL,
          regime              TEXT,
          headline            TEXT,
          thesis              TEXT,
          variant_view        TEXT,
          confidence          TEXT,
          key_catalysts       {json_type},
          key_risks           {json_type},
          favored_exposures   {json_type},
          positioning_summary TEXT,
          model_version       TEXT,
          sections            {json_type},
          created_at          {ts_type} DEFAULT {now_expr}
        )
    """))

    # One view per (region, asof_date) — the idempotency key for the weekly run.
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_view_region_asof "
        "ON macro_view(region, asof_date)"
    )
    # Latest-per-region read path.
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_macro_view_region_date "
        "ON macro_view(region, asof_date DESC)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS ux_macro_view_region_asof")
    _safe(conn, "DROP INDEX IF EXISTS ix_macro_view_region_date")
    _safe(conn, "DROP TABLE IF EXISTS macro_view")

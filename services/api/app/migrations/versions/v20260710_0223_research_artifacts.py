# app/migrations/versions/v20260710_0223_research_artifacts.py
"""Migration 0223: shared research substrate artifact cache.

Adds the persistent, point-in-time cache for the V3 shared research substrate:
macro/industry/value-chain artifacts are produced on their own cadence and
reused across symbols, while segment_industry_map deterministically joins a
company's reported segments to those artifacts.

Additive only. No production path is switched on by this migration.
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGSERIAL PRIMARY KEY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS research_artifacts (
          id                  {pk},
          artifact_type       TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          scope_key           TEXT NOT NULL,
          vintage_date        TEXT NOT NULL,
          content_hash        TEXT NOT NULL,
          model_version       TEXT,
          brief_json          {json_type},
          typed_claims_json   {json_type},
          source_refs_json    {json_type},
          metadata_json       {json_type},
          created_at          {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_research_artifacts_vintage "
        "ON research_artifacts(artifact_type, region, scope_key, vintage_date)"
    )
    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_research_artifacts_asof "
            "ON research_artifacts(artifact_type, region, scope_key, vintage_date)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_research_artifacts_asof "
            "ON research_artifacts(artifact_type, region, scope_key, vintage_date DESC)"
        )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_research_artifacts_hash "
        "ON research_artifacts(content_hash)"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS segment_industry_map (
          symbol              TEXT NOT NULL,
          segment_name        TEXT NOT NULL,
          industry            TEXT NOT NULL,
          value_chain_role    TEXT,
          confidence          REAL,
          exposure_json       {json_type},
          source              TEXT NOT NULL DEFAULT 'heuristic',
          mapped_at           {ts_type} DEFAULT {now_expr},
          PRIMARY KEY(symbol, segment_name)
        )
    """))
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_segment_industry_map_industry "
        "ON segment_industry_map(industry)"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS research_artifact_links (
          symbol              TEXT NOT NULL,
          anchor_date         TEXT NOT NULL,
          artifact_id         INTEGER NOT NULL,
          link_role           TEXT NOT NULL,
          weight              REAL,
          created_at          {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_research_artifact_links_key "
        "ON research_artifact_links(symbol, anchor_date, artifact_id, link_role)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_research_artifact_links_symbol_anchor "
        "ON research_artifact_links(symbol, anchor_date)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS research_artifact_links")
    _safe(conn, "DROP TABLE IF EXISTS segment_industry_map")
    _safe(conn, "DROP TABLE IF EXISTS research_artifacts")

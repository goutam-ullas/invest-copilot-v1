# app/migrations/versions/v20260805_0242_macro_cycle_state.py
"""Dalio-engine Phase 1: per-country cycle state vectors.

    Content-addressed research candidates: short-term debt-cycle phase, long-term
debt-cycle gauges, monetary-policy regime (MP1/2/3), fiscal monitor, external/
reserve monitor. Every row is a STATE VARIABLE — the provenance_json carries
the classification 'state_variable — not validated as a signal'.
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
        CREATE TABLE IF NOT EXISTS macro_cycle_state (
          id               {pk},
          region           TEXT NOT NULL,
          asof_date        {ts_type} NOT NULL,
          stdc_phase       TEXT,
          stdc_json        {json_type},
          ltdc_json        {json_type},
          mp_regime        TEXT,
          mp_json          {json_type},
          fiscal_json      {json_type},
          external_json    {json_type},
          confidence       REAL,
          provenance_json  {json_type},
          model_version    TEXT NOT NULL,
          model_content_hash TEXT NOT NULL,
          input_manifest_hash TEXT NOT NULL,
          governance_status TEXT NOT NULL,
          content_hash     TEXT NOT NULL,
          generated_at     {ts_type} NOT NULL,
          created_at       {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_cycle_state_content "
        "ON macro_cycle_state(content_hash)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_cycle_state_scope "
        "ON macro_cycle_state(region, asof_date, generated_at)"
    ))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_ingest_seal (
          id            {pk},
          source_group  TEXT NOT NULL,
          asof_date     {ts_type} NOT NULL,
          manifest_hash TEXT NOT NULL,
          covered_regions_json {json_type} NOT NULL,
          manifest_json {json_type} NOT NULL,
          status        TEXT NOT NULL,
          created_at    {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_ingest_seal_manifest "
        "ON macro_ingest_seal(manifest_hash)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_ingest_seal_source "
        "ON macro_ingest_seal(source_group, asof_date)"
    ))


def downgrade(conn) -> None:
    return None

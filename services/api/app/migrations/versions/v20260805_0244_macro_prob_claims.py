# app/migrations/versions/v20260805_0244_macro_prob_claims.py
"""Dalio-engine Phase 5.3: expectations in the state row + probability claims.

1. `macro_cycle_state.expectations_json` — the sixth module (revision /
   variant / discounted path), seal-gated like the others.
2. `macro_prob_claims` — write-once monthly probabilistic forecasts (consensus
   center + calibrated surprise-quantile bands), CRPS-scored at resolution.
   Prereg: docs/forecasting/prereg-macro-prob-claims-v1.md (declared first).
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"

    _safe(conn, f"ALTER TABLE macro_cycle_state ADD COLUMN expectations_json {json_type}")

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_prob_claims (
          id               {pk},
          region           TEXT NOT NULL,
          subject          TEXT NOT NULL,
          target_period    {ts_type} NOT NULL,
          claim_date       {ts_type} NOT NULL,
          center           REAL NOT NULL,
          quantiles_json   {json_type} NOT NULL,
          band80_lo        REAL,
          band80_hi        REAL,
          basis_json       {json_type},
          model_version    TEXT NOT NULL,
          content_hash     TEXT NOT NULL,
          status           TEXT NOT NULL DEFAULT 'open',
          realized         REAL,
          crps             REAL,
          crps_climatology REAL,
          coverage_hit_80  INTEGER,
          resolved_at      {ts_type},
          created_at       {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_macro_prob_claims_content "
        "ON macro_prob_claims(content_hash)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_macro_prob_claims_scope "
        "ON macro_prob_claims(subject, region, target_period, status)"
    ))


def downgrade(conn) -> None:
    return None

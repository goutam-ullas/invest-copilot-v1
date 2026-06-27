# app/migrations/versions/v20260627_0190_macro_regime_outcomes.py
"""Migration 0190 — macro_regime_outcomes (Macro Research Desk Phase 0c).

The regime-conditional OUTCOME table: expected forward return + realized vol by
regime × (sector | region | factor), computed from real price history aligned to
the historical regime series built in Phase 0a (`macro_history._build_regime_series`).

This is the base-rate layer that lets macro DRIVE scenarios (Track A) and SEED
top-down ideas (Track B): e.g. "in late_cycle, Financials historically returned
+X% / Tech -Y% over the next 12 months."

One row per (region, regime, dimension, bucket, horizon_months). Persisted
idempotently (delete + reinsert per region) by `macro_regime_outcomes.run_regime_outcomes`.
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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS macro_regime_outcomes (
          id              INTEGER PRIMARY KEY {pk},
          region          TEXT NOT NULL DEFAULT 'us',
          regime          TEXT NOT NULL,
          dimension       TEXT NOT NULL,
          bucket          TEXT NOT NULL,
          horizon_months  INTEGER NOT NULL,
          fwd_return_mean   REAL,
          fwd_return_median REAL,
          fwd_vol           REAL,
          sample_n        INTEGER NOT NULL DEFAULT 0,
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_macro_regime_outcomes_lookup "
            "ON macro_regime_outcomes(region, regime, dimension)"
        )
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_macro_regime_outcomes_bucket "
            "ON macro_regime_outcomes(region, dimension, bucket)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_macro_regime_outcomes_lookup "
            "ON macro_regime_outcomes(region, regime, dimension)"
        )
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_macro_regime_outcomes_bucket "
            "ON macro_regime_outcomes(region, dimension, bucket)"
        )

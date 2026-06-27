# app/migrations/versions/v20260627_0196_macro_tail_risk.py
"""Migration 0196 — macro_tail_risk (Macro Research Desk — tail/crash-risk model).

The regime-conditional TAIL table: it conditions the SEVERITY of the left tail of
forward returns on the regime, so the desk can say how bad the historical downside
gets in THIS regime — and, calibrated on the full 1926+ Ken French market-return
history, the special ``regime='all_history'`` row captures the 1929–32 depression
crash (max drawdown ≈ −80%+), partially closing the "depression" severity gap that
the post-1960s regime classifier alone cannot reach.

One row per (region, regime, cape_bucket). ``regime`` is a regime name OR the
sentinel ``'all_history'`` (the regime-agnostic full-series worst case).
``cape_bucket`` is nullable ('all' | 'high' | 'mid' | 'low' — CAPE terciles for the
best-effort regime×CAPE conditioning). Persisted idempotently (delete + reinsert
per region) by ``macro_tail_risk.run_macro_tail_risk``.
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
        CREATE TABLE IF NOT EXISTS macro_tail_risk (
          id                 INTEGER PRIMARY KEY {pk},
          region             TEXT NOT NULL DEFAULT 'us',
          regime             TEXT NOT NULL,
          cape_bucket        TEXT,
          horizon_months     INTEGER NOT NULL,
          p05_return         REAL,
          p01_return         REAL,
          max_drawdown       REAL,
          expected_shortfall REAL,
          sample_n           INTEGER NOT NULL DEFAULT 0,
          lookback_years     REAL,
          created_at         {ts_type} DEFAULT {now_expr}
        )
    """))

    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_macro_tail_risk_lookup "
        "ON macro_tail_risk(region, regime, cape_bucket)"
    )

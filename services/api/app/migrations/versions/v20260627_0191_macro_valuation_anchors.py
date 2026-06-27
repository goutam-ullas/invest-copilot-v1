# app/migrations/versions/v20260627_0191_macro_valuation_anchors.py
"""Migration 0191 — macro_valuation_anchors (Macro Research Desk Phase 0b).

The long-run valuation MEAN-REVERSION layer. Tethers "cheap / expensive" to
long-run history + regime, not just today's peers:

  • CAPE (Shiller PE10)        — current vs its 150y mean / median / p25 / p75 +
                                 current percentile (the mean-reversion anchor).
  • EARNINGS YIELD            — the cyclically-adjusted earnings yield (1/CAPE),
                                 current vs history / percentile.
  • ERP (equity risk premium) — a monthly proxy ERP = earnings yield − real 10Y
                                 yield, persisted both overall (regime NULL) AND
                                 grouped by the Phase-0a historical regime series
                                 so we can say "current ERP vs its late-cycle mean".
  • SECTOR P/E (best-effort)  — sector multiple vs its own history, when a clean
                                 source is reachable (metric='sector_pe:<Sector>').

One row per (region, metric, regime). `regime` is NULL for the overall/market
anchors and set only for the regime-conditional ERP rows. Persisted idempotently
(delete + reinsert per region) by `macro_valuation_anchors.run_valuation_anchors`.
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
        CREATE TABLE IF NOT EXISTS macro_valuation_anchors (
          id             INTEGER PRIMARY KEY {pk},
          region         TEXT NOT NULL DEFAULT 'us',
          metric         TEXT NOT NULL,
          regime         TEXT,
          current_value  REAL,
          hist_mean      REAL,
          hist_median    REAL,
          hist_p25       REAL,
          hist_p75       REAL,
          percentile_now REAL,
          lookback_years REAL,
          sample_n       INTEGER NOT NULL DEFAULT 0,
          created_at     {ts_type} DEFAULT {now_expr}
        )
    """))

    # Lookup index on (region, metric, regime). regime is nullable; the index
    # still serves the common (region, metric) prefix and the regime-conditional
    # lookups for ERP-by-regime.
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_macro_valuation_anchors_lookup "
        "ON macro_valuation_anchors(region, metric, regime)"
    )

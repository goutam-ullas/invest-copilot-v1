# app/migrations/versions/v20260502_0119_macro_outlook.py
"""
Migration 0119: Create `macro_outlook` table.

Phase 1 of the top-down macro/industry/thematic research stack
(see /Users/goutam/.claude/plans/list-uncommitted-changes-elegant-hammock.md).

The table is the persistence target for `macro_outlook.py` — the
deterministic, free-data orchestrator that pulls FRED series, FOMC
SEP projections, GDPNow nowcasts, SPF medians, CBO outlook, and a
derived NY-Fed-style yield-curve recession probability.

Schema:
- (as_of_date, indicator, horizon, source) is the composite PK so
  re-running monthly/quarterly cron jobs is idempotent.
- `value` carries the headline central forecast.
- `central_tendency_low/high` carry the band when the source emits
  one (FOMC SEP central tendency, SPF interquartile range). Null
  when the source is a single point estimate (FRED, GDPNow).
- `source` traces provenance: 'fred', 'fomc_sep', 'gdpnow', 'spf',
  'cbo', 'derived_yc' (the yield-curve recession-prob model).

Indexes:
- `idx_macro_indicator_horizon` for the LA's hot-path lookup
  (latest value per indicator × horizon).
- `idx_macro_source` for source-level audits and per-source cron-
  health checks.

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

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS macro_outlook (
          as_of_date            TEXT NOT NULL,
          indicator             TEXT NOT NULL,
          horizon               TEXT NOT NULL,
          value                 {num_type} NOT NULL,
          central_tendency_low  {num_type},
          central_tendency_high {num_type},
          source                TEXT NOT NULL,
          ingested_at           {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (as_of_date, indicator, horizon, source)
        )
    """)

    _safe(conn,
        "CREATE INDEX IF NOT EXISTS idx_macro_indicator_horizon "
        "ON macro_outlook(indicator, horizon, as_of_date DESC)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS idx_macro_source "
        "ON macro_outlook(source, as_of_date DESC)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS idx_macro_indicator_horizon")
    _safe(conn, "DROP INDEX IF EXISTS idx_macro_source")
    _safe(conn, "DROP TABLE IF EXISTS macro_outlook")

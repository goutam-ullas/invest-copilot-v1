"""Analysis forecast ledger and quality baselines.

This extends the driver read ledger from a narrow "price needs vs next print"
record into a typed, point-in-time forecast ledger. The read ledger remains the
public artifact; this table is the broader measurement substrate used for
calibration, scoring, and operator quality review.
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGINT PRIMARY KEY GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS analysis_forecast_ledger (
          id                  {pk},
          symbol              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          issued_on           TEXT NOT NULL,
          issued_at           {ts_type} NOT NULL,
          surface             TEXT NOT NULL,
          structure_version   INTEGER,
          driver_id           TEXT NOT NULL,
          driver_label        TEXT,
          forecast_type       TEXT NOT NULL,
          source              TEXT NOT NULL,
          horizon_idx         INTEGER NOT NULL DEFAULT 1,
          horizon_label       TEXT,
          value               REAL,
          lower_value         REAL,
          upper_value         REAL,
          confidence          REAL,
          unit                TEXT,
          metric_kind         TEXT,
          comparator_json     {json_type},
          basis_json          {json_type},
          evidence_json       {json_type},
          audit_json          {json_type},
          resolution_rule     TEXT,
          resolve_after_period TEXT,
          status              TEXT NOT NULL DEFAULT 'pending',
          outcome             TEXT,
          actual_value        REAL,
          actual_period       TEXT,
          actual_source       TEXT,
          error_value         REAL,
          abs_error           REAL,
          direction_score     REAL,
          resolved_at         {ts_type},
          digest              TEXT NOT NULL,
          created_at          {ts_type} DEFAULT {now_expr},
          UNIQUE (symbol, region, issued_on, structure_version, driver_id, forecast_type, source, horizon_idx)
        )
    """))
    _safe(conn, "CREATE UNIQUE INDEX IF NOT EXISTS ix_analysis_forecast_ledger_digest ON analysis_forecast_ledger(digest)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_analysis_forecast_ledger_pending ON analysis_forecast_ledger(region, status, symbol, driver_id)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_analysis_forecast_ledger_symbol ON analysis_forecast_ledger(symbol, region, issued_on DESC)")

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS analysis_quality_baselines (
          id              {pk},
          run_id          TEXT NOT NULL UNIQUE,
          scope           TEXT NOT NULL,
          region          TEXT NOT NULL DEFAULT 'us',
          generated_at    {ts_type} NOT NULL,
          symbols_json    {json_type},
          metrics_json    {json_type},
          report_json     {json_type},
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_analysis_quality_baselines_scope ON analysis_quality_baselines(scope, generated_at DESC)")

# app/migrations/versions/v20260704_0217_pit_engine_runs.py
"""Expectations Engine Phase 5 (PR-5.2) — the anchored blind-PIT engine ledger.

`pit_engine_runs` records one ENGINE-mode point-in-time replay per
(anchor_date, symbol, region, model_version, run_llm): the engine's fair-value
distribution computed as-of a historical anchor with PIT-safe inputs, plus an
EXPLICIT LEAKAGE ACCOUNTING — `leakage_score` (0 = every input was
anchor-filtered, 1 = fully contaminated) + `leakage_report_json` (which reads
could NOT be anchor-filtered and fell back to now, e.g. the base-rate cohort
snapshot / WACC beta / guidance track record) + `llm_cutoff_ok` (whether the LLM
seat model's declared training cutoff predates the anchor). This is the honest
substrate: the harness never claims a clean PIT when a read leaked — it records
exactly how contaminated each replay is, so the regression suite can weight or
exclude leaky runs.

realized_* columns are filled by the same forward-return logic pit_backtest uses
once the anchor's forward window matures.

Ship-dark: written only when XE_PIT_ENGINE_ENABLED=1 (the harness runs read-only
without it). Additive; no existing table touched.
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
    # Dialect-aware boolean: Postgres rejects an INTEGER default on a BOOLEAN
    # column (aborts release_command); SQLite maps BOOLEAN→INTEGER.
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS pit_engine_runs (
          id                  {pk},
          anchor_date         TEXT NOT NULL,
          symbol              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          model_version       TEXT NOT NULL DEFAULT 'expectations_engine:v1',
          seed                INTEGER,
          run_llm             {bool_type},
          invertible          {bool_type},
          abstained           {bool_type},
          abstain_reasons     TEXT,
          spot_at_anchor      REAL,
          fv_p10              REAL,
          fv_p50              REAL,
          fv_p90              REAL,
          upside_pct          REAL,
          p_beat_sector_pct   REAL,
          -- leakage accounting: 0 = fully anchor-filtered, 1 = fully contaminated
          leakage_score       REAL,
          llm_cutoff_ok       {bool_type},
          leakage_report_json {json_type},
          realized_90d_return  REAL,
          realized_180d_return REAL,
          realized_365d_return REAL,
          computed_at         {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_pit_engine_runs_key "
        "ON pit_engine_runs(anchor_date, symbol, region, model_version, run_llm)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_pit_engine_runs_anchor "
        "ON pit_engine_runs(anchor_date, symbol)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP TABLE IF EXISTS pit_engine_runs")

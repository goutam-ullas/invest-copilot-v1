# app/migrations/versions/v20260512_0120_industry_outlook.py
"""
Migration 0120: Create `industry_outlook` and `industry_outlook_run_log` tables.

Phase 2 of the top-down macro/industry/thematic research stack
(see /Users/goutam/.claude/plans/list-uncommitted-changes-elegant-hammock.md).

`industry_outlook` holds one row per GICS industry-group per quarter,
synthesized by the Haiku-driven `industry_outlook.py` orchestrator.
The `demand_growth_3y` field becomes the new terminal-growth anchor
for the calibrator (Phase 3).

Schema:
- (as_of_date, industry) is the composite PK so re-running the
  quarterly cron is idempotent — collisions trigger DO UPDATE.
- catalysts_json / risks_json / sources_json are JSONB on Postgres
  and TEXT on SQLite (per CLAUDE.md template).
- haiku_cost_usd / haiku_input_tokens / haiku_output_tokens carry
  per-row LLM telemetry so the budget circuit-breaker has real data.

`industry_outlook_run_log` is a one-row-per-orchestrator-run audit
trail. PK is the run_id (caller-generated UUID). Rows are written at
start (finished_at NULL) and updated at finish.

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
    int_type = "INTEGER" if is_sqlite else "INTEGER"
    json_type = "TEXT" if is_sqlite else "JSONB"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS industry_outlook (
          as_of_date            TEXT NOT NULL,
          industry              TEXT NOT NULL,
          cycle_position        TEXT NOT NULL,
          demand_growth_12m     {num_type},
          demand_growth_3y      {num_type},
          supply_growth_3y      {num_type},
          regulatory_pressure   TEXT,
          catalysts_json        {json_type} NOT NULL,
          risks_json            {json_type} NOT NULL,
          confidence_score      {num_type} NOT NULL,
          sources_json          {json_type} NOT NULL,
          haiku_cost_usd        {num_type},
          haiku_input_tokens    {int_type},
          haiku_output_tokens   {int_type},
          ingested_at           {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (as_of_date, industry)
        )
    """)

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_industry_outlook_industry "
        "ON industry_outlook(industry, as_of_date DESC)",
    )

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS industry_outlook_run_log (
          run_id                  TEXT PRIMARY KEY,
          started_at              {ts_type} NOT NULL,
          finished_at             {ts_type},
          industries_attempted    {int_type},
          industries_succeeded    {int_type},
          total_cost_usd          {num_type},
          error_summary           TEXT
        )
    """)


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS idx_industry_outlook_industry")
    _safe(conn, "DROP TABLE IF EXISTS industry_outlook_run_log")
    _safe(conn, "DROP TABLE IF EXISTS industry_outlook")

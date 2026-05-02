# app/migrations/versions/v20260601_0121_sector_strategy.py
"""
Migration 0121: Create `sector_strategy` table.

Phase 4 of the top-down stack. Each row is a quarterly snapshot of a
GICS sector's positioning vs the current macro regime + industry mix.

Schema:
- (as_of_date, sector) is the composite PK so re-running the
  quarterly cron is idempotent.
- composite_score ∈ [-1, +1] is a deterministic blend of
  macro_fit_score, cycle_fit_score, industry_aggregate_score.
- recommendation enum: overweight | neutral | underweight.
- market_implied_view + priced_in_summary are Haiku-synthesized
  short narratives ("street is paying X for Y; we believe Z").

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
    int_type = "INTEGER"
    json_type = "TEXT" if is_sqlite else "JSONB"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS sector_strategy (
          as_of_date              TEXT NOT NULL,
          sector                  TEXT NOT NULL,
          composite_score         {num_type} NOT NULL,
          macro_fit_score         {num_type},
          cycle_fit_score         {num_type},
          industry_aggregate_score {num_type},
          recommendation          TEXT NOT NULL,
          market_implied_view     TEXT,
          priced_in_summary       TEXT,
          confidence              {num_type},
          inputs_json             {json_type},
          haiku_cost_usd          {num_type},
          haiku_input_tokens      {int_type},
          haiku_output_tokens     {int_type},
          ingested_at             {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (as_of_date, sector)
        )
    """)

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_sector_strategy_sector "
        "ON sector_strategy(sector, as_of_date DESC)",
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS idx_sector_strategy_sector")
    _safe(conn, "DROP TABLE IF EXISTS sector_strategy")

from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    json_type = "TEXT" if is_sqlite else "JSONB"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS analyst_quality_eval_runs (
              eval_id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL,
              sample_size INTEGER NOT NULL,
              symbols_scored INTEGER NOT NULL,
              overall_score DOUBLE PRECISION NULL,
              breakdown_json {json_type} NULL,
              details_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_analyst_quality_eval_runs_scope_time
            ON analyst_quality_eval_runs (user_id, region, created_at DESC)
            """
        )
    )


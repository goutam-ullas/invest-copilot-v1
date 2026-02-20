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
            CREATE TABLE IF NOT EXISTS analyst_deep_insights (
              insight_id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL,
              symbol TEXT NOT NULL,
              status TEXT NOT NULL,
              run_ref TEXT NULL,
              summary_text TEXT NULL,
              insight_json {json_type} NULL,
              evidence_json {json_type} NULL,
              docs_used INTEGER NOT NULL DEFAULT 0,
              facts_rows INTEGER NOT NULL DEFAULT 0,
              error TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_analyst_deep_insights_scope_symbol
            ON analyst_deep_insights (user_id, region, symbol)
            """
        )
    )

    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS ix_analyst_deep_insights_updated
            ON analyst_deep_insights (updated_at DESC)
            """
        )
    )

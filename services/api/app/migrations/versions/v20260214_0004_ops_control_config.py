from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS ops_control_config (
              id INTEGER PRIMARY KEY,
              stale_screener_minutes INTEGER NOT NULL DEFAULT 90,
              stale_docloader_minutes INTEGER NOT NULL DEFAULT 180,
              durable_global_timeout_minutes INTEGER NULL,
              durable_docloader_timeout_minutes INTEGER NULL,
              durable_analyst_pipeline_timeout_minutes INTEGER NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            """
            INSERT INTO ops_control_config (
              id,
              stale_screener_minutes,
              stale_docloader_minutes,
              durable_global_timeout_minutes,
              durable_docloader_timeout_minutes,
              durable_analyst_pipeline_timeout_minutes
            )
            VALUES (1, 90, 180, NULL, NULL, NULL)
            ON CONFLICT (id) DO NOTHING
            """
        )
    )


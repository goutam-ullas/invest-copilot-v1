from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS analyst_agent_sessions (
              session_id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              status TEXT NOT NULL DEFAULT 'active',
              objective TEXT NOT NULL,
              strategy_note TEXT NULL,
              risk_profile TEXT NULL,
              conversation_json TEXT NOT NULL DEFAULT '[]',
              latest_artifact_id TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS analyst_agent_artifacts (
              artifact_id TEXT PRIMARY KEY,
              session_id TEXT NOT NULL,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              version INTEGER NOT NULL DEFAULT 1,
              status TEXT NOT NULL DEFAULT 'active',
              summary TEXT NULL,
              plan_json TEXT NOT NULL,
              code_text TEXT NOT NULL,
              validation_json TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_analyst_agent_sessions_user_updated
            ON analyst_agent_sessions (user_id, updated_at DESC)
            """
        )
    )

    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_analyst_agent_artifacts_session_status
            ON analyst_agent_artifacts (session_id, status, updated_at DESC)
            """
        )
    )

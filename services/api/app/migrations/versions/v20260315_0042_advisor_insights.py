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

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS user_advisor_insights (
          id         INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          user_id    TEXT NOT NULL,
          insight_date TEXT NOT NULL,
          type       TEXT NOT NULL,
          symbol     TEXT,
          headline   TEXT NOT NULL,
          detail     TEXT,
          action     TEXT,
          urgency    TEXT NOT NULL DEFAULT 'normal',
          dismissed  {"INTEGER" if is_sqlite else "BOOLEAN"} NOT NULL DEFAULT {"0" if is_sqlite else "false"},
          data_json  {json_type},
          created_at {ts_type} DEFAULT {now_expr}
        )
    """)

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_user_advisor_insights_user_date ON user_advisor_insights(user_id, insight_date)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_user_advisor_insights_user_date ON user_advisor_insights(user_id, insight_date DESC)")

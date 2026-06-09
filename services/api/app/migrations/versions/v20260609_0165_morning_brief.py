"""Morning Brief streak tracking table."""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS user_brief_streaks (
            user_id    TEXT PRIMARY KEY,
            current_streak   INTEGER NOT NULL DEFAULT 0,
            longest_streak   INTEGER NOT NULL DEFAULT 0,
            last_read_date   TEXT,
            frost_available  {bool_type} DEFAULT {1 if is_sqlite else 'TRUE'},
            updated_at       {ts_type} DEFAULT {now_expr}
        )
    """))

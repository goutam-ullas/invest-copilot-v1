"""Saved analyses — user-pinned research from Terminal."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS saved_analyses (
          id         INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          user_id    TEXT NOT NULL,
          symbol     TEXT,
          title      TEXT NOT NULL,
          data_json  {json_type},
          source     TEXT DEFAULT 'terminal',
          created_at {ts_type} DEFAULT {now_expr}
        )
    """))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_saved_analyses_user "
        "ON saved_analyses(user_id, created_at DESC)"
    ))

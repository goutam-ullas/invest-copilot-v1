from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS user_allocation_targets (
          id         INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          user_id    TEXT NOT NULL,
          target_type TEXT NOT NULL,
          target_key TEXT NOT NULL,
          target_pct REAL NOT NULL,
          created_at {ts_type} DEFAULT {now_expr},
          updated_at {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_alloc_target "
            "ON user_allocation_targets(user_id, target_type, target_key)"
        ))
    else:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_alloc_target "
            "ON user_allocation_targets(user_id, target_type, target_key)"
        ))

from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS user_goals (
          id                   INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          user_id              TEXT NOT NULL,
          name                 TEXT NOT NULL,
          goal_type            TEXT NOT NULL DEFAULT 'custom',
          target_amount        REAL NOT NULL,
          timeline_years       REAL NOT NULL,
          monthly_contribution REAL DEFAULT 0,
          current_value        REAL DEFAULT 0,
          priority             INTEGER DEFAULT 1,
          archived             {bool_type} DEFAULT {0 if is_sqlite else 'false'},
          created_at           {ts_type} DEFAULT {now_expr},
          updated_at           {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_user_goals_user "
            "ON user_goals(user_id, archived)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_user_goals_user "
            "ON user_goals(user_id, archived)"
        ))

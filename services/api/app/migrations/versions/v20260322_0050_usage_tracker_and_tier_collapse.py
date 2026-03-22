# app/migrations/versions/v20260322_0050_usage_tracker_and_tier_collapse.py
"""Create user_daily_usage table and collapse investor → pro in user_subscriptions."""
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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # --- user_daily_usage table ---
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS user_daily_usage (
          id          INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          user_id     TEXT NOT NULL,
          usage_date  TEXT NOT NULL,
          chat_count  INTEGER NOT NULL DEFAULT 0,
          research_count INTEGER NOT NULL DEFAULT 0,
          created_at  {ts_type} DEFAULT {now_expr},
          updated_at  {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_daily_usage_uid_date "
            "ON user_daily_usage(user_id, usage_date)"
        ))
    else:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_daily_usage_uid_date "
            "ON user_daily_usage(user_id, usage_date)"
        ))

    # --- Collapse investor → pro in user_subscriptions ---
    _safe(conn, "UPDATE user_subscriptions SET plan_tier = 'pro' WHERE plan_tier = 'investor'")

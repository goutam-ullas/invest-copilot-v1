from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        # Use a savepoint so index/create drift does not abort outer tx.
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS app_users (
                id TEXT PRIMARY KEY,
                email TEXT,
                created_at {ts_type} NOT NULL DEFAULT {now_expr},
                updated_at {ts_type} NOT NULL DEFAULT {now_expr},
                last_seen_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_app_users_last_seen_at ON app_users(last_seen_at DESC)")

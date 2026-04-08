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
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    default_val = "0" if is_sqlite else "false"

    _safe(
        conn,
        f"ALTER TABLE app_users ADD COLUMN onboarding_done {bool_type} NOT NULL DEFAULT {default_val}",
    )

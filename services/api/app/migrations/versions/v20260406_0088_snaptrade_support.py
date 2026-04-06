# app/migrations/versions/v20260406_0088_snaptrade_support.py
"""
Add SnapTrade user secrets table and SnapTrade columns to broker_connections.
"""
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

    # Per-user SnapTrade registration (userId + encrypted userSecret)
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS snaptrade_user_secrets (
            user_id           TEXT PRIMARY KEY,
            snaptrade_user_id TEXT NOT NULL,
            user_secret_enc   TEXT NOT NULL,
            created_at        {ts_type} DEFAULT {now_expr},
            updated_at        {ts_type} DEFAULT {now_expr}
        )
    """))

    # Add SnapTrade columns to broker_connections
    _safe(conn, "ALTER TABLE broker_connections ADD COLUMN snaptrade_account_id TEXT")
    _safe(conn, "ALTER TABLE broker_connections ADD COLUMN snaptrade_authorization_id TEXT")

# app/migrations/versions/v20260225_0022_fix_broker_connections_schema.py
"""
Migration 0022: Recreate broker_connections with correct schema.

The table was created before migration 0021 with a different schema
(missing connection_id as primary key). Drop and recreate it.
"""
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    from sqlalchemy import text as _text
    try:
        conn.execute(_text("SAVEPOINT _sp"))
        conn.execute(_text(sql))
        conn.execute(_text("RELEASE SAVEPOINT _sp"))
    except Exception:
        try:
            conn.execute(_text("ROLLBACK TO SAVEPOINT _sp"))
        except Exception:
            pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    if is_sqlite:
        conn.execute(text("DROP TABLE IF EXISTS broker_connections"))
    else:
        conn.execute(text("DROP TABLE IF EXISTS broker_connections CASCADE"))

    conn.execute(text(f"""
        CREATE TABLE broker_connections (
            connection_id        TEXT PRIMARY KEY,
            user_id              TEXT NOT NULL,
            broker               TEXT NOT NULL,
            display_name         TEXT NULL,
            account_id           TEXT NOT NULL,
            broker_account_ref   TEXT NULL,
            access_token_enc     TEXT NULL,
            refresh_token_enc    TEXT NULL,
            token_expires_at     {ts_type} NULL,
            plaid_item_id        TEXT NULL,
            plaid_institution_name TEXT NULL,
            status               TEXT NOT NULL DEFAULT 'active',
            last_sync_at         {ts_type} NULL,
            last_error           TEXT NULL,
            created_at           {ts_type} NOT NULL DEFAULT {now_expr},
            updated_at           {ts_type} NOT NULL DEFAULT {now_expr}
        )
    """))
    _safe(conn, "CREATE INDEX idx_broker_connections_user ON broker_connections(user_id)")
    _safe(conn, "CREATE INDEX idx_broker_connections_user_broker ON broker_connections(user_id, broker)")
    if is_sqlite:
        _safe(conn, "CREATE INDEX idx_broker_connections_status ON broker_connections(status)")
    else:
        _safe(conn, "CREATE INDEX idx_broker_connections_status ON broker_connections(status) WHERE status != 'disconnected'")

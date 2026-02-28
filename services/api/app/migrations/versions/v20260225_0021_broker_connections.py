# app/migrations/versions/v20260225_0021_broker_connections.py
"""
Migration 0021: broker_connections table
Stores OAuth tokens and metadata for connected broker accounts (Plaid, Schwab).
"""
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    """Run sql inside a savepoint so a failure doesn't abort the outer transaction."""
    try:
        conn.execute(text("SAVEPOINT _sp"))
        conn.execute(text(sql))
        conn.execute(text("RELEASE SAVEPOINT _sp"))
    except Exception:
        try:
            conn.execute(text("ROLLBACK TO SAVEPOINT _sp"))
        except Exception:
            pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS broker_connections (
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
    """)
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_broker_connections_user ON broker_connections(user_id)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_broker_connections_user_broker ON broker_connections(user_id, broker)")
    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS idx_broker_connections_status ON broker_connections(status)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS idx_broker_connections_status ON broker_connections(status) WHERE status != 'disconnected'")

# app/migrations/versions/v20260225_0022_fix_broker_connections_schema.py
"""
Migration 0022: Recreate broker_connections with correct schema.

The table was created before migration 0021 with a different schema
(missing connection_id as primary key). Drop and recreate it.
"""
from sqlalchemy import text


def upgrade(conn) -> None:
    conn.execute(text("DROP TABLE IF EXISTS broker_connections CASCADE"))
    conn.execute(text("""
        CREATE TABLE broker_connections (
            connection_id        TEXT PRIMARY KEY,
            user_id              TEXT NOT NULL,
            broker               TEXT NOT NULL,
            display_name         TEXT NULL,
            account_id           TEXT NOT NULL,
            broker_account_ref   TEXT NULL,
            access_token_enc     TEXT NULL,
            refresh_token_enc    TEXT NULL,
            token_expires_at     TIMESTAMPTZ NULL,
            plaid_item_id        TEXT NULL,
            plaid_institution_name TEXT NULL,
            status               TEXT NOT NULL DEFAULT 'active',
            last_sync_at         TIMESTAMPTZ NULL,
            last_error           TEXT NULL,
            created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """))
    conn.execute(text(
        "CREATE INDEX idx_broker_connections_user ON broker_connections(user_id)"
    ))
    conn.execute(text(
        "CREATE INDEX idx_broker_connections_user_broker ON broker_connections(user_id, broker)"
    ))
    conn.execute(text(
        "CREATE INDEX idx_broker_connections_status ON broker_connections(status) WHERE status != 'disconnected'"
    ))

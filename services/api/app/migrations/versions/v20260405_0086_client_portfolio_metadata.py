"""Client portfolio metadata — Advisor tier client account labels and notes."""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS client_portfolio_metadata (
            id          INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
            user_id     TEXT NOT NULL,
            account_id  TEXT NOT NULL,
            client_name TEXT,
            portfolio_type TEXT DEFAULT 'client',
            status      TEXT DEFAULT 'active',
            notes       TEXT,
            created_at  {ts_type} DEFAULT {now_expr},
            updated_at  {ts_type} DEFAULT {now_expr},
            UNIQUE(user_id, account_id)
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_cpm_user "
            "ON client_portfolio_metadata(user_id, status)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_cpm_user "
            "ON client_portfolio_metadata(user_id, status)"
        ))

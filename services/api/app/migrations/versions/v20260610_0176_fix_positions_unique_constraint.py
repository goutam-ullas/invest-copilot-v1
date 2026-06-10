"""Replace (account_id, symbol) unique index with (account_id, symbol, user_id).

The old constraint prevents two different users from holding the same symbol
in account 'primary'.  Adding user_id makes it per-user.
"""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"

    if is_sqlite:
        # SQLite can't DROP INDEX inside a transaction reliably; re-create
        conn.execute(text(
            "DROP INDEX IF EXISTS uq_positions_account_symbol"
        ))
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_positions_account_symbol "
            "ON portfolio_positions(account_id, symbol, user_id)"
        ))
    else:
        conn.execute(text(
            "DROP INDEX IF EXISTS uq_positions_account_symbol"
        ))
        conn.execute(text(
            "CREATE UNIQUE INDEX uq_positions_account_symbol "
            "ON portfolio_positions(account_id, symbol, user_id)"
        ))

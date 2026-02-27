# app/migrations/versions/v20260227_0024_watchlist_items.py
"""
Migration 0024: Create watchlist_items table.

Stores per-user stock watchlists. Each (user_id, symbol, region) is unique.
"""
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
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
    _safe(conn, """
        CREATE TABLE IF NOT EXISTS watchlist_items (
            watchlist_id  TEXT PRIMARY KEY,
            user_id       TEXT NOT NULL,
            symbol        TEXT NOT NULL,
            region        TEXT NOT NULL DEFAULT 'us',
            notes         TEXT,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    _safe(conn, """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_watchlist_user_symbol_region
            ON watchlist_items(user_id, symbol, region)
    """)
    _safe(conn, """
        CREATE INDEX IF NOT EXISTS idx_watchlist_user_region
            ON watchlist_items(user_id, region)
    """)

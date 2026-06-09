"""IPO watchlist — curated pre-IPO rumor tracking.

Stores manually curated high-profile pre-IPO names (e.g., companies
rumored to IPO but haven't filed S-1 yet). Separate from ipo_calendar
which is auto-populated from FMP + SEC EDGAR.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS ipo_watchlist (
            id          INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
            company_name TEXT NOT NULL,
            symbol      TEXT,
            region      TEXT NOT NULL DEFAULT 'us',
            sector      TEXT,
            stage       TEXT NOT NULL DEFAULT 'rumored',
            last_private_valuation REAL,
            estimated_timeline TEXT,
            source_url  TEXT,
            notes       TEXT,
            added_by    TEXT DEFAULT 'admin',
            is_active   {"INTEGER" if is_sqlite else "BOOLEAN"} DEFAULT {"1" if is_sqlite else "TRUE"},
            created_at  {ts_type} DEFAULT {now_expr},
            updated_at  {ts_type} DEFAULT {now_expr}
        )
    """))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_ipo_watchlist_active "
        "ON ipo_watchlist(is_active, stage)"
    ))

    if not is_sqlite:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_ipo_watchlist_name_region "
            "ON ipo_watchlist(company_name, region)"
        ))
    else:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_ipo_watchlist_name_region "
            "ON ipo_watchlist(company_name, region)"
        ))

"""IPO calendar — upcoming and recent IPOs from FMP."""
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

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS ipo_calendar (
            id            INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
            symbol        TEXT NOT NULL,
            company_name  TEXT,
            region        TEXT NOT NULL DEFAULT 'us',
            exchange      TEXT,
            ipo_date      TEXT,
            price_range_low  REAL,
            price_range_high REAL,
            offer_price   REAL,
            shares_offered BIGINT,
            total_raised_usd REAL,
            market_cap_at_ipo REAL,
            sector        TEXT,
            industry      TEXT,
            status        TEXT NOT NULL DEFAULT 'upcoming',
            source        TEXT NOT NULL DEFAULT 'fmp',
            fetched_at    {ts_type},
            created_at    {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn, """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_ipo_calendar_sym_region
            ON ipo_calendar(symbol, region)
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS ix_ipo_calendar_status_date
            ON ipo_calendar(region, status, ipo_date)
        """)
    else:
        _safe(conn, """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_ipo_calendar_sym_region
            ON ipo_calendar(symbol, region)
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS ix_ipo_calendar_status_date
            ON ipo_calendar(region, status, ipo_date DESC)
        """)

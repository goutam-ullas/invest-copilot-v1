"""IPO prospectus — S-1 extracted sections via Haiku."""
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
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS ipo_prospectus (
            id                    INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
            symbol                TEXT NOT NULL,
            region                TEXT NOT NULL DEFAULT 'us',
            filing_date           TEXT,
            filing_url            TEXT,
            business_description  TEXT,
            risk_factors          {json_type},
            use_of_proceeds       TEXT,
            management_team       {json_type},
            financials_summary    {json_type},
            cap_table_summary     {json_type},
            competitive_landscape TEXT,
            key_metrics           {json_type},
            extracted_at          {ts_type},
            created_at            {ts_type} DEFAULT {now_expr}
        )
    """))

    _safe(conn, """
        CREATE INDEX IF NOT EXISTS ix_ipo_prospectus_sym
        ON ipo_prospectus(symbol, region)
    """)

# app/migrations/versions/v20260402_0074_etf_reference_enrich.py
"""Add total_holdings to etf_reference and set JEPI industry."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    # Add total_holdings column
    _safe(conn, "ALTER TABLE etf_reference ADD COLUMN total_holdings INTEGER")

    # Set JEPI industry (was missing from its migration)
    _safe(conn, """
        UPDATE etf_reference
        SET industry = 'Equity Premium Income ETF'
        WHERE symbol = 'JEPI'
    """)

    # Set JEPQ industry too (similar covered-call strategy)
    _safe(conn, """
        UPDATE etf_reference
        SET industry = 'Equity Premium Income ETF'
        WHERE symbol = 'JEPQ'
    """)

    # Set QYLD/XYLD/RYLD industry (covered call ETFs)
    for sym in ("QYLD", "XYLD", "RYLD"):
        _safe(conn, f"""
            UPDATE etf_reference
            SET industry = 'Covered Call ETF'
            WHERE symbol = '{sym}'
        """)

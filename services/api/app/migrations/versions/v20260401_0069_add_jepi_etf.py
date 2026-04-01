# app/migrations/versions/v20260401_0069_add_jepi_etf.py
"""Add JEPI (JPMorgan Equity Premium Income ETF) to etf_reference."""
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

    if is_sqlite:
        _safe(conn, """
            INSERT OR IGNORE INTO etf_reference
                (symbol, name, asset_class, sector, expense_ratio, dividend_yield, aum, risk_level, price)
            VALUES
                ('JEPI', 'JPMorgan Equity Premium Income ETF', 'equity', 'Broad Market',
                 0.35, 7.5, 36000000000, 'moderate', 58.0)
        """)
    else:
        _safe(conn, """
            INSERT INTO etf_reference
                (symbol, name, asset_class, sector, expense_ratio, dividend_yield, aum, risk_level, price)
            VALUES
                ('JEPI', 'JPMorgan Equity Premium Income ETF', 'equity', 'Broad Market',
                 0.35, 7.5, 36000000000, 'moderate', 58.0)
            ON CONFLICT (symbol) DO NOTHING
        """)

    # Also seed JEPI constituents into etf_constituents table
    constituents = [
        ("AAPL", 1.7), ("MSFT", 1.6), ("AMZN", 1.5), ("META", 1.4),
        ("NVDA", 1.3), ("GOOGL", 1.2), ("JPM", 1.1), ("V", 1.0),
        ("UNH", 0.9), ("PG", 0.8),
    ]
    for sym, wt in constituents:
        if is_sqlite:
            _safe(conn, f"""
                INSERT OR IGNORE INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct)
                VALUES ('JEPI', '{sym}', {wt})
            """)
        else:
            _safe(conn, f"""
                INSERT INTO etf_constituents (etf_symbol, constituent_symbol, weight_pct)
                VALUES ('JEPI', '{sym}', {wt})
                ON CONFLICT DO NOTHING
            """)

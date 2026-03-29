# app/migrations/versions/v20260329_0060_capital_allocation_depth.py
"""Add ROIC, reinvestment rate, shareholder yield, FCF conversion, R&D intensity
columns to forensic_signals table for deeper capital allocation analysis."""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN roic REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN effective_tax_rate REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN reinvestment_rate REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN shareholder_yield REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN fcf_conversion REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN rd_intensity REAL")

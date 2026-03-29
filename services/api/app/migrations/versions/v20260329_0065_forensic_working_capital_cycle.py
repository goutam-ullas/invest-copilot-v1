# app/migrations/versions/v20260329_0065_forensic_working_capital_cycle.py
"""Add DPO, DSO, DIO, cash conversion cycle, and earnings sustainability to forensic_signals."""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    # Working capital cycle metrics
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN dso REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN dio REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN dpo REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN cash_conversion_cycle REAL")

    # Earnings sustainability composite
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN earnings_sustainability REAL")

    # R&D intensity trend (YoY change)
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN rd_intensity_trend REAL")

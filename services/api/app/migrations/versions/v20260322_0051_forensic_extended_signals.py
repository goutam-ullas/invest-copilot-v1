# app/migrations/versions/v20260322_0050_forensic_extended_signals.py
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    # Extended earnings quality signals
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN cash_conversion_ratio REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN receivables_vs_revenue_growth REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN inventory_days REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN inventory_trend TEXT")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN goodwill_pct_assets REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN share_dilution_1y REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN deferred_revenue_growth REAL")

    # Capital allocation signals
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN buyback_yield REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN dividend_sustainability REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN capex_intensity REAL")
    _safe(conn, "ALTER TABLE forensic_signals ADD COLUMN capex_trend TEXT")

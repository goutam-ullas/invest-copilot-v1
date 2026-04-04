# app/migrations/versions/v20260405_0082_etf_verdict_columns.py
"""Add verdict columns to etf_analysis table for ETF verdict engine."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE etf_analysis ADD COLUMN verdict TEXT")
    _safe(conn, "ALTER TABLE etf_analysis ADD COLUMN verdict_thesis TEXT")
    _safe(conn, "ALTER TABLE etf_analysis ADD COLUMN verdict_conviction INTEGER")

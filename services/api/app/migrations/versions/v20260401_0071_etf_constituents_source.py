# app/migrations/versions/v20260401_0071_etf_constituents_source.py
"""
Migration 0071: Add source column to etf_constituents table.

Distinguishes seed data ('seed') from FMP-fetched live data ('fmp')
so the refresh pipeline can replace stale FMP data without touching
the static fallback seed rows.
"""
from __future__ import annotations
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
    _safe(conn, "ALTER TABLE etf_constituents ADD COLUMN source TEXT DEFAULT 'seed'")

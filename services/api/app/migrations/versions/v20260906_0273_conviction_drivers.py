"""Capture at driver level (driver-model plan, Phase 4).

The user's column of the driver table: the values they authored, the price
those values reprice to, and the driver their revisit condition watches. The
structured revisit columns from migration 0218 (metric, comparator,
threshold) carry the condition itself; `revisit_metric` is 'driver:<id>'.
"""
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
    js = "TEXT" if is_sqlite else "JSONB"
    _safe(conn, f"ALTER TABLE examined_conviction ADD COLUMN user_driver_values_json {js}")
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN repriced_value REAL")
    _safe(conn, "ALTER TABLE examined_conviction ADD COLUMN revisit_driver_id TEXT")

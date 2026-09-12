# app/migrations/versions/v20260912_0283_revisit_relative_to_bar.py
"""What the Price Needs, release 1: a revisit that compares the next print to
what the price needs on the day it prints (register item 58), instead of a
fixed threshold that the share price will have moved past by then."""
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
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    default = "0" if is_sqlite else "FALSE"
    _safe(conn, f"ALTER TABLE examined_conviction ADD COLUMN revisit_relative_to_bar {bool_type} DEFAULT {default}")

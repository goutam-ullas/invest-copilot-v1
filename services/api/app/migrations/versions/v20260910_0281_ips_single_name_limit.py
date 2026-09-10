# app/migrations/versions/v20260910_0281_ips_single_name_limit.py
"""Register item 34: the policy can cap any single company. The target stays
in asset classes; this is a second layer on top of it, read by the gap and
the path so a plan can act on the concentration it names."""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    _safe(conn, "ALTER TABLE transition_ips ADD COLUMN single_name_limit_pct REAL")

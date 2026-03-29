# app/migrations/versions/v20260329_0061_forward_model_depth.py
"""Add reverse_dcf_json column to forward_models for reverse DCF analysis."""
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
    json_type = "TEXT" if is_sqlite else "JSONB"
    _safe(conn, f"ALTER TABLE forward_models ADD COLUMN reverse_dcf_json {json_type}")

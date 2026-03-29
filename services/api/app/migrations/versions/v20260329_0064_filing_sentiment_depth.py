# app/migrations/versions/v20260329_0064_filing_sentiment_depth.py
"""Add guidance extraction, risk deltas, and material flags to filing_sentiment."""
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
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"

    # Structured guidance extraction
    _safe(conn, "ALTER TABLE filing_sentiment ADD COLUMN guidance_metric TEXT")
    _safe(conn, "ALTER TABLE filing_sentiment ADD COLUMN guidance_range_low REAL")
    _safe(conn, "ALTER TABLE filing_sentiment ADD COLUMN guidance_range_high REAL")
    _safe(conn, "ALTER TABLE filing_sentiment ADD COLUMN guidance_period TEXT")

    # Risk factor deltas vs prior filing
    _safe(conn, "ALTER TABLE filing_sentiment ADD COLUMN risk_score_delta REAL")
    _safe(conn, f"ALTER TABLE filing_sentiment ADD COLUMN new_themes {json_type}")
    _safe(conn, f"ALTER TABLE filing_sentiment ADD COLUMN removed_themes {json_type}")

    # Material flags
    _safe(conn, f"ALTER TABLE filing_sentiment ADD COLUMN legal_proceedings_flag {bool_type}")
    _safe(conn, f"ALTER TABLE filing_sentiment ADD COLUMN management_change_flag {bool_type}")
    _safe(conn, f"ALTER TABLE filing_sentiment ADD COLUMN material_weakness_flag {bool_type}")

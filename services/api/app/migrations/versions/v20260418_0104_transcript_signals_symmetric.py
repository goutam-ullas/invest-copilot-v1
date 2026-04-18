# app/migrations/versions/v20260418_0104_transcript_signals_symmetric.py
"""
Migration 0104: Extend earnings_transcript_signals with symmetric
bull-side fields.

Adds:
  - analyst_endorsements: JSONB array paralleling qna_concerns
    (supportive commentary from analysts, not just concerns)

The `confidence_signals` JSON column already holds `conviction_count`
(added in the transcript_extraction prompt without schema change).

Background: the transcript extractor was bear-biased by construction
(qna_concerns captured analyst pushback; no corresponding field
captured analyst endorsements). The Bull Champion tool introduced
alongside this migration reads analyst_endorsements the same way the
Bear Challenger reads qna_concerns.

Backward compatible: existing rows get NULL for the new column; the
engine's normalizer treats NULL as [].
"""
from __future__ import annotations
from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    json_type = "TEXT" if is_sqlite else "JSONB"

    _safe(conn, f"""
        ALTER TABLE earnings_transcript_signals
        ADD COLUMN IF NOT EXISTS analyst_endorsements {json_type}
    """)

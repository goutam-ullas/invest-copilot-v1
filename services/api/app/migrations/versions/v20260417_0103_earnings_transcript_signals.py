# app/migrations/versions/v20260417_0103_earnings_transcript_signals.py
"""
Migration 0103: Create earnings_transcript_signals table.

Stores structured forward-looking signals extracted from earnings call
transcripts by the Haiku-backed transcript_extraction engine. Consumed
by:
  - assumptions_researcher.py (forward_guidance + secular_narrative
    feed the DCF-calibration prompt)
  - analyst_tools.adversarial_challenge (raised_topics surface what
    analysts are pressing management on — grounded Q&A input for the
    bear challenger)

One row per (symbol, quarter). Append-only across quarters. The
raw_transcript_hash is stored so re-runs of the NLP engine with a
new prompt can be idempotent.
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
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    json_type = "TEXT" if is_sqlite else "JSONB"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS earnings_transcript_signals (
          symbol               TEXT NOT NULL,
          quarter_label        TEXT NOT NULL,
          call_date            {ts_type},
          forward_guidance     {json_type},
          qna_concerns         {json_type},
          secular_narrative    {json_type},
          confidence_signals   {json_type},
          raised_topics        {json_type},
          summary              TEXT,
          raw_transcript_hash  TEXT,
          model_version        TEXT DEFAULT 'transcript_v1',
          extracted_at         {ts_type} DEFAULT {now_expr},
          created_at           {ts_type} DEFAULT {now_expr}
        )
    """)

    if is_sqlite:
        _safe(conn, """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_earnings_transcript_signals
            ON earnings_transcript_signals(symbol, quarter_label)
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_ets_symbol
            ON earnings_transcript_signals(symbol, call_date DESC)
        """)
    else:
        _safe(conn, """
            DO $$ BEGIN
                ALTER TABLE earnings_transcript_signals
                ADD CONSTRAINT pk_earnings_transcript_signals
                PRIMARY KEY (symbol, quarter_label);
            EXCEPTION WHEN others THEN NULL;
            END $$
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_ets_symbol
            ON earnings_transcript_signals(symbol, call_date DESC)
        """)

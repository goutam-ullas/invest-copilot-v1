# app/migrations/versions/v20260322_0052_filing_sentiment.py
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS filing_sentiment (
          id                     INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol                 TEXT NOT NULL,
          region                 TEXT NOT NULL DEFAULT 'us',
          doc_type               TEXT,
          management_tone        TEXT,
          guidance_direction     TEXT,
          forward_language_score REAL,
          risk_language_score    REAL,
          key_themes             {json_type},
          sentiment_score        REAL,
          confidence             REAL,
          reasoning              TEXT,
          analyzed_at            {ts_type},
          run_ts                 {ts_type},
          created_at             {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_filing_sentiment_sym "
            "ON filing_sentiment(symbol, region, analyzed_at)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_filing_sentiment_sym "
            "ON filing_sentiment(symbol, region, analyzed_at DESC)"
        ))

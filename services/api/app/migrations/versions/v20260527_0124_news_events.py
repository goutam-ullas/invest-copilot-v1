# app/migrations/versions/v20260527_0124_news_events.py
"""Migration 0124: Create `news_events` table.

Phase B of the news-driven event pipeline. Stores the Haiku
classification output for each material `news_articles_raw` row.

PK is `article_id` so reclassification of an article is a no-op
upsert (we never reclassify in normal operation — the
`classification_status` field on news_articles_raw is the gate).
The article body itself stays in `news_articles_raw`; this table
only carries the LLM-extracted structured fields.

Idempotent: CREATE TABLE / INDEX IF NOT EXISTS.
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

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS news_events (
          article_id            INTEGER PRIMARY KEY,
          is_material           INTEGER NOT NULL,
          event_type            TEXT,
          severity              TEXT,
          affected_symbols      TEXT,
          industries_touched    TEXT,
          rationale             TEXT,
          horizon_impact_days   INTEGER,
          haiku_cost_usd        REAL,
          haiku_input_tokens    INTEGER,
          haiku_output_tokens   INTEGER,
          classified_at         {ts_type} DEFAULT {now_expr}
        )
    """)

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_news_events_severity "
        "ON news_events(severity, classified_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_news_events_type "
        "ON news_events(event_type, classified_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_news_events_classified_at "
        "ON news_events(classified_at DESC)",
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS idx_news_events_severity")
    _safe(conn, "DROP INDEX IF EXISTS idx_news_events_type")
    _safe(conn, "DROP INDEX IF EXISTS idx_news_events_classified_at")
    _safe(conn, "DROP TABLE IF EXISTS news_events")

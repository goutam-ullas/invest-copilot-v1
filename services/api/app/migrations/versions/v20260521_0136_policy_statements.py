"""policy_statements + policy_statements_raw tables — Phase 4 of the
news/macro plan.

Mirrors the news_articles_raw + news_events pattern but specialized
for central-bank speeches and policy announcements. Two tables:

  policy_statements_raw  — Phase A: ingestion (BIS RSS + Fed/ECB/BoE/BoJ
                           scrapers + Treasury). One row per speech.
                           Dedupe via url_hash.

  policy_statements      — Phase B: Haiku classification. One row per
                           classified statement with hawkish/dovish
                           score in [-1, +1], tone shift label, and
                           extracted key topics.

Joins on statement_id (= raw.id). Region is the routing dimension
that the LA tool + frontend filter on (US / EU / GB / JP / CN).
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    pk_clause = (
        "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    # Raw ingested speeches/announcements (Phase A — pre-classification).
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS policy_statements_raw (
          id                    {pk_clause},
          url_hash              TEXT UNIQUE NOT NULL,
          url                   TEXT NOT NULL,
          source                TEXT NOT NULL,
          speaker               TEXT,
          role                  TEXT,
          institution           TEXT,
          title                 TEXT NOT NULL,
          body_excerpt          TEXT,
          statement_date        TEXT NOT NULL,
          fetched_at            {ts_type} DEFAULT {now_expr},
          classification_status TEXT DEFAULT 'pending'
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_policy_raw_status "
        "ON policy_statements_raw(classification_status, statement_date)"
    ))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_policy_raw_source "
        "ON policy_statements_raw(source, statement_date)"
    ))

    # Classified statements (Phase B — Haiku-scored).
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS policy_statements (
          statement_id          INTEGER PRIMARY KEY,
          region                TEXT NOT NULL,
          hawkish_dovish_score  REAL,
          tone_shift_vs_prior   TEXT,
          language_tone         TEXT,
          confidence_band       TEXT,
          key_topics            {json_type},
          rationale             TEXT,
          haiku_cost_usd        REAL,
          haiku_input_tokens    INTEGER,
          haiku_output_tokens   INTEGER,
          classified_at         {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_policy_region_date "
        "ON policy_statements(region, classified_at)"
    ))

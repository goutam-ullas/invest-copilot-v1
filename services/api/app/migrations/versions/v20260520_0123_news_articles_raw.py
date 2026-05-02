# app/migrations/versions/v20260520_0123_news_articles_raw.py
"""Migration 0123: Create `news_articles_raw` table.

Phase A of the news-driven event pipeline. Pure data plumbing — Phase B
(Haiku classifier) consumes from this table; Phase A only writes.

Schema:
- (url_hash) is the dedupe key — SHA-256 of the canonical URL — so the
  same article appearing in two sources lands once.
- `classification_status` lets Phase B's selector pick up `pending`
  rows on each tick and write back `classified` / `skipped` / `failed`.
- `related_symbols_hint` is a comma-list when the source carries
  ticker metadata (Yahoo per-symbol RSS, Polygon news ticker tags,
  PR-wire body regex). Null when the source is generic (GDELT).

Indexes:
- `idx_news_published` — chronological scan for retention cleanup +
  Phase B's classifier sweep.
- `idx_news_status` — composite (status, published_at) for the
  classifier's queue read.
- `idx_news_source` — per-source health audits / per-source backoff.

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
    pk_clause = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS news_articles_raw (
          id                    {pk_clause},
          url_hash              TEXT UNIQUE NOT NULL,
          url                   TEXT NOT NULL,
          source                TEXT NOT NULL,
          headline              TEXT NOT NULL,
          body_excerpt          TEXT,
          published_at          TEXT NOT NULL,
          fetched_at            {ts_type} DEFAULT {now_expr},
          related_symbols_hint  TEXT,
          classification_status TEXT DEFAULT 'pending'
        )
    """)

    _safe(conn,
        "CREATE INDEX IF NOT EXISTS idx_news_published "
        "ON news_articles_raw(published_at DESC)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS idx_news_status "
        "ON news_articles_raw(classification_status, published_at DESC)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS idx_news_source "
        "ON news_articles_raw(source, published_at DESC)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS idx_news_published")
    _safe(conn, "DROP INDEX IF EXISTS idx_news_status")
    _safe(conn, "DROP INDEX IF EXISTS idx_news_source")
    _safe(conn, "DROP TABLE IF EXISTS news_articles_raw")

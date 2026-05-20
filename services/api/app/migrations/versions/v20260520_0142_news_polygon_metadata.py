"""news_polygon_metadata — capture Polygon's rich news payload.

D7 (2026-05-20) — Polygon's /v2/reference/news endpoint returns three
fields the previous ingestion path threw away:

- `publisher.name` — actual underlying publisher (Reuters, Benzinga,
  Motley Fool, etc.). Previously we hardcoded source='polygon' so all
  rows looked indistinguishable.
- `insights[]` — Polygon-supplied per-ticker sentiment + reasoning
  text. Eliminates the need for Dawo to build its own news-sentiment
  classifier for these articles.
- `keywords[]` — Polygon-tagged themes (e.g. "AI", "tariffs", "buyback").
  Useful for filtering the LA briefing by category.

This migration adds a `polygon_metadata` JSONB column (TEXT for SQLite)
on news_articles_raw. The publisher.name lift moves into the existing
`source` column (set per-row in polygon_news.py:_row_from_article).
"""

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

    _safe(conn, f"ALTER TABLE news_articles_raw ADD COLUMN polygon_metadata {json_type}")
    # GIN index on the JSONB column for future queries against
    # insights[].ticker or keywords[] arrays. SQLite skips.
    if not is_sqlite:
        _safe(
            conn,
            "CREATE INDEX IF NOT EXISTS ix_news_polygon_metadata "
            "ON news_articles_raw USING GIN (polygon_metadata)",
        )

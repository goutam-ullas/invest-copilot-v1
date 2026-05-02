# app/migrations/versions/v20260528_0125_news_event_symbol_link.py
"""Migration 0125: Create `news_event_symbol_link` table.

Phase B fanout — for each material event in `news_events`, expand
the affected symbols into three tiers:

- direct      — symbols Haiku named (validated against analyst_research)
- adjacent    — peers of each direct symbol (from comps_analysis.peer_symbols)
- sector_wide — all covered symbols in the touched industries (severe/high
                only, capped per industry)

The composite PK (article_id, symbol) makes inserts idempotent so
reclassification or partial fanout retries can't double-count.
Phase C (`reanalysis_triggers.py`) reads this table to drive the
news-driven LA refresh.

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
    _safe(conn, """
        CREATE TABLE IF NOT EXISTS news_event_symbol_link (
          article_id  INTEGER NOT NULL,
          symbol      TEXT NOT NULL,
          relevance   TEXT NOT NULL,
          PRIMARY KEY (article_id, symbol)
        )
    """)

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_news_link_symbol "
        "ON news_event_symbol_link(symbol, article_id DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_news_link_relevance "
        "ON news_event_symbol_link(relevance, article_id DESC)",
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS idx_news_link_symbol")
    _safe(conn, "DROP INDEX IF EXISTS idx_news_link_relevance")
    _safe(conn, "DROP TABLE IF EXISTS news_event_symbol_link")

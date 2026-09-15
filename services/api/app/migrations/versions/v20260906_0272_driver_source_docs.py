"""A raw-text cache for the documents the KPI extractor reads (Phase 2, decision 3).

Transcripts were never stored (only their extracted signals), and both
transcript vendors closed. Earnings press releases (8-K exhibit 99.1) are free
on EDGAR and carry the headline KPIs. Every document the extractor reads is
cached here first, so re-extraction never refetches and a vendor change never
loses the text.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_source_docs (
          id            {pk},
          symbol        TEXT NOT NULL,
          region        TEXT NOT NULL DEFAULT 'us',
          source        TEXT NOT NULL,           -- edgar_8k_ex99 | transcript
          source_ref    TEXT NOT NULL,           -- accession number | fmp:2025Q3 | api_ninjas:2025Q3
          published_at  TEXT,                    -- ISO date the document was filed / the call was held
          url           TEXT,
          title         TEXT,
          content       TEXT NOT NULL,
          fetched_at    {ts} DEFAULT {now},
          UNIQUE (symbol, region, source, source_ref)
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_dsd_symbol ON driver_source_docs(symbol, region, source, published_at)"))

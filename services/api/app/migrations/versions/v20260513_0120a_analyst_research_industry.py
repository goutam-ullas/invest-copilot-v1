# app/migrations/versions/v20260513_0120a_analyst_research_industry.py
"""
Migration 0120a: Add `industry` column to `analyst_research`.

Phase 2 of the top-down stack — `industry_outlook.select_active_industries`
reads the distribution of GICS industry-groups in the LA's covered
universe to decide which industries to refresh each quarter. The
column is null-default; a one-shot backfill script
`scripts/backfill_analyst_research_industry.py` populates it from
FMP / Finnhub / symbol_enrichment fallbacks.

Cardinality of the column is ~25 distinct values across the universe,
so we don't bother with an index — GROUP BY scans are cheap enough
relative to the LA write rate.

SQLite cannot DROP COLUMN cleanly so the downgrade is a no-op.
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
    _safe(conn, "ALTER TABLE analyst_research ADD COLUMN industry TEXT")


def downgrade(conn) -> None:
    # SQLite cannot drop columns without table rebuild. Leave the
    # column in place; readers handle null gracefully.
    pass

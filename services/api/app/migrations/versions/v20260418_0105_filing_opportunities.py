# app/migrations/versions/v20260418_0105_filing_opportunities.py
"""
Migration 0105: Create filing_opportunities table.

Counterpart to filing_risk_factors (0102). Stores structured
forward-looking OPPORTUNITIES extracted by the Haiku-backed
opportunities_engine from Item 7 MD&A + Item 1 Business sections of
each symbol's latest 10-K. Consumed by:
  - assumptions_researcher.py — injects HIGH-severity opportunities
    into the Haiku DCF-calibration context so bull-side mechanical
    rules (+ bps growth, margin, exit multiple) fire symmetrically
    with the existing bear-side rules
  - analyst_tools.bull_champion — surfaces HIGH-severity
    opportunities to the Bull Champion so its secular-tailwind
    enumeration is grounded in what management itself disclosed
    (not just the LLM's world knowledge)

Schema: one row per (symbol, as_of). Append-only across filings —
year-over-year comparison is useful for tracking whether the TAM
story is evolving.

Five category columns hold JSON arrays of
  {title, description, severity (HIGH|MEDIUM|LOW), source_line?}

`disruption_winner` flags the narrow case where the filing discloses
a material technology-displacement BENEFIT to the company (e.g., a
semiconductor equipment vendor explicitly benefiting from AI compute
demand). Parallels `filing_risk_factors.disruption_flag`.

Mirrors filing_risk_factors 0102 structure including the
BOOLEAN-default-false fix for Postgres.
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
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    bool_default = "0" if is_sqlite else "false"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS filing_opportunities (
          symbol                  TEXT NOT NULL,
          as_of                   {ts_type} NOT NULL,
          accession_no            TEXT,
          technology_opportunity  {json_type},
          regulatory_tailwind     {json_type},
          market_expansion        {json_type},
          demand_tailwind         {json_type},
          competitive_advantage   {json_type},
          disruption_winner       {bool_type} DEFAULT {bool_default},
          summary                 TEXT,
          model_version           TEXT DEFAULT 'opp_v1',
          created_at              {ts_type} DEFAULT {now_expr}
        )
    """)

    if is_sqlite:
        _safe(conn, """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_filing_opportunities
            ON filing_opportunities(symbol, as_of)
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_fo_symbol
            ON filing_opportunities(symbol, as_of DESC)
        """)
    else:
        _safe(conn, """
            DO $$ BEGIN
                ALTER TABLE filing_opportunities
                ADD CONSTRAINT pk_filing_opportunities PRIMARY KEY (symbol, as_of);
            EXCEPTION WHEN others THEN NULL;
            END $$
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_fo_symbol
            ON filing_opportunities(symbol, as_of DESC)
        """)

# app/migrations/versions/v20260417_0102_filing_risk_factors.py
"""
Migration 0102: Create filing_risk_factors table.

Stores structured forward-looking risks extracted by the Haiku-backed
risk_factors_engine from the Item 1A section of each symbol's latest
10-K. Consumed by:
  - assumptions_researcher.py (injects into Haiku context for DCF
    input calibration)
  - analyst_tools.adversarial_challenge (supplies data-grounded
    secular-shift enumeration rather than relying on LLM world
    knowledge alone)

Schema: one row per (symbol, as_of) — append-only so we can see how
risk disclosures change across annual filings.

The six category columns hold JSON arrays of
  {title, description, severity (high/medium/low), source_line}
objects. `disruption_flag` is a Haiku-derived boolean for the narrow
case where the filing itself mentions technology displacement risk.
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
    # Postgres BOOLEAN doesn't accept integer literal 0 as a default —
    # it wants `false`. SQLite INTEGER is numeric.
    bool_default = "0" if is_sqlite else "false"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS filing_risk_factors (
          symbol            TEXT NOT NULL,
          as_of             {ts_type} NOT NULL,
          accession_no      TEXT,
          technology_risk   {json_type},
          regulatory_risk   {json_type},
          competitive_risk  {json_type},
          supply_chain_risk {json_type},
          macro_risk        {json_type},
          operational_risk  {json_type},
          disruption_flag   {bool_type} DEFAULT {bool_default},
          summary           TEXT,
          model_version     TEXT DEFAULT 'risk_v1',
          created_at        {ts_type} DEFAULT {now_expr}
        )
    """)

    if is_sqlite:
        _safe(conn, """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_filing_risk_factors
            ON filing_risk_factors(symbol, as_of)
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_frf_symbol
            ON filing_risk_factors(symbol, as_of DESC)
        """)
    else:
        _safe(conn, """
            DO $$ BEGIN
                ALTER TABLE filing_risk_factors
                ADD CONSTRAINT pk_filing_risk_factors PRIMARY KEY (symbol, as_of);
            EXCEPTION WHEN others THEN NULL;
            END $$
        """)
        _safe(conn, """
            CREATE INDEX IF NOT EXISTS idx_frf_symbol
            ON filing_risk_factors(symbol, as_of DESC)
        """)

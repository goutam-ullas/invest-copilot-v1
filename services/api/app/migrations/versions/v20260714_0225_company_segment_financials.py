# app/migrations/versions/v20260714_0225_company_segment_financials.py
"""Migration 0225: clean reportable-segment financials from SEC R-files.

The FMP-fed `company_segments` table stores segment REVENUE only and conflates
multiple XBRL axes (reportable-segment rows mixed with product-revenue
disaggregation, sometimes double-counted, e.g. AMZN's AWS twice). That makes it
unusable for sum-of-parts valuation.

This table stores the authoritative view: per-reportable-segment revenue AND
operating income, extracted from each 10-K's "Segment Information - Reportable
Segments (Details)" XBRL fact table (SEC EDGAR Financial Report R-file). Each
row is a single (segment, fiscal period) with the filing's accession + filed
date so reads can stay point-in-time / leak-proof.

Additive. Does not touch `company_segments`; the bridge PIT loader prefers this
table when present and falls back to `company_segments` otherwise.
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
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGSERIAL PRIMARY KEY"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    num_type = "REAL" if is_sqlite else "NUMERIC"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS company_segment_financials (
          id                {pk},
          symbol            TEXT NOT NULL,
          region            TEXT NOT NULL DEFAULT 'us',
          period_end        TEXT NOT NULL,
          segment_name      TEXT NOT NULL,
          revenue           {num_type},
          operating_income  {num_type},
          fy                INTEGER,
          fp                TEXT,
          accession_no      TEXT,
          filed             TEXT,
          source            TEXT NOT NULL DEFAULT 'sec_rfile',
          created_at        {ts_type} DEFAULT {now_expr}
        )
    """))
    # One row per (symbol, period_end, segment) from a given filing.
    _safe(conn,
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_company_segment_financials_key "
        "ON company_segment_financials(symbol, region, period_end, segment_name, accession_no)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_company_segment_financials_sym_filed "
        "ON company_segment_financials(symbol, region, filed)"
    )
    _safe(conn,
        "CREATE INDEX IF NOT EXISTS ix_company_segment_financials_sym_period "
        "ON company_segment_financials(symbol, region, period_end)"
    )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS ux_company_segment_financials_key")
    _safe(conn, "DROP INDEX IF EXISTS ix_company_segment_financials_sym_filed")
    _safe(conn, "DROP INDEX IF EXISTS ix_company_segment_financials_sym_period")
    _safe(conn, "DROP TABLE IF EXISTS company_segment_financials")

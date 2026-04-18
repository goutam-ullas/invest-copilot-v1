# app/migrations/versions/v20260418_0107_company_segments.py
"""
Migration 0107: Create company_segments table.

Phase 6.1a foundation. Stores per-company, per-period, per-segment
financial metrics extracted from XBRL `dimensions` (primary) or
Item 7 MD&A "Segment Information" notes (Haiku fallback).

Today the codebase aggregates everything to consolidated company-level
metrics; segment-level signals from the assumptions_researcher
(`segment_affected: "AWS"`) have nothing to anchor against. The
`segment_model` tool exists but requires the LA to estimate segment
revenues and margins inline from MD&A text — no historical grounding.

This table changes that:
- XBRL ingestion (extended docloader) extracts `SegmentAxis` /
  `StatementBusinessSegmentsAxis` member values from each fact
  instance and writes per-segment Revenues, OperatingIncomeLoss, etc.
- Haiku `segment_parser` engine reads Item 7 segment notes for
  symbols with sparse XBRL coverage (small caps, foreign filers).
- New `get_segment_historicals(symbol, conn)` helper returns the
  most recent period's segments shaped for `_project_scenario`.
- `segment_model` tool gains `auto_seed=True` parameter to populate
  segments from this table when LA omits them.

Schema:
- (symbol, period_end, segment_name) is the PK; backfills are
  idempotent via upsert on this composite.
- `revenue` and `operating_income` are the two universally-disclosed
  segment metrics. `ebitda`, `capex`, `assets` are nullable — present
  when the company breaks them out, absent otherwise.
- `source` traces provenance: 'xbrl' (high-confidence) vs
  'haiku_item7' (LLM-extracted). Downstream code should prefer 'xbrl'
  rows when both exist for the same key.
- `accession_no` ties back to the source 10-K for audit.

Idempotent: re-running the upgrade is a no-op (CREATE TABLE IF NOT EXISTS).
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
    num_type = "REAL" if is_sqlite else "NUMERIC"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS company_segments (
          symbol            TEXT NOT NULL,
          period_end        TEXT NOT NULL,
          segment_name      TEXT NOT NULL,
          revenue           {num_type},
          operating_income  {num_type},
          ebitda            {num_type},
          capex             {num_type},
          assets            {num_type},
          source            TEXT NOT NULL DEFAULT 'xbrl',
          accession_no      TEXT,
          fy                INTEGER,
          fp                TEXT,
          updated_at        {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (symbol, period_end, segment_name)
        )
    """)

    if is_sqlite:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_company_segments_sym_period "
            "ON company_segments(symbol, period_end DESC)"
        )
    else:
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_company_segments_sym_period "
            "ON company_segments(symbol, period_end DESC)"
        )
        _safe(conn,
            "CREATE INDEX IF NOT EXISTS ix_company_segments_source "
            "ON company_segments(symbol, source)"
        )


def downgrade(conn) -> None:
    _safe(conn, "DROP INDEX IF EXISTS ix_company_segments_sym_period")
    _safe(conn, "DROP INDEX IF EXISTS ix_company_segments_source")
    _safe(conn, "DROP TABLE IF EXISTS company_segments")

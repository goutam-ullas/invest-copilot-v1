# app/migrations/versions/v20260705_0222_earnings_revenue_vintages.py
"""Migration 0222: revenue estimate VINTAGES on earnings_actuals.

FMP /stable/earnings returns, per quarter, the EPS *and revenue* estimates
FROZEN AT THE REPORT DATE — a true point-in-time consensus vintage (~32
quarters ≈ 8 years). The existing writer kept only the EPS pair and dropped
the revenue pair, but the Expectations Engine's deterministic spine consumes
consensus NTM *revenue* growth — so the revenue vintage is the load-bearing
column for leak-proof PIT backtesting (the 2026-07-05 leakage finding:
consensus_estimates has no historical vintage, fetched_at all 2026-03+).

Additive only: two nullable REAL columns via _safe (idempotent on both
dialects; no backfill here — scripts/backfill_estimate_vintages.py populates).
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
    # Same DDL on SQLite + PostgreSQL (plain nullable REAL columns).
    _safe(conn, "ALTER TABLE earnings_actuals ADD COLUMN revenue_actual REAL")
    _safe(conn, "ALTER TABLE earnings_actuals ADD COLUMN revenue_estimated REAL")

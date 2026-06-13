"""Institutional valuation v2 — add ROIC / reinvestment / normalized-terminal-margin
columns to `symbol_assumptions` + history.

The calibrator will populate these so `forward_model._project_scenario` can:
  - tie reinvestment (capex + NWC) to the assumed growth via `roic_target`
    (g ≈ ROIC × reinvestment rate) instead of using fixed historical %,
  - discount the perpetuity off a normalized long-run `terminal_margin`
    instead of the possibly-still-drifting year-N trajectory margin.

`reinvestment_rate` is stored for transparency/audit. All nullable; readers
treat absence as "fall back to current behavior", so this is zero-risk and the
new DCF math only activates behind its own env flags. SQLite + Postgres both
silently accept duplicate ADD COLUMN via the SAVEPOINT wrapper.
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    """DDL inside a SAVEPOINT — one failure doesn't abort the transaction."""
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def upgrade(conn) -> None:
    for tbl in ("symbol_assumptions", "symbol_assumptions_history"):
        _safe(conn, f"ALTER TABLE {tbl} ADD COLUMN roic_target REAL")
        _safe(conn, f"ALTER TABLE {tbl} ADD COLUMN reinvestment_rate REAL")
        _safe(conn, f"ALTER TABLE {tbl} ADD COLUMN terminal_margin REAL")


def downgrade(conn) -> None:
    # No-op: additive columns aren't reversed in this codebase's migration style.
    return

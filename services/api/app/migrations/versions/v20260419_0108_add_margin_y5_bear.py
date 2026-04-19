"""Phase 7.3 — add `margin_y5_bear` to `symbol_assumptions` + history.

The calibrator's bear branch (`assumption_calibrator._compute_assumptions`)
previously only wrote `growth_bear` as `growth_base * 0.3` (floored at 0.0).
Phase 7.3 replaces that with evidence-based bear calibration and adds a
companion column for the bear-case 5-year margin target, computed from a
sector-level compression delta. `forward_model._project_scenario` reads
the new column to override its archetype -100 bps/yr margin compression
when the calibrator has written a value.

Zero risk — column additions only. SQLite + Postgres both silently
accept duplicate ADD COLUMN via the SAVEPOINT wrapper.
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
    _safe(conn, "ALTER TABLE symbol_assumptions ADD COLUMN margin_y5_bear REAL")
    _safe(conn, "ALTER TABLE symbol_assumptions_history ADD COLUMN margin_y5_bear REAL")


def downgrade(conn) -> None:
    # No-op: additive columns aren't reversed in this codebase's migration style.
    return

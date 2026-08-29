"""Version the meaning of `view` before its definition changes.

Phase 3.1 replaces the headline with the deterministic required-path read. `view`
is not merely rendered -- it is SEALED at publish into verdict_outcomes and
scored downstream -- so changing what it means without a version silently pools
two different populations in one accuracy number. There are already 2,140 sealed
rows carrying the current meaning.

The calibration record compounding is the north star; a break in it that nobody
can see is the one failure that cannot be repaired later, because after the fact
there is no way to tell which rows meant which thing.

Existing rows are stamped 'expected_price' -- the basis they were actually
computed on, a probability-weighted expected price. Nothing is re-baselined.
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
    for table in ("analyst_research", "verdict_outcomes"):
        _safe(conn, f"ALTER TABLE {table} ADD COLUMN view_basis TEXT")
        # Backfill, not default: a default would silently label future rows
        # written by un-migrated code as the OLD basis, which is the error this
        # column exists to prevent.
        _safe(conn, f"UPDATE {table} SET view_basis = 'expected_price' "
                    f"WHERE view_basis IS NULL")

    if conn.engine.dialect.name == "sqlite":
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_verdict_outcomes_basis "
                    "ON verdict_outcomes(view_basis, view, horizon_days)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_verdict_outcomes_basis "
                    "ON verdict_outcomes(view_basis, view, horizon_days)")

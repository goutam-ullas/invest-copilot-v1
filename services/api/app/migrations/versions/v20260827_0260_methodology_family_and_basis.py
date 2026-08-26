"""Make methodology_accuracy say WHICH method and ON WHAT BASIS it was scored.

Two defects this supports fixing:

1. `methodology` is free text written by the agent, so ~45 labels described
   about 7 real methods (`dcf`, `DCF`, `revenue_dcf`, `scenario_dcf`,
   `run_custom_dcf` are one method). Cells fragmented to n=5-9 and nothing in
   them was significant. `method_family` is the closed vocabulary.

2. Every row was scored at 63 days regardless of what the method claims. A DCF
   declares its horizon as *now* — a present value — and was being marked
   against a two-month price move, which is a category error rather than a bad
   score. `scoring_basis` records whether a row is a price forecast scored at
   its own horizon, or a method that makes no dated price claim at all.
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
    _safe(conn, "ALTER TABLE methodology_accuracy ADD COLUMN method_family TEXT")
    _safe(conn, "ALTER TABLE methodology_accuracy ADD COLUMN scoring_basis TEXT")
    _safe(conn, "ALTER TABLE methodology_accuracy ADD COLUMN claimed_horizon_months INTEGER")

    is_sqlite = conn.engine.dialect.name == "sqlite"
    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_methodology_accuracy_family "
                    "ON methodology_accuracy(method_family, time_horizon_days)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_methodology_accuracy_family "
                    "ON methodology_accuracy(method_family, time_horizon_days DESC)")

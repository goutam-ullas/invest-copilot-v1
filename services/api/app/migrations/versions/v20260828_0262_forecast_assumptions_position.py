"""Record WHERE each forecast sits relative to the price-consistent frontier.

Phase 2.1 measured that 37% of authored growth rates lie off the frontier
entirely -- the analyst disagreeing with the price without saying so. Those are
the product (design v1.1 section 2.4a), and R3/R4 in
prereg-expectations-forward-ledger-v1 score whether the disagreements were
right. Neither is possible without persisting the position at publication:
recomputing it later would use a different price and a different kernel.

`scenario = 'prior_only'` rows carry the base-rate answer given the price -- the
naive seat R2 measures the authored point against.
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

    # on_frontier | off_frontier | unknown (no frontier at the anchor)
    _safe(conn, "ALTER TABLE forecast_assumptions ADD COLUMN frontier_position TEXT")
    # The price-consistent range this was judged against, and its width. Stored
    # rather than recomputed: the frontier moves with spot AND with the kernel,
    # and kernel config dominates spot by ~70x.
    _safe(conn, "ALTER TABLE forecast_assumptions ADD COLUMN frontier_cagr_lo REAL")
    _safe(conn, "ALTER TABLE forecast_assumptions ADD COLUMN frontier_cagr_hi REAL")
    # Signed distance outside the range in percentage points (0.0 when inside),
    # and the same distance as a fraction of the range width -- the self-scaling
    # figure section 3.2 publishes.
    _safe(conn, "ALTER TABLE forecast_assumptions ADD COLUMN distance_outside_pp REAL")
    _safe(conn, "ALTER TABLE forecast_assumptions ADD COLUMN distance_frac_of_span REAL")
    # Which kernel drew the frontier. Without it a later reader cannot tell a
    # changed position from a changed kernel.
    _safe(conn, "ALTER TABLE forecast_assumptions ADD COLUMN kernel_id TEXT")
    # The reachability percentile that licenses an off-frontier call (R4).
    _safe(conn, "ALTER TABLE forecast_assumptions ADD COLUMN required_growth_pctile REAL")

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_fa_position "
                    "ON forecast_assumptions(frontier_position, resolved_at)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_fa_position "
                    "ON forecast_assumptions(frontier_position, resolved_at DESC)")

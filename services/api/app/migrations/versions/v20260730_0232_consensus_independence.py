"""Track whether the published view is actually independent of sell-side consensus.

The product's claim is to be a second opinion. That claim is testable: if our
price targets are a near-affine function of the Street's, and our cross-sectional
ordering of cheap-vs-expensive matches the Street's ordering, then the second
opinion carries no information the user could not read off a consensus screen —
regardless of how different the prose sounds.

This stores a per-run measurement plus the thresholds it was judged against, so
the gate is pre-registered rather than chosen after seeing the number.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS consensus_independence (
          id                      INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          run_ts                  {ts_type},
          region                  TEXT NOT NULL DEFAULT 'us',
          n_symbols               INTEGER,
          -- level agreement: how far our target sits from the Street's
          median_abs_rel_diff     REAL,
          pct_within_10pct        REAL,
          -- directional disagreement: do we ever point the other way?
          pct_direction_disagree  REAL,
          -- ordering agreement: the load-bearing one. Rank correlation between
          -- our implied value gap and the Street's. rho ~ 1 means we re-rank the
          -- universe exactly as consensus does.
          spearman_rho            REAL,
          mean_our_gap            REAL,
          mean_street_gap         REAL,
          -- pre-registered gate, persisted WITH the reading
          gate_rho_max            REAL,
          gate_median_diff_min    REAL,
          gate_verdict            TEXT,
          detail_json             {json_type},
          created_at              {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_consensus_independence_run "
        "ON consensus_independence(region, created_at)"
    ))

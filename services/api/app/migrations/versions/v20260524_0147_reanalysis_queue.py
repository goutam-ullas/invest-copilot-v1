from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Manual-gate queue for event-driven reanalysis + net-new-eligible
    candidates. The crons enqueue here (status='pending') instead of
    auto-running the Lead Analyst; a human operator approves/dismisses each
    from the founder dashboard. Approval enqueues a durable LA job."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS reanalysis_queue (
          id           {pk},
          symbol       TEXT NOT NULL,
          region       TEXT NOT NULL DEFAULT 'us',
          source       TEXT NOT NULL DEFAULT 'event_driven',   -- event_driven | new_eligible
          triggers     {json_type},                            -- {{earnings: [...], price_move: [...], ...}} evidence
          status       TEXT NOT NULL DEFAULT 'pending',        -- pending | approved | running | done | failed | dismissed
          detected_at  {ts_type} DEFAULT {now_expr},
          decided_at   {ts_type},
          decided_by   TEXT,
          model_used   TEXT,                                   -- opus | sonnet (resolved string stored in model_string)
          model_string TEXT,
          run_id       TEXT,                                   -- durable queue run id once approved
          result       {json_type},
          created_at   {ts_type} DEFAULT {now_expr},
          updated_at   {ts_type} DEFAULT {now_expr}
        )
    """))

    # Only one OPEN (pending) row per symbol+region — re-detection upserts the
    # triggers onto the existing pending row instead of stacking duplicates.
    if is_sqlite:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_reanalysis_queue_pending "
            "ON reanalysis_queue(symbol, region) WHERE status = 'pending'"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_reanalysis_queue_status "
            "ON reanalysis_queue(status, detected_at)"
        ))
    else:
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_reanalysis_queue_pending "
            "ON reanalysis_queue(symbol, region) WHERE status = 'pending'"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_reanalysis_queue_status "
            "ON reanalysis_queue(status, detected_at DESC)"
        ))

"""analyst_run_progress — per-run stage tracker for the Lead Analyst loop.

2026-05-20 — Phase B of the deep-research UX rework. The agentic LA loop
(lead_analyst.py) calls a known sequence of 7 tools. Today none of those
transitions are persisted, so the frontend has no way to render a
stage-by-stage checklist during the 2–7 minute wait — it can only show a
generic spinner.

This migration adds the `analyst_run_progress` table where:
- analyst_progress.start_run(run_id, symbol) creates a row when the run
  is enqueued (before the worker picks it up)
- analyst_progress.emit_stage(run_id, stage_index, stage_name) is called
  by lead_analyst.py before each tool dispatch
- analyst_progress.mark_complete(run_id) / mark_failed(run_id, reason)
  set the terminal state when the agent finalizes (or errors)

Rows are stable identifiers — run_id (UUID) is the primary key, matching
the run_id returned by durable_jobs queue.submit(). The table is
lightweight (one row per LA run) and auto-prunes via TTL by the
notifications/cleanup worker (out of scope here; old rows are harmless).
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
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS analyst_run_progress (
                run_id                  TEXT PRIMARY KEY,
                symbol                  TEXT NOT NULL,
                user_id                 TEXT,
                status                  TEXT NOT NULL DEFAULT 'queued',
                current_stage_index     INTEGER,
                current_stage_name      TEXT,
                completed_stages_json   {json_type},
                error_reason            TEXT,
                started_at              {ts_type} DEFAULT {now_expr},
                updated_at              {ts_type} DEFAULT {now_expr},
                finished_at             {ts_type}
            )
            """
        )
    )

    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_analyst_run_progress_symbol "
        "ON analyst_run_progress(symbol, started_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_analyst_run_progress_user "
        "ON analyst_run_progress(user_id, started_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_analyst_run_progress_status "
        "ON analyst_run_progress(status, started_at DESC)",
    )

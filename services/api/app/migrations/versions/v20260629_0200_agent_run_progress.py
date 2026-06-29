"""agent_run_progress — generalized per-run stage tracker for ALL deep agents.

2026-06-29 — Holistic-agentic build, shared scaffolding (Part A1).

The Lead Analyst already streams its 7-step progress via `analyst_run_progress`
(migration v20260520_0140) + `analyst_progress.py`. The new deep agents
(Portfolio Review, Top-Down Orchestrator, Deploy Verification) need the same
"watch the work unfold" capability. Rather than couple each to the LA-specific
table, this migration adds a GENERALIZED `agent_run_progress` keyed by
`(agent_type, run_id)` so one stage-tracker module (`agent_progress.py`) serves
every new agent. The LA keeps its own table untouched (additive-only).

Columns mirror analyst_run_progress with three additions:
- `agent_type`  — 'portfolio_review' | 'top_down' | 'deploy_verify' (and future)
- `scope_key`   — what the run is about: user_id (portfolio), region (top-down),
                  allocation_batch_id (deploy). Symbol-scoped agents set `symbol`.
- `total_stages`— stored per-run because each agent type has a different-length
                  mandatory sequence (the LA's is fixed at 7; others vary).

One row per run; harmless if old rows linger (same TTL story as the LA table).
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
            CREATE TABLE IF NOT EXISTS agent_run_progress (
                run_id                  TEXT PRIMARY KEY,
                agent_type              TEXT NOT NULL,
                scope_key               TEXT,
                symbol                  TEXT,
                user_id                 TEXT,
                status                  TEXT NOT NULL DEFAULT 'queued',
                current_stage_index     INTEGER,
                current_stage_name      TEXT,
                completed_stages_json   {json_type},
                total_stages            INTEGER,
                detail                  TEXT,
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
        "CREATE INDEX IF NOT EXISTS ix_agent_run_progress_scope "
        "ON agent_run_progress(agent_type, scope_key, started_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_agent_run_progress_user "
        "ON agent_run_progress(user_id, started_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_agent_run_progress_status "
        "ON agent_run_progress(status, started_at DESC)",
    )

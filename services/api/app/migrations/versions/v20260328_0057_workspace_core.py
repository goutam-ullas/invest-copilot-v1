"""
Migration 0057: Create workspace core tables.

Adds four tables for the portfolio analysis operating system:
- investigations: user-initiated analysis questions being explored
- findings: structured conclusions from analysis (type, severity, drivers, evidence)
- analysis_runs: persisted tool executions with full I/O
- change_sets: hypothetical portfolio modifications for evaluation
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text("SAVEPOINT _sp_0057"))
        conn.execute(text(sql))
        conn.execute(text("RELEASE SAVEPOINT _sp_0057"))
    except Exception:
        try:
            conn.execute(text("ROLLBACK TO SAVEPOINT _sp_0057"))
        except Exception:
            pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # ── investigations ──────────────────────────────────────────────
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS investigations (
            investigation_id  TEXT PRIMARY KEY,
            user_id           TEXT NOT NULL,
            region            TEXT NOT NULL DEFAULT 'us',
            title             TEXT NOT NULL,
            question          TEXT,
            status            TEXT NOT NULL DEFAULT 'open',
            investigation_type TEXT,
            scope_json        {json_type},
            conclusion        TEXT,
            conclusion_json   {json_type},
            priority          TEXT DEFAULT 'normal',
            source            TEXT DEFAULT 'user',
            parent_id         TEXT,
            created_at        {ts_type} DEFAULT {now_expr},
            updated_at        {ts_type} DEFAULT {now_expr},
            concluded_at      {ts_type}
        )
    """))

    if is_sqlite:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_inv_user_status "
            "ON investigations(user_id, status, updated_at)"
        ))
    else:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_inv_user_status "
            "ON investigations(user_id, status, updated_at DESC)"
        ))

    # ── findings ────────────────────────────────────────────────────
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS findings (
            finding_id             TEXT PRIMARY KEY,
            investigation_id       TEXT,
            user_id                TEXT NOT NULL,
            region                 TEXT NOT NULL DEFAULT 'us',
            finding_type           TEXT NOT NULL,
            severity               TEXT NOT NULL DEFAULT 'info',
            title                  TEXT NOT NULL,
            description            TEXT,
            symbols                TEXT,
            drivers_json           {json_type},
            evidence_json          {json_type},
            next_investigations_json {json_type},
            status                 TEXT DEFAULT 'active',
            superseded_by          TEXT,
            created_at             {ts_type} DEFAULT {now_expr},
            updated_at             {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_find_user_status "
            "ON findings(user_id, status, severity, updated_at)"
        ))
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_find_inv "
            "ON findings(investigation_id, created_at)"
        ))
    else:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_find_user_status "
            "ON findings(user_id, status, severity, updated_at DESC)"
        ))
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_find_inv "
            "ON findings(investigation_id, created_at DESC)"
        ))

    # ── analysis_runs ───────────────────────────────────────────────
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS analysis_runs (
            run_id             TEXT PRIMARY KEY,
            investigation_id   TEXT,
            user_id            TEXT NOT NULL,
            region             TEXT NOT NULL DEFAULT 'us',
            tool_name          TEXT NOT NULL,
            input_json         {json_type},
            output_json        {json_type},
            status             TEXT NOT NULL DEFAULT 'completed',
            duration_ms        INTEGER,
            findings_extracted INTEGER DEFAULT 0,
            error              TEXT,
            created_at         {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_arun_inv "
            "ON analysis_runs(investigation_id, created_at)"
        ))
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_arun_user "
            "ON analysis_runs(user_id, tool_name, created_at)"
        ))
    else:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_arun_inv "
            "ON analysis_runs(investigation_id, created_at DESC)"
        ))
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_arun_user "
            "ON analysis_runs(user_id, tool_name, created_at DESC)"
        ))

    # ── change_sets ─────────────────────────────────────────────────
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS change_sets (
            change_set_id      TEXT PRIMARY KEY,
            investigation_id   TEXT,
            user_id            TEXT NOT NULL,
            region             TEXT NOT NULL DEFAULT 'us',
            title              TEXT,
            changes_json       {json_type} NOT NULL,
            before_json        {json_type},
            after_json         {json_type},
            impact_json        {json_type},
            status             TEXT DEFAULT 'draft',
            created_at         {ts_type} DEFAULT {now_expr},
            updated_at         {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_cs_user "
            "ON change_sets(user_id, status, updated_at)"
        ))
    else:
        _safe(conn, (
            "CREATE INDEX IF NOT EXISTS ix_cs_user "
            "ON change_sets(user_id, status, updated_at DESC)"
        ))

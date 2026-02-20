from __future__ import annotations

from sqlalchemy import text


def _sqlite_has_column(conn, table: str, column: str) -> bool:
    rows = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
    return any(str(r.get("name") or "").lower() == column.lower() for r in rows)


def _safe_add_column(conn, table: str, ddl: str) -> None:
    try:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"

    if is_sqlite:
        if not _sqlite_has_column(conn, "engine_run_state", "worker_id"):
            _safe_add_column(conn, "engine_run_state", "worker_id TEXT")
        if not _sqlite_has_column(conn, "engine_run_state", "lease_expires_at"):
            _safe_add_column(conn, "engine_run_state", "lease_expires_at TEXT")
        if not _sqlite_has_column(conn, "engine_run_state", "last_heartbeat_at"):
            _safe_add_column(conn, "engine_run_state", "last_heartbeat_at TEXT")
        if not _sqlite_has_column(conn, "engine_run_state", "idempotency_key"):
            _safe_add_column(conn, "engine_run_state", "idempotency_key TEXT")
    else:
        conn.execute(text("ALTER TABLE engine_run_state ADD COLUMN IF NOT EXISTS worker_id TEXT"))
        conn.execute(text("ALTER TABLE engine_run_state ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ"))
        conn.execute(text("ALTER TABLE engine_run_state ADD COLUMN IF NOT EXISTS last_heartbeat_at TIMESTAMPTZ"))
        conn.execute(text("ALTER TABLE engine_run_state ADD COLUMN IF NOT EXISTS idempotency_key TEXT"))

    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_engine_run_state_status_updated
            ON engine_run_state (status, updated_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_engine_run_state_job_status_created
            ON engine_run_state (job_name, status, created_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_engine_run_state_lease_expires
            ON engine_run_state (lease_expires_at)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_engine_run_state_idempotency
            ON engine_run_state (job_name, idempotency_key)
            """
        )
    )

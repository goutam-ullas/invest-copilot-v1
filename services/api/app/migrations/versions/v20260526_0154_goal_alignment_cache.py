from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Cross-process L2 cache for goal_alignment Haiku scores.

    The in-memory cache in goal_alignment.py is per-process; with the app
    running uvicorn --workers 2 across 2 machines (4 processes) plus frequent
    restarts, the same (user_id, symbol, run_key) was re-scored on nearly every
    Opportunities computation — a sustained ~1-2 Haiku calls/sec leak. This
    table makes the score shared across all processes and durable across
    restarts: a row is keyed by (user_id, symbol, run_key) where run_key is the
    LA row's run_ts, so a fresh LA verdict naturally invalidates the entry."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS goal_alignment_cache (
          user_id    TEXT NOT NULL,
          symbol     TEXT NOT NULL,
          run_key    TEXT NOT NULL DEFAULT '',
          score      REAL,
          aligned    {bool_type},
          rationale  TEXT,
          model      TEXT,
          created_at {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (user_id, symbol, run_key)
        )
    """))
    # TTL sweep support (created_at) for a periodic cleanup of stale rows.
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_goal_alignment_cache_created "
        "ON goal_alignment_cache(created_at)"
    ))

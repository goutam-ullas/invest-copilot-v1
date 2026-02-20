from __future__ import annotations

from sqlalchemy import text


DEFAULT_USER_ID = "default"


def _safe(conn, sql: str, params: dict | None = None) -> None:
    try:
        # Use a savepoint so "best-effort" statements do not abort the outer tx.
        with conn.begin_nested():
            conn.execute(text(sql), params or {})
    except Exception:
        # Keep migration resilient across slightly different local schemas.
        pass


def upgrade(conn) -> None:
    tables = [
        "screener_config",
        "screener_runs",
        "screen_results",
        "screen_scores",
        "analyst_rankings",
        "analyst_research",
        "analyst_config",
    ]
    for table in tables:
        _safe(conn, f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS user_id TEXT")
        _safe(
            conn,
            f"UPDATE {table} SET user_id = :uid WHERE user_id IS NULL OR user_id = ''",
            {"uid": DEFAULT_USER_ID},
        )

    # Helpful lookup indexes for per-user reads.
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_screener_runs_user_region_started ON screener_runs(user_id, region, started_at DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_screen_results_user_region_run ON screen_results(user_id, region, run_ts DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_screen_scores_user_region_run ON screen_scores(user_id, region, run_ts DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_analyst_rankings_user_region_run ON analyst_rankings(user_id, region, run_ts DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_analyst_research_user_region_run ON analyst_research(user_id, region, run_ts DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS idx_analyst_config_user ON analyst_config(user_id)")

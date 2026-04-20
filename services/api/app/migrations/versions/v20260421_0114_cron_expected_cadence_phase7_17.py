"""Phase 7.17a — seed `cron_expected_cadence` for screener / orchestrated_refresh /
universe_scoring.

These three jobs previously ran via direct scheduler calls (not via the durable
queue) so they never landed in `engine_run_state`. As of Phase 7.17a they're
wrapped in `queue.submit(...)` with the canonical job_names below; this migration
seeds the expected cadence so `/engines/ops/stale-jobs` + the dashboard's
critical-pipelines tile can flag staleness instead of showing "unknown".
"""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    nested = conn.begin_nested()
    try:
        conn.execute(text(sql))
        nested.commit()
    except Exception:
        nested.rollback()


def upgrade(conn) -> None:
    seeds = [
        # job_name                           max_h  critical  description
        ("screener.scheduled",                 48, True,  "Hybrid screener (daily 02:00 UTC)"),
        ("orchestrated_refresh.scheduled",      1, True,  "Covered-universe refresh (every 15 min)"),
        ("universe_scoring.scheduled",         48, True,  "Deterministic universe scorer (daily 02:30 UTC)"),
    ]
    for job_name, max_h, crit, desc in seeds:
        if conn.engine.dialect.name == "sqlite":
            _safe(conn, f"""
                INSERT OR REPLACE INTO cron_expected_cadence
                  (job_name, region, max_age_hours, is_critical, description)
                VALUES
                  ('{job_name}', 'us', {max_h}, {1 if crit else 0}, '{desc.replace("'", "''")}')
            """)
        else:
            _safe(conn, f"""
                INSERT INTO cron_expected_cadence
                  (job_name, region, max_age_hours, is_critical, description)
                VALUES
                  ('{job_name}', 'us', {max_h}, {'TRUE' if crit else 'FALSE'}, '{desc.replace("'", "''")}')
                ON CONFLICT (job_name, region) DO UPDATE SET
                  max_age_hours = EXCLUDED.max_age_hours,
                  is_critical = EXCLUDED.is_critical,
                  description = EXCLUDED.description,
                  updated_at = CURRENT_TIMESTAMP
            """)


def downgrade(conn) -> None:
    return

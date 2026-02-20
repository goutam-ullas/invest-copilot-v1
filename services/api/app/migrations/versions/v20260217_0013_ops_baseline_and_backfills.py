from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    json_type = "TEXT" if is_sqlite else "JSONB"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS ops_baseline_snapshots (
              baseline_id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL,
              notes TEXT NULL,
              summary_json {json_type} NULL,
              tunables_json {json_type} NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_ops_baseline_snapshots_scope_time
            ON ops_baseline_snapshots (user_id, region, created_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS doc_object_store_backfill_runs (
              run_ts {ts_type} PRIMARY KEY,
              status TEXT NOT NULL,
              processed INTEGER NOT NULL DEFAULT 0,
              uploaded INTEGER NOT NULL DEFAULT 0,
              skipped INTEGER NOT NULL DEFAULT 0,
              failed INTEGER NOT NULL DEFAULT 0,
              error TEXT NULL,
              breakdown_json {json_type} NULL,
              started_at {ts_type} NULL,
              completed_at {ts_type} NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS analyst_packets_backfill_runs (
              run_ts {ts_type} PRIMARY KEY,
              status TEXT NOT NULL,
              processed INTEGER NOT NULL DEFAULT 0,
              upserted INTEGER NOT NULL DEFAULT 0,
              skipped INTEGER NOT NULL DEFAULT 0,
              failed INTEGER NOT NULL DEFAULT 0,
              filter_user_id TEXT NULL,
              filter_region TEXT NULL,
              error TEXT NULL,
              breakdown_json {json_type} NULL,
              started_at {ts_type} NULL,
              completed_at {ts_type} NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

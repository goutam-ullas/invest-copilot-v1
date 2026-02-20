from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    bool_false = "0" if is_sqlite else "FALSE"
    bool_true = "1" if is_sqlite else "TRUE"
    json_type = "TEXT" if is_sqlite else "JSONB"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS analyst_config (
              id INTEGER PRIMARY KEY,
              min_evidence_docs INTEGER,
              evidence_max_docs INTEGER,
              evidence_excerpt_chars INTEGER,
              facts_enabled {bool_type},
              facts_max_periods INTEGER,
              facts_min_points INTEGER,
              facts_target_unit TEXT,
              facts_require_unit {bool_type},
              llm_disabled {bool_type},
              updated_at {ts_type} DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS doc_ingestion_control (
              id INTEGER PRIMARY KEY,
              enabled {bool_type} NOT NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS engine_run_state (
              run_id TEXT PRIMARY KEY,
              job_name TEXT NOT NULL,
              status TEXT NOT NULL,
              attempt_count INTEGER NOT NULL DEFAULT 0,
              max_attempts INTEGER NOT NULL DEFAULT 1,
              retryable {bool_type} NOT NULL DEFAULT {bool_false},
              last_error TEXT,
              payload_json {json_type},
              result_json {json_type},
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              started_at {ts_type},
              finished_at {ts_type},
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    conn.execute(
        text(
            f"""
            INSERT INTO doc_ingestion_control (id, enabled)
            VALUES (1, {bool_true})
            ON CONFLICT (id) DO NOTHING
            """
        )
    )

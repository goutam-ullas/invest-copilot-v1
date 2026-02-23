from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    json_type = "TEXT" if is_sqlite else "JSONB"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    bool_default_false = "0" if is_sqlite else "FALSE"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS evaluation_outcomes_pit (
              recommendation_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              user_id TEXT NOT NULL,
              symbol TEXT NOT NULL,
              action TEXT NOT NULL,
              risk_profile TEXT NULL,
              horizon_years INTEGER NULL,
              horizon_days INTEGER NOT NULL,
              segment TEXT NOT NULL,
              created_at {ts_type} NOT NULL,
              exit_target_ts {ts_type} NOT NULL,
              entry_ts {ts_type} NULL,
              exit_ts {ts_type} NULL,
              entry_px DOUBLE PRECISION NULL,
              exit_px DOUBLE PRECISION NULL,
              realized_return DOUBLE PRECISION NULL,
              outcome_success {bool_type} NULL,
              outcome_matured {bool_type} NOT NULL DEFAULT {bool_default_false},
              outcome_proxy {bool_type} NOT NULL DEFAULT {bool_default_false},
              confidence DOUBLE PRECISION NULL,
              confidence_model_version TEXT NULL,
              source TEXT NOT NULL DEFAULT 'materializer_v1',
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_eval_outcomes_pit_region_matured_time
            ON evaluation_outcomes_pit (region, outcome_matured, created_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_eval_outcomes_pit_region_segment_time
            ON evaluation_outcomes_pit (region, segment, created_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_eval_outcomes_pit_region_symbol_time
            ON evaluation_outcomes_pit (region, symbol, created_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS evaluation_outcomes_pit_runs (
              run_id TEXT PRIMARY KEY,
              region TEXT NOT NULL DEFAULT 'us',
              status TEXT NOT NULL,
              config_json {json_type} NULL,
              summary_json {json_type} NULL,
              error TEXT NULL,
              created_at {ts_type} NOT NULL DEFAULT {now_expr},
              started_at {ts_type} NULL,
              completed_at {ts_type} NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_eval_outcomes_pit_runs_region_time
            ON evaluation_outcomes_pit_runs (region, created_at DESC)
            """
        )
    )

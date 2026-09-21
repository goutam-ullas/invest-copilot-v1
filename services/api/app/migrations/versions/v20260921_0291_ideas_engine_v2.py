"""Cheap ideas engine v2: cached candidate runs and user feedback.

The Lead Analyst pipeline produces full reads. These tables are deliberately
upstream of that expensive path: deterministic, screen-results-backed ideas
that can be shown cheaply and promoted to a full read only after user intent.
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
    id_type = "TEXT"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS idea_runs (
          run_id                 {id_type} PRIMARY KEY,
          user_id                TEXT,
          region                 TEXT NOT NULL DEFAULT 'us',
          model_version          TEXT NOT NULL,
          source_screener_run_ts {ts_type},
          generated_at           {ts_type} DEFAULT {now_expr},
          universe_count         INTEGER NOT NULL DEFAULT 0,
          candidate_count        INTEGER NOT NULL DEFAULT 0,
          passed_count           INTEGER NOT NULL DEFAULT 0,
          meta_json              {json_type}
        )
    """))
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_idea_runs_user_region_generated ON idea_runs(user_id, region, generated_at DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_idea_runs_region_generated ON idea_runs(region, generated_at DESC)")

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS idea_candidates (
          run_id                 TEXT NOT NULL,
          user_id                TEXT,
          region                 TEXT NOT NULL DEFAULT 'us',
          rank                   INTEGER NOT NULL,
          symbol                 TEXT NOT NULL,
          name                   TEXT,
          sector                 TEXT,
          industry               TEXT,
          channel                TEXT NOT NULL,
          idea_score             REAL NOT NULL,
          score_breakdown_json   {json_type},
          reason_codes_json      {json_type},
          caveat                 TEXT,
          freshness_json         {json_type},
          feature_snapshot_json  {json_type},
          gate_status            TEXT NOT NULL DEFAULT 'pass',
          gate_reasons_json      {json_type},
          has_full_read          INTEGER NOT NULL DEFAULT 0,
          created_at             {ts_type} DEFAULT {now_expr},
          PRIMARY KEY (run_id, symbol)
        )
    """))
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_idea_candidates_run_rank ON idea_candidates(run_id, rank)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_idea_candidates_symbol_created ON idea_candidates(symbol, created_at DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_idea_candidates_channel_score ON idea_candidates(channel, idea_score DESC)")

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS idea_user_feedback (
          id                     {"INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGINT PRIMARY KEY GENERATED ALWAYS AS IDENTITY"},
          user_id                TEXT,
          region                 TEXT NOT NULL DEFAULT 'us',
          symbol                 TEXT NOT NULL,
          action                 TEXT NOT NULL,
          channel                TEXT,
          run_id                 TEXT,
          context_json           {json_type},
          created_at             {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_idea_feedback_user_symbol ON idea_user_feedback(user_id, symbol, created_at DESC)")
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_idea_feedback_action ON idea_user_feedback(action, created_at DESC)")

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS idea_backtest_results (
          id                     {"INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "BIGINT PRIMARY KEY GENERATED ALWAYS AS IDENTITY"},
          model_version          TEXT NOT NULL,
          region                 TEXT NOT NULL DEFAULT 'us',
          channel                TEXT,
          horizon_days           INTEGER NOT NULL,
          cohort_start           {ts_type},
          cohort_end             {ts_type},
          n_candidates           INTEGER NOT NULL DEFAULT 0,
          median_return_pct      REAL,
          mean_return_pct        REAL,
          benchmark_return_pct   REAL,
          hit_rate_pct           REAL,
          result_json            {json_type},
          created_at             {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(conn, "CREATE INDEX IF NOT EXISTS ix_idea_backtest_model_channel ON idea_backtest_results(model_version, channel, horizon_days, created_at DESC)")

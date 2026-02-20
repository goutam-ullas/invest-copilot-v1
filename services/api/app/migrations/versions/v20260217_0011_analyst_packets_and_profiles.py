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
            CREATE TABLE IF NOT EXISTS analyst_user_profiles (
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              screener_methodology TEXT NOT NULL DEFAULT 'balanced',
              valuation_methodology TEXT NOT NULL DEFAULT 'blended',
              methodology_visibility TEXT NOT NULL DEFAULT 'standard',
              risk_profile TEXT NULL,
              source TEXT NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr},
              PRIMARY KEY (user_id, region)
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_analyst_user_profiles_updated
            ON analyst_user_profiles (updated_at DESC)
            """
        )
    )

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS analyst_analysis_packets (
              packet_id TEXT PRIMARY KEY,
              run_ts {ts_type} NOT NULL,
              screener_run_ts {ts_type} NULL,
              symbol TEXT NOT NULL,
              user_id TEXT NOT NULL,
              region TEXT NOT NULL DEFAULT 'us',
              view TEXT NULL,
              conviction INTEGER NULL,
              score DOUBLE PRECISION NULL,
              thesis TEXT NULL,
              risks TEXT NULL,
              why_now TEXT NULL,
              checklist_json {json_type} NULL,
              evidence_ids {json_type} NULL,
              price_snapshot {json_type} NULL,
              target_range {json_type} NULL,
              upside_pct DOUBLE PRECISION NULL,
              updated_at {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_analyst_analysis_packets_scope
            ON analyst_analysis_packets (run_ts, symbol, user_id, region)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_analyst_analysis_packets_symbol_updated
            ON analyst_analysis_packets (symbol, updated_at DESC)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_analyst_analysis_packets_user_region_updated
            ON analyst_analysis_packets (user_id, region, updated_at DESC)
            """
        )
    )

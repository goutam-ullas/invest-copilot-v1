"""Canonical stores for account-independent fund measurement and calibration evidence."""
from __future__ import annotations

from sqlalchemy import inspect, text


def upgrade(conn) -> None:
    sqlite = conn.engine.dialect.name == "sqlite"
    numeric = "REAL" if sqlite else "DOUBLE PRECISION"
    timestamp = "TEXT" if sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if sqlite else "JSONB"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_measurement_series (
          measurement_profile_id TEXT NOT NULL,
          series_id TEXT NOT NULL,
          observation_date TEXT NOT NULL,
          value {numeric} NOT NULL,
          value_type TEXT NOT NULL,
          currency TEXT NOT NULL,
          source_provider TEXT NOT NULL,
          source_vintage TEXT NOT NULL,
          available_at {timestamp} NOT NULL,
          methodology_version TEXT NOT NULL,
          content_hash TEXT NOT NULL,
          PRIMARY KEY (measurement_profile_id, series_id, observation_date, available_at)
        )
    """))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_inflation_vintages (
          measurement_profile_id TEXT NOT NULL,
          geography_code TEXT NOT NULL,
          series_id TEXT NOT NULL,
          observation_month TEXT NOT NULL,
          value {numeric} NOT NULL,
          release_type TEXT NOT NULL,
          published_at {timestamp} NOT NULL,
          source_vintage TEXT NOT NULL,
          content_hash TEXT NOT NULL,
          PRIMARY KEY (measurement_profile_id, geography_code, series_id, observation_month, release_type)
        )
    """))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_cost_assumptions (
          owner_profile_id TEXT NOT NULL,
          instrument_id TEXT NOT NULL,
          component TEXT NOT NULL,
          asof_date TEXT NOT NULL,
          value {numeric} NOT NULL,
          unit TEXT NOT NULL,
          source TEXT NOT NULL,
          model_version TEXT NOT NULL,
          evidence_hash TEXT NOT NULL,
          application_rule TEXT NOT NULL DEFAULT 'unresolved',
          evidence_status TEXT NOT NULL DEFAULT 'unresolved',
          PRIMARY KEY (owner_profile_id, instrument_id, component, asof_date, model_version)
        )
    """))
    cost_columns = {
        str(column["name"]) for column in inspect(conn).get_columns("fund_cost_assumptions")
    }
    if "application_rule" not in cost_columns:
        conn.execute(text(
            "ALTER TABLE fund_cost_assumptions ADD COLUMN application_rule TEXT NOT NULL DEFAULT 'unresolved'"
        ))
    if "evidence_status" not in cost_columns:
        conn.execute(text(
            "ALTER TABLE fund_cost_assumptions ADD COLUMN evidence_status TEXT NOT NULL DEFAULT 'unresolved'"
        ))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_macro_source_vintages (
          research_profile_id TEXT NOT NULL,
          source_registry_hash TEXT NOT NULL,
          source_id TEXT NOT NULL,
          series_id TEXT NOT NULL,
          observation_date TEXT NOT NULL,
          available_at {timestamp} NOT NULL,
          retrieved_at {timestamp} NOT NULL,
          release_id TEXT NOT NULL,
          revision_id TEXT NOT NULL,
          value {numeric} NOT NULL,
          source_payload_hash TEXT NOT NULL,
          PRIMARY KEY (research_profile_id, source_id, series_id, observation_date, revision_id)
        )
    """))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_scenario_calibrations (
          research_profile_id TEXT NOT NULL,
          calibration_version TEXT NOT NULL,
          scenario_registry_hash TEXT NOT NULL,
          factor_id TEXT NOT NULL,
          unit TEXT NOT NULL,
          sample_start TEXT,
          sample_end TEXT,
          sample_count INTEGER NOT NULL,
          method TEXT NOT NULL,
          quantiles {json_type} NOT NULL,
          source_content_hash TEXT NOT NULL,
          point_in_time_verified INTEGER NOT NULL DEFAULT 0,
          created_at {timestamp} NOT NULL,
          PRIMARY KEY (research_profile_id, calibration_version, factor_id)
        )
    """))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_account_independent_runs (
          research_profile_id TEXT NOT NULL,
          asof_date TEXT NOT NULL,
          run_version TEXT NOT NULL,
          content_hash TEXT NOT NULL,
          result_json {json_type} NOT NULL,
          created_at {timestamp} NOT NULL,
          PRIMARY KEY (research_profile_id, asof_date, run_version)
        )
    """))


def downgrade(conn) -> None:
    return None

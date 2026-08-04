"""Canonical owner-scoped scenario-result evidence store."""

from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    sqlite = conn.engine.dialect.name == "sqlite"
    numeric = "REAL" if sqlite else "DOUBLE PRECISION"
    timestamp = "TEXT" if sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if sqlite else "JSONB"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS fund_scenario_results (
          user_id TEXT NOT NULL,
          owner_profile_id TEXT NOT NULL,
          account_scope_hash TEXT NOT NULL,
          asof_date TEXT NOT NULL,
          scenario_id TEXT NOT NULL,
          position_snapshot_id TEXT NOT NULL,
          position_snapshot_hash TEXT NOT NULL,
          model_version TEXT NOT NULL,
          model_content_hash TEXT NOT NULL,
          scenario_registry_hash TEXT NOT NULL,
          policy_currency TEXT NOT NULL,
          sleeve_taxonomy_hash TEXT NOT NULL,
          nav {numeric} NOT NULL,
          portfolio_loss_pct {numeric} NOT NULL,
          portfolio_loss_amount {numeric} NOT NULL,
          sleeve_loss_contributions_pct {json_type} NOT NULL,
          largest_position_loss_pct {numeric} NOT NULL,
          expected_shortfall_97_5_pct {numeric} NOT NULL,
          forecast_volatility_pct {numeric} NOT NULL,
          liquid_assets_after_stress_pct {numeric} NOT NULL,
          days_to_liquidate_95_pct {numeric} NOT NULL,
          evidence_hash TEXT NOT NULL,
          generated_at {timestamp} NOT NULL,
          PRIMARY KEY (
            user_id, owner_profile_id, account_scope_hash, asof_date,
            scenario_id, position_snapshot_id, position_snapshot_hash,
            model_version, model_content_hash
          )
        )
    """))


def downgrade(conn) -> None:
    return None

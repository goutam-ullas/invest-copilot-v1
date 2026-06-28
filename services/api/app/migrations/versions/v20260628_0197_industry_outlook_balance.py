# app/migrations/versions/v20260628_0197_industry_outlook_balance.py
"""Add the forward demand/supply-balance fields to industry_outlook.

Phase 2 of the real-economy depth program (2026-06-28). Deepens the per-industry
view from cycle/demand-growth labels into a real demand→supply→balance→pricing→
margin chain plus a variant-vs-consensus claim. All additive + nullable, so the
existing pipeline + older rows are unaffected.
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
    json_type = "TEXT" if is_sqlite else "JSONB"

    # demand_drivers_json: [{indicator, current_value, direction, contribution, rationale}]
    _safe(conn, f"ALTER TABLE industry_outlook ADD COLUMN demand_drivers_json {json_type}")
    # supply_response: tightening | balanced | loosening
    _safe(conn, "ALTER TABLE industry_outlook ADD COLUMN supply_response TEXT")
    # demand_supply_balance: REAL in [-1, +1] (+ = demand-favoring / short)
    _safe(conn, "ALTER TABLE industry_outlook ADD COLUMN demand_supply_balance REAL")
    # pricing_power: strong | neutral | weak
    _safe(conn, "ALTER TABLE industry_outlook ADD COLUMN pricing_power TEXT")
    # margin_direction: expanding | stable | compressing
    _safe(conn, "ALTER TABLE industry_outlook ADD COLUMN margin_direction TEXT")
    # variant_vs_consensus_json: {has_variant, claim, evidence}
    _safe(conn, f"ALTER TABLE industry_outlook ADD COLUMN variant_vs_consensus_json {json_type}")

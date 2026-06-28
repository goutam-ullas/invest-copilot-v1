# app/migrations/versions/v20260628_0199_industry_margin_composition.py
"""Add the margin-composition bridge to industry_outlook.

Phase 7 of the real-economy depth program (2026-06-28). Parallel to Phase 6's
demand_composition: decomposes the industry's `margin_direction` into a named
price/cost/mix BRIDGE (each leg with a contribution in bps + the mechanism),
and grounds `pricing_power` in a competitive basis (concentration / switching
costs / entrant threat). Competition enters here as the *mechanism* behind the
price leg — not a separate engine. Additive + nullable.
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

    # margin_composition_json:
    #   {bridge: [{driver, contribution_bps, direction, mechanism, competitive_basis}],
    #    pricing_power_basis, variant_vs_consensus}
    _safe(conn, f"ALTER TABLE industry_outlook ADD COLUMN margin_composition_json {json_type}")

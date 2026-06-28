# app/migrations/versions/v20260628_0198_industry_demand_composition.py
"""Add the demand-composition decomposition to industry_outlook.

Phase 6 of the real-economy depth program (2026-06-28). Phase 2 gave the
industry a headline demand number + a balance/variant; this adds the
*named-driver attribution* behind that number — the headline demand
decomposed into 2-4 named END-MARKETS (e.g. semis → "AI/HBM" vs
"consumer/PC" vs "auto/industrial"), each with an approximate share,
its own growth, a trend, and (when the Street mis-weights it) a
consensus_gap. Makes "+14% fab output" causal rather than a bare
aggregate. Additive + nullable — older rows + the existing pipeline are
unaffected.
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

    # demand_composition_json:
    #   {headline_growth, components: [{name, share_pct, growth, trend, consensus_gap}], swing_factor}
    _safe(conn, f"ALTER TABLE industry_outlook ADD COLUMN demand_composition_json {json_type}")

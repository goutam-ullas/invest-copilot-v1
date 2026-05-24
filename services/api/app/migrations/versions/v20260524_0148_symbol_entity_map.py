from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Phase 3 — ticker → external-entity id map for the independent-data
    engines (regulatory_engine, alt_demand_engine). Resolves a symbol to the
    names/ids each external source matches on (FDA sponsor, USASpending
    recipient, USPTO assignee, Wikipedia title, GitHub org, app-store id).
    Seeded by fuzzy-match from company name + curated overrides."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS symbol_entity_map (
          id                   {pk},
          symbol               TEXT NOT NULL,
          region               TEXT NOT NULL DEFAULT 'us',
          company_name         TEXT,
          fda_sponsor_names    {json_type},   -- list[str] of applicant/sponsor name variants
          usaspending_recipient TEXT,
          uspto_assignee       TEXT,
          wikipedia_title      TEXT,
          github_org           TEXT,
          appstore_id          TEXT,
          match_confidence     REAL,          -- 0..1
          source               TEXT,          -- 'auto' | 'override'
          updated_at           {ts_type} DEFAULT {now_expr},
          created_at           {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_symbol_entity_map_sym "
        "ON symbol_entity_map(symbol, region)"
    ))

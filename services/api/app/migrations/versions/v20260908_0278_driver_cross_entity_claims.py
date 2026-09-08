# app/migrations/versions/v20260908_0278_driver_cross_entity_claims.py
"""Cross-entity claims (non-filing inputs, tier 1): what a company's customers
and suppliers state in THEIR filings and releases about capex, commitments,
backlog and capacity, read once per counterparty document and typed into the
supplier's claim set."""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_cross_entity_claims (
          id           INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          counterparty TEXT NOT NULL,
          region       TEXT NOT NULL DEFAULT 'us',
          source       TEXT NOT NULL,
          source_ref   TEXT NOT NULL,
          filed        TEXT,
          url          TEXT,
          kind         TEXT NOT NULL,
          title        TEXT NOT NULL,
          description  TEXT,
          quote        TEXT,
          direction    TEXT,
          quantified   {bool_type},
          is_guidance  {bool_type},
          model        TEXT,
          extracted_at {ts_type} DEFAULT {now_expr},
          UNIQUE (counterparty, region, source_ref, title)
        )
    """))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_dcec_cp ON driver_cross_entity_claims(counterparty, region, filed)"))

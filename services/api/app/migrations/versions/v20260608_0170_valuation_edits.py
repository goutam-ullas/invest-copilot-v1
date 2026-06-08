"""Valuation edits — persist a user's reworked valuation per (user, symbol).

When a user reweights methods, reshapes scenario odds, or edits DCF assumptions
on a stock, those edits were ephemeral (lost on reload). This stores them so
their model survives — and can be re-served + exported. One row per
(user_id, symbol, region); the engine upserts.
"""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk_suffix = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS valuation_edits (
          id                 INTEGER PRIMARY KEY {pk_suffix},
          user_id            TEXT NOT NULL,
          symbol             TEXT NOT NULL,
          region             TEXT NOT NULL DEFAULT 'us',
          assumptions_json   {json_type},
          method_weights     {json_type},
          probabilities      {json_type},
          updated_at         {ts_type} DEFAULT {now_expr}
        )
    """))

    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_valuation_edits_user_symbol "
        "ON valuation_edits(user_id, symbol, region)"
    ))

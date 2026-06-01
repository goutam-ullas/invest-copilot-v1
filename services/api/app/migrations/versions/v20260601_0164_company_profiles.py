"""company_profiles — cached company business descriptions.

A lightweight per-symbol cache of company profile data (business description,
sector, industry, CEO, website, employees, market cap) sourced from FMP
`/stable/profile`. Read by company_profile.fetch_company_profile and surfaced
in the frontend "what is this company" hover explainer on Opportunity cards.

One row per (symbol, region); the engine upserts on refresh.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    pk = "AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS company_profiles (
          id           INTEGER PRIMARY KEY {pk},
          symbol       TEXT NOT NULL,
          region       TEXT NOT NULL DEFAULT 'us',
          name         TEXT,
          description  TEXT,
          sector       TEXT,
          industry     TEXT,
          ceo          TEXT,
          website      TEXT,
          country      TEXT,
          employees    INTEGER,
          market_cap   REAL,
          image_url    TEXT,
          source       TEXT,
          created_at   {ts_type} DEFAULT {now_expr},
          updated_at   {ts_type} DEFAULT {now_expr}
        )
    """))

    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_company_profiles_key "
        "ON company_profiles(symbol, region)"
    ))

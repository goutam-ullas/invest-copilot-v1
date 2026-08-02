# app/migrations/versions/v20260802_0236_spac_trust_events.py
"""SPAC IPO terms extracted from 424B4 prospectuses — the PIT table for trust arb.

WHY THIS STRATEGY IS DIFFERENT FROM THE ONE THAT JUST FAILED. The small-cap merger scout refuted the
premise that capacity-constrained situations are systematically underpriced: small deals earn the
widest spread and break so much more that the Sharpe ordering inverts. Merger arb's downside is a
PROBABILISTIC deal break.

A SPAC's downside is not. Money sits in a trust, and a holder can redeem at trust value per share at
the deal vote or an extension. The floor is CONTRACTUAL, so "smaller ⇒ riskier" does not transfer —
which is why this is the one Phase-4 mechanism the scout leaves untouched, and the only remaining
test of whether the quadrant exists at all.

`trust_per_share` is therefore the load-bearing field. Everything else is context; if that number is
wrong the strategy is measuring a floor that does not exist.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    ts = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS spac_trust_events (
          id                {pk},
          symbol            TEXT,
          cik               TEXT,
          company           TEXT,
          region            TEXT NOT NULL DEFAULT 'us',
          ipo_date          TEXT,
          filing_date       TEXT,
          -- the load-bearing field: the contractual redemption floor per share
          trust_per_share   REAL,
          unit_price        REAL,
          units_offered     REAL,
          deadline_months   REAL,
          source_form       TEXT,
          source_accession  TEXT,
          created_at        {ts} DEFAULT {now}
        )
    """))
    # One row per filing. A re-crawl must UPDATE, never append: duplicated IPO terms would
    # double-count a SPAC in any book built from this table.
    conn.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_spac_trust_acc "
        "ON spac_trust_events(source_accession)"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_spac_trust_sym ON spac_trust_events(symbol, ipo_date)"))

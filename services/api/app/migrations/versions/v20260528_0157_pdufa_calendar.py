from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Tier B1.c — PDUFA calendar (FDA prescription drug user fee act
    decision dates). Pairs with B2's clinical_trial_signals to complete the
    pharma catalyst picture: ClinicalTrials.gov tells us about ACTIVE
    studies, PDUFA tells us when the FDA will RULE on already-filed NDAs/
    BLAs. Together they cover the binary catalyst calendar for pharma.

    UNIQUE(drug_name, pdufa_date) deduplicates across weekly scrape
    re-runs. Symbol matching happens at fetch time (one PDUFA row matches
    one or more symbols via entity resolution / sponsor mapping)."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    date_type = "TEXT" if is_sqlite else "DATE"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS pdufa_calendar (
          id            {pk},
          region        TEXT NOT NULL DEFAULT 'us',
          drug_name     TEXT NOT NULL,
          sponsor_name  TEXT,
          indication    TEXT,
          drug_type     TEXT,                 -- NDA / BLA / sNDA / sBLA / etc.
          pdufa_date    {date_type},
          source_url    TEXT,
          source_site   TEXT NOT NULL,        -- e.g. "BioPharmCatalyst"
          run_ts        {ts_type} DEFAULT {now_expr},
          created_at    {ts_type} DEFAULT {now_expr},
          UNIQUE(drug_name, pdufa_date)
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_pdufa_calendar_sponsor "
            "ON pdufa_calendar(sponsor_name, pdufa_date)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_pdufa_calendar_date "
            "ON pdufa_calendar(pdufa_date)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_pdufa_calendar_sponsor "
            "ON pdufa_calendar(sponsor_name, pdufa_date)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_pdufa_calendar_date "
            "ON pdufa_calendar(pdufa_date DESC)"
        ))

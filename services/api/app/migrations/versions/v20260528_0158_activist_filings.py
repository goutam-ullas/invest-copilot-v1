from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Tier B2.a — activist investor 13D / 13D-A monitoring.

    Schedule 13D is filed when an investor crosses 5% ownership WITH intent
    to influence (vs the passive 13G). Each 13D often has the activist's
    letter attached as Exhibit. Knowing an Elliott / Starboard / ValueAct
    letter dropped TODAY vs reading about it in tomorrow's WSJ is alpha.

    UNIQUE(accession_no) dedups across daily scrape re-runs of the EDGAR
    full-text search. One row per (filing, subject-symbol)."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    date_type = "TEXT" if is_sqlite else "DATE"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS activist_filings (
          id              {pk},
          symbol          TEXT NOT NULL,        -- subject issuer ticker
          region          TEXT NOT NULL DEFAULT 'us',
          filer_name      TEXT NOT NULL,        -- e.g. "Elliott Investment Management"
          filer_cik       TEXT,
          form_type       TEXT NOT NULL,        -- "SC 13D" | "SC 13D/A"
          accession_no    TEXT NOT NULL,        -- EDGAR accession id; primary dedup key
          filing_date     {date_type},
          report_date     {date_type},          -- "as of" date the filing reports on
          subject_cik     TEXT,                 -- target issuer CIK
          has_exhibit     INTEGER,              -- 1 when the filing has an attached letter exhibit
          letter_excerpt  TEXT,                 -- first 1500 chars of the letter (if extracted)
          source_url      TEXT,                 -- canonical EDGAR filing URL
          extras          {json_type},
          run_ts          {ts_type} DEFAULT {now_expr},
          created_at      {ts_type} DEFAULT {now_expr},
          UNIQUE(accession_no, symbol)
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_activist_filings_sym "
            "ON activist_filings(symbol, filing_date)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_activist_filings_filer "
            "ON activist_filings(filer_name, filing_date)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_activist_filings_sym "
            "ON activist_filings(symbol, filing_date DESC)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_activist_filings_filer "
            "ON activist_filings(filer_name, filing_date DESC)"
        ))

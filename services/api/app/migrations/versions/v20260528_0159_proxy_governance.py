from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Tier B2.b — DEF 14A proxy statement governance signals.

    Persists per-symbol governance + executive-comp + voting-record
    extracts pulled from the most recent annual DEF 14A. Refreshed weekly
    by job_proxy_governance_refresh so the Lead Analyst reads a cached
    row (no per-analysis EDGAR call or Haiku spend).

    Schema choices:
      - One row per (symbol, accession_no) — DEF 14A is annual, so this
        is effectively one row per symbol per fiscal year.
      - JSONB fields for variable-length lists (shareholder proposals,
        anti-takeover provisions, governance red flags) so the LA can
        cite specifics in its variant_perception narrative.
      - Numeric scalars (board_independence_pct, ceo_pay_ratio,
        say_on_pay_opposition_pct, auditor_ratification_opposition_pct)
        for the briefing's at-a-glance summary line.
    """
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    date_type = "TEXT" if is_sqlite else "DATE"
    json_type = "TEXT" if is_sqlite else "JSONB"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS proxy_governance (
          id                                    {pk},
          symbol                                TEXT NOT NULL,
          region                                TEXT NOT NULL DEFAULT 'us',
          accession_no                          TEXT NOT NULL,
          filing_date                           {date_type},
          fiscal_year                           INTEGER,
          board_size                            INTEGER,
          board_independence_pct                REAL,
          avg_director_tenure_years             REAL,
          ceo_chair_combined                    {bool_type},
          lead_independent_director_present     {bool_type},
          ceo_pay_total_usd                     REAL,
          ceo_pay_ratio                         REAL,                 -- vs median employee
          say_on_pay_opposition_pct             REAL,                 -- % AGAINST + abstain
          auditor_ratification_opposition_pct   REAL,
          related_party_transactions_count      INTEGER,
          shareholder_proposals                 {json_type},          -- list of shareholder proposal records
          anti_takeover_provisions              {json_type},          -- list of structural provisions (strings)
          red_flags                             {json_type},          -- list of governance red flag records
          summary                               TEXT,
          source_url                            TEXT,
          model_version                         TEXT,
          run_ts                                {ts_type} DEFAULT {now_expr},
          created_at                            {ts_type} DEFAULT {now_expr},
          UNIQUE(symbol, accession_no)
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_proxy_governance_sym "
            "ON proxy_governance(symbol, region, filing_date)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_proxy_governance_sym "
            "ON proxy_governance(symbol, region, filing_date DESC)"
        ))

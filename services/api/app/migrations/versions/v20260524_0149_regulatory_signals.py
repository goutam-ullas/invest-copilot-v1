from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Phase 3 — cached regulatory/government signals (openFDA, USASpending,
    USPTO). Refreshed weekly by job_regulatory_refresh so the Lead Analyst
    reads a cached row (no per-analysis external call). Independent of company
    narrative."""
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
        CREATE TABLE IF NOT EXISTS regulatory_signals (
          id                  {pk},
          symbol              TEXT NOT NULL,
          region              TEXT NOT NULL DEFAULT 'us',
          fda_approvals_12mo  INTEGER,
          fda_recall_count    INTEGER,
          fda_aer_trend       TEXT,          -- rising | falling | flat | null
          gov_award_usd_12mo  REAL,
          gov_award_yoy       REAL,
          patent_grants_12mo  INTEGER,
          patent_yoy          REAL,
          note                TEXT,
          sources             {json_type},   -- which sources contributed
          run_ts              {ts_type} DEFAULT {now_expr},
          created_at          {ts_type} DEFAULT {now_expr}
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_regulatory_signals_sym "
            "ON regulatory_signals(symbol, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_regulatory_signals_sym "
            "ON regulatory_signals(symbol, region, run_ts DESC)"
        ))

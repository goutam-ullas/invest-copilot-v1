from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Phase 3 — cached alt-demand nowcast signals (Wikipedia pageviews,
    GitHub activity; later Trends/app-store/jobs). Refreshed weekly by
    job_alt_demand_refresh. A real-world demand read independent of company
    guidance."""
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
        CREATE TABLE IF NOT EXISTS alt_demand_signals (
          id                     {pk},
          symbol                 TEXT NOT NULL,
          region                 TEXT NOT NULL DEFAULT 'us',
          wiki_pageviews_90d      INTEGER,
          wiki_pageview_trend_90d REAL,        -- fractional change vs prior 90d
          github_activity_trend_90d REAL,
          note                   TEXT,
          sources                {json_type},
          run_ts                 {ts_type} DEFAULT {now_expr},
          created_at             {ts_type} DEFAULT {now_expr}
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_alt_demand_signals_sym "
            "ON alt_demand_signals(symbol, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_alt_demand_signals_sym "
            "ON alt_demand_signals(symbol, region, run_ts DESC)"
        ))

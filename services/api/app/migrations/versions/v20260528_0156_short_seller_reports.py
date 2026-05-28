from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Tier B1.a — short-seller report tracker. Persists incidents where one
    of the curated short-seller / activist-research firms (Hindenburg,
    Muddy Waters, Kerrisdale, Bear Cave, Friendly Bear, etc.) publishes a
    thesis. These reports drive 20%+ single-session moves and are the
    highest-variance free signal available.

    One row per (symbol, report_url) pair — a single report can target
    multiple tickers (e.g. a basket short on SPACs). UNIQUE(symbol,
    report_url) prevents the weekly refresh job from double-inserting."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS short_seller_reports (
          id                {pk},
          symbol            TEXT NOT NULL,
          region            TEXT NOT NULL DEFAULT 'us',
          short_seller_firm TEXT NOT NULL,
          report_url        TEXT NOT NULL,
          report_title      TEXT,
          published_at      {ts_type},
          summary_text      TEXT,             -- first ~600 chars of summary/excerpt
          run_ts            {ts_type} DEFAULT {now_expr},
          created_at        {ts_type} DEFAULT {now_expr},
          UNIQUE(symbol, report_url)
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_short_seller_reports_sym "
            "ON short_seller_reports(symbol, region, published_at)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_short_seller_reports_sym "
            "ON short_seller_reports(symbol, region, published_at DESC)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_short_seller_reports_firm "
            "ON short_seller_reports(short_seller_firm, published_at DESC)"
        ))

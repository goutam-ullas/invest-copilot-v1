from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS market_events (
          id                INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol            TEXT NOT NULL,
          region            TEXT NOT NULL DEFAULT 'us',
          event_type        TEXT NOT NULL,
          event_date        {ts_type},
          event_data        {json_type},
          processing_status TEXT NOT NULL DEFAULT 'pending',
          processing_run_id TEXT,
          error_text        TEXT,
          created_at        {ts_type} DEFAULT {now_expr},
          updated_at        {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_market_events_sym_date "
            "ON market_events(symbol, event_date)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_market_events_status "
            "ON market_events(processing_status, created_at)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_market_events_sym_date "
            "ON market_events(symbol, event_date DESC)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_market_events_status "
            "ON market_events(processing_status, created_at)"
        ))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS sec_filing_processed (
          accession_number TEXT PRIMARY KEY,
          symbol           TEXT,
          processed_at     {ts_type} DEFAULT {now_expr}
        )
    """))

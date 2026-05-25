from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Shadow snapshots of which funnel channel(s) surfaced each symbol, so
    realized returns (verdict_outcomes) can be attributed per channel — even
    while the funnel gate is OFF. Append-only; attribution joins the latest
    snapshot at/before a verdict's run_ts. This is how we decide which
    channels (incl. the paid Haiku one) earn their place on evidence."""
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
        CREATE TABLE IF NOT EXISTS candidate_channels (
          id           {pk},
          symbol       TEXT NOT NULL,
          region       TEXT NOT NULL DEFAULT 'us',
          channels     {json_type},        -- list of channel tags that surfaced it
          surfaced_ts  {ts_type} NOT NULL,
          created_at   {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_candidate_channels_sym "
        "ON candidate_channels(symbol, region, surfaced_ts)"
    ))

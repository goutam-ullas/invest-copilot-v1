from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS catalyst_calendar (
          id               INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol           TEXT NOT NULL,
          user_id          TEXT,
          region           TEXT NOT NULL DEFAULT 'us',
          event_type       TEXT NOT NULL,
          expected_date    TEXT,
          date_confidence  TEXT DEFAULT 'estimated',
          description      TEXT NOT NULL,
          thesis_relevance TEXT DEFAULT 'medium',
          relevance_reason TEXT,
          source           TEXT DEFAULT 'filing_extraction',
          status           TEXT DEFAULT 'upcoming',
          outcome          TEXT,
          created_at       {ts_type} DEFAULT {now_expr},
          updated_at       {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_catalyst_calendar_sym "
            "ON catalyst_calendar(symbol, user_id, status, expected_date)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_catalyst_calendar_sym "
            "ON catalyst_calendar(symbol, user_id, status, expected_date)"
        ))

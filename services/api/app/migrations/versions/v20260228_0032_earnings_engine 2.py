from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    # --- earnings_calendar ---
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS earnings_calendar (
          id           INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol       TEXT NOT NULL,
          region       TEXT NOT NULL DEFAULT 'us',
          report_date  TEXT NOT NULL,
          period_type  TEXT,
          period_end   TEXT,
          is_confirmed {bool_type} DEFAULT {"0" if is_sqlite else "false"},
          source       TEXT DEFAULT 'finnhub',
          updated_at   {ts_type} DEFAULT {now_expr},
          UNIQUE(symbol, report_date)
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_earnings_cal_sym "
            "ON earnings_calendar(symbol, report_date)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_earnings_cal_sym "
            "ON earnings_calendar(symbol, report_date DESC)"
        ))

    # --- earnings_events ---
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS earnings_events (
          id                    INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol                TEXT NOT NULL,
          user_id               TEXT,
          report_date           TEXT NOT NULL,
          period_end            TEXT,
          preview_json          {json_type},
          preview_generated_at  {ts_type},
          actual_json           {json_type},
          review_json           {json_type},
          thesis_impact         TEXT,
          action_recommendation TEXT,
          review_generated_at   {ts_type},
          created_at            {ts_type} DEFAULT {now_expr},
          UNIQUE(symbol, report_date)
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_earnings_events_sym "
            "ON earnings_events(symbol, report_date)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_earnings_events_sym "
            "ON earnings_events(symbol, report_date DESC)"
        ))

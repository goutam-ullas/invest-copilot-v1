"""daily_brief_synthesis — persisted Analyst's Note (one per user per day).

Stores the Sonnet-authored daily brief so the Today surface and the email
read the SAME object, and so a future track-record surface can show
"we said X — here's how it played out". Date-keyed, idempotent per
(user_id, asof_date). Dual-dialect (SQLite + PostgreSQL).
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS daily_brief_synthesis (
          id            {pk},
          user_id       TEXT NOT NULL,
          asof_date     TEXT NOT NULL,
          sections      {json_type},
          evidence_refs {json_type},
          model_version TEXT,
          tokens_used   INTEGER,
          cost_usd      REAL,
          generated_at  {ts_type} DEFAULT {now_expr},
          UNIQUE(user_id, asof_date)
        )
    """))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_daily_brief_synthesis_user "
        "ON daily_brief_synthesis(user_id, asof_date)"
    ))

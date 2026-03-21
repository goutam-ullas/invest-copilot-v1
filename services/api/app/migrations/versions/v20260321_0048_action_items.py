from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS action_items (
          action_id       TEXT PRIMARY KEY,
          user_id         TEXT NOT NULL,
          source          TEXT NOT NULL DEFAULT 'portfolio_review',
          source_hash     TEXT,
          action_type     TEXT NOT NULL,
          symbol          TEXT,
          description     TEXT NOT NULL,
          action_data_json {json_type},
          urgency         TEXT NOT NULL DEFAULT 'when_convenient',
          status          TEXT NOT NULL DEFAULT 'pending',
          completed_at    {ts_type},
          skipped_at      {ts_type},
          skip_reason     TEXT,
          lot_id          TEXT,
          price_at_creation REAL,
          price_at_action   REAL,
          outcome_pct       REAL,
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_action_items_user_status "
            "ON action_items(user_id, status, created_at)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_action_items_user_symbol "
            "ON action_items(user_id, symbol, status)"
        ))
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_action_items_dedup "
            "ON action_items(user_id, source_hash)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_action_items_user_status "
            "ON action_items(user_id, status, created_at DESC)"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_action_items_user_symbol "
            "ON action_items(user_id, symbol, status)"
        ))
        conn.execute(text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_action_items_dedup "
            "ON action_items(user_id, source_hash)"
        ))

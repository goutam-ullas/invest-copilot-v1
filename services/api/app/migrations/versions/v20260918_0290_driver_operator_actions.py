"""Audit human-operator actions triggered from Slack or internal tools."""
from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk_inline = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "BIGINT PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS driver_operator_actions (
          id              {pk_inline},
          source          TEXT NOT NULL,
          action          TEXT NOT NULL,
          actor_user_id   TEXT,
          actor_user_name TEXT,
          channel_id      TEXT,
          channel_name    TEXT,
          command_text    TEXT,
          target          TEXT,
          dedup_key       TEXT,
          symbol          TEXT,
          region          TEXT NOT NULL DEFAULT 'us',
          status          TEXT NOT NULL,
          request_json    {json_type},
          result_json     {json_type},
          created_at      {ts_type} DEFAULT {now_expr}
        )
    """))
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_driver_operator_actions_created "
        "ON driver_operator_actions(created_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_driver_operator_actions_symbol "
        "ON driver_operator_actions(symbol, region, created_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_driver_operator_actions_dedup "
        "ON driver_operator_actions(dedup_key, created_at DESC)",
    )

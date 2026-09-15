"""Owner-only integrity messages for reads the gate cannot repair."""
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

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS driver_integrity_messages (
              id                 {pk_inline},
              symbol             TEXT NOT NULL,
              region             TEXT NOT NULL DEFAULT 'us',
              structure_version  INTEGER NOT NULL,
              status             TEXT NOT NULL,
              severity           TEXT NOT NULL DEFAULT 'high',
              dedup_key          TEXT NOT NULL UNIQUE,
              message            TEXT NOT NULL,
              gate_json          {json_type},
              repair_json        {json_type},
              payload_json       {json_type},
              created_at         {ts_type} DEFAULT {now_expr},
              updated_at         {ts_type} DEFAULT {now_expr},
              notified_slack_at  {ts_type},
              notified_in_app_at {ts_type},
              notified_email_at  {ts_type},
              resolved_at        {ts_type}
            )
            """
        )
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_driver_integrity_messages_open "
        "ON driver_integrity_messages(region, status, updated_at DESC)",
    )
    _safe(
        conn,
        "CREATE INDEX IF NOT EXISTS ix_driver_integrity_messages_symbol "
        "ON driver_integrity_messages(symbol, region, updated_at DESC)",
    )

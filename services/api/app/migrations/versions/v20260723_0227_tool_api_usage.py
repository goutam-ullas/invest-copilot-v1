# app/migrations/versions/v20260723_0227_tool_api_usage.py
"""Per-(user, day, tool) rollup of programmatic tool-API calls.

Backs two things the developer/agent surface needs and today has neither of:
(a) usage ANALYTICS — which tools external callers actually use, how often, and
    how often they fail; the retention signal for the API/MCP channel, and
(b) METERING — a cheap same-day call count so a free/dev tier can be rate-limited
    without a per-request scan of an unbounded event log.

A rollup (not raw events) keeps row growth bounded at O(users x days x tools).
Additive: nothing reads or writes it until the tool-API telemetry flag is on.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS tool_api_usage (
          id             INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          user_id        TEXT NOT NULL,
          usage_date     TEXT NOT NULL,
          tool           TEXT NOT NULL,
          auth_mode      TEXT,
          call_count     INTEGER NOT NULL DEFAULT 0,
          error_count    INTEGER NOT NULL DEFAULT 0,
          duration_ms_total BIGINT NOT NULL DEFAULT 0,
          last_called_at {ts_type},
          created_at     {ts_type} DEFAULT {now_expr},
          CONSTRAINT uq_tool_api_usage UNIQUE (user_id, usage_date, tool)
        )
    """))

    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_tool_api_usage_user_date "
        "ON tool_api_usage(user_id, usage_date)"))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_tool_api_usage_date_tool "
        "ON tool_api_usage(usage_date, tool)"))

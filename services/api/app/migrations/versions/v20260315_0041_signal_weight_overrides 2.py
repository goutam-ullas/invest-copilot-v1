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
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    _safe(conn, f"""
        CREATE TABLE IF NOT EXISTS signal_weight_overrides (
          signal_name      TEXT PRIMARY KEY,
          weight_multiplier REAL NOT NULL DEFAULT 1.0,
          enabled          {"INTEGER" if is_sqlite else "BOOLEAN"} NOT NULL DEFAULT {"1" if is_sqlite else "true"},
          notes            TEXT,
          updated_at       {ts_type} DEFAULT {now_expr}
        )
    """)

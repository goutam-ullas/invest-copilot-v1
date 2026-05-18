"""symbol_alias table — cache for symbol resolution lookups.

Maps user-typed input (e.g. "APPLE", "alphabet inc.", "tsla ") to a
canonical exchange ticker (AAPL, GOOGL, TSLA). Populated lazily by
`symbol_resolver.resolve_symbol`; subsequent lookups for the same
input string are O(1) DB hits.
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS symbol_alias (
          raw_input         TEXT PRIMARY KEY,
          canonical_ticker  TEXT,
          confidence        REAL,
          source            TEXT,
          resolved_name     TEXT,
          resolved_at       {ts_type} DEFAULT {now_expr}
        )
    """))
    conn.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_symbol_alias_canonical "
        "ON symbol_alias(canonical_ticker)"
    ))

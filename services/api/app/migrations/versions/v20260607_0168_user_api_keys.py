"""Per-user API keys (MCP / CLI — a Pro perk).

Stores only the SHA-256 hash of each key (plaintext shown once at creation,
never persisted). The MCP server / CLI authenticate with the user's own key;
tool execution stays Pro-gated (re-checked live on every request).
"""
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS user_api_keys (
          id           TEXT PRIMARY KEY,
          user_id      TEXT NOT NULL,
          key_hash     TEXT NOT NULL,
          prefix       TEXT,
          name         TEXT,
          last_used_at {ts_type},
          revoked_at   {ts_type},
          created_at   {ts_type} NOT NULL DEFAULT {now_expr}
        )
    """))
    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_user_api_keys_hash ON user_api_keys(key_hash)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_user_api_keys_user ON user_api_keys(user_id)"))

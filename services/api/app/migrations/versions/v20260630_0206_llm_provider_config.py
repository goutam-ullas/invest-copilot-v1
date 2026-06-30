from __future__ import annotations

from sqlalchemy import text


def _safe(conn, sql: str) -> None:
    try:
        conn.execute(text(sql))
    except Exception:
        # Additive migration helpers are idempotent across SQLite/Postgres
        # versions; duplicate-column/index errors are safe to ignore.
        pass


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS llm_provider_config (
              use_case                 TEXT PRIMARY KEY,
              provider                 TEXT NOT NULL,
              tier                     TEXT NOT NULL,
              model_override           TEXT NULL,
              fallback_provider        TEXT NULL,
              fallback_model_override  TEXT NULL,
              options_json             {json_type},
              updated_at               {ts_type} NOT NULL DEFAULT {now_expr}
            )
            """
        )
    )

    if is_sqlite:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_llm_provider_config_provider ON llm_provider_config(provider)")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN provider TEXT")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN use_case TEXT")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN tier TEXT")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN resolved_model TEXT")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN fallback_used INTEGER DEFAULT 0")
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_llm_usage_use_case ON llm_usage(use_case, ts)")
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_llm_usage_provider ON llm_usage(provider, ts)")
    else:
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_llm_provider_config_provider ON llm_provider_config(provider)")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS provider TEXT")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS use_case TEXT")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS tier TEXT")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS resolved_model TEXT")
        _safe(conn, "ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS fallback_used BOOLEAN DEFAULT FALSE")
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_llm_usage_use_case ON llm_usage(use_case, ts DESC)")
        _safe(conn, "CREATE INDEX IF NOT EXISTS ix_llm_usage_provider ON llm_usage(provider, ts DESC)")

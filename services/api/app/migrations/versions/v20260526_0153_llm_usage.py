from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    """Per-call LLM usage ledger — the single source of truth for Anthropic
    spend. Every messages.create (and chat stream) records one row with token
    counts + an estimated cost and the inferred calling feature. Closes the
    "untracked spend" gap: verdict runs were costed in analyst_research, but
    the autonomous pipeline jobs (Haiku extraction, ETF verdicts, narrative
    generators, news classify), the research planner, and chat were invisible.
    Append-only; aggregate by feature/day for a cost breakdown."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
    pk = (
        "INTEGER PRIMARY KEY AUTOINCREMENT"
        if is_sqlite
        else "INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY"
    )
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS llm_usage (
          id                     {pk},
          ts                     {ts_type} DEFAULT {now_expr},
          feature                TEXT,         -- inferred calling module.function
          model                  TEXT,
          symbol                 TEXT,         -- nullable; set when call is symbol-scoped
          input_tokens           INTEGER DEFAULT 0,
          output_tokens          INTEGER DEFAULT 0,
          cache_read_tokens      INTEGER DEFAULT 0,
          cache_creation_tokens  INTEGER DEFAULT 0,
          estimated_cost_usd     REAL DEFAULT 0,
          meta_json              {json_type},
          created_at             {ts_type} DEFAULT {now_expr}
        )
    """))
    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_llm_usage_ts ON llm_usage(ts)"))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_llm_usage_feature ON llm_usage(feature, ts)"))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_llm_usage_ts ON llm_usage(ts DESC)"))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_llm_usage_feature ON llm_usage(feature, ts DESC)"))
